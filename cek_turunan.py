"""Uji kelanjutan live untuk mesin simulasi turunan (CMM2, CONTOUR2). Jalankan dari folder magang_ahm:  python cek_turunan.py
Memeriksa: riwayat turunan identik dengan geseran dari mesin asal, kelanjutan mulai setelah riwayat, sinyal sensor ikut, dan isi kelanjutan
sama dengan kelanjutan mesin asal yang digeser (nilainya identik, hanya waktunya yang berbeda)."""
import os
import sqlite3
import sys
from datetime import datetime, timedelta

import generator_live as gl

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db")
gagal = 0


def cek(nama, ok):
    global gagal
    print(("  lolos  " if ok else "  GAGAL  ") + nama)
    gagal += 0 if ok else 1


for kode, asal in (("CMM2", "CMM1"), ("CONTOUR2", "CONTOUR1")):
    print(f"\n== {kode} (turunan dari {asal})")
    con = sqlite3.connect(DB)
    geser = gl._info_turunan(con.execute("SELECT metadata FROM machines WHERE machine_id=?", (kode,)).fetchone()[0])
    con.close()
    cek("metadata menandai mesin turunan", geser is not None and geser[0] == asal)
    s = gl.LiveSource(DB, kode)
    new, info = s.verify_and_split()          # gagal keras (SystemExit) bila riwayat tidak identik dengan geseran
    cek("riwayat turunan identik dengan geseran dari mesin asal", info["historis"] > 0)
    cek("kelanjutan tidak kosong", info["baru"] > 0)
    cek("kelanjutan dimulai setelah riwayat", info["mulai"] > s.last_ts)
    cek("tidak ada cap waktu di belakang batas riwayat", all(r[1] > s.last_ts for r in new))
    nama = {r[2] for r in new}
    cek("sinyal sensor ikut dalam kelanjutan (getaran)", "vibration_rms" in nama)
    cek("setiap baris memakai id mesin turunan", {r[0] for r in new} == {kode})
    n_asal, _ = gl.LiveSource(DB, asal).verify_and_split()
    d = timedelta(days=geser[1])
    f = "%Y-%m-%dT%H:%M:%SZ"
    asal_geser = {(( datetime.strptime(r[1], f) + d).strftime(f), r[2]): (r[3], r[4]) for r in n_asal}
    cocok = sum(1 for r in new if (r[1], r[2]) in asal_geser and asal_geser[(r[1], r[2])] == (r[3], r[4]))
    # baris turunan yang jatuh di rentang waktu kelanjutan asal harus sama persis; sisanya berasal dari riwayat asal (di luar n_asal)
    dalam = sum(1 for r in new if (r[1], r[2]) in asal_geser)
    cek(f"nilai kelanjutan sama dengan mesin asal yang digeser ({cocok}/{dalam} baris yang beririsan)", dalam > 0 and cocok == dalam)
print("\n" + ("SEMUA LOLOS" if not gagal else f"{gagal} UJI GAGAL"))
sys.exit(1 if gagal else 0)