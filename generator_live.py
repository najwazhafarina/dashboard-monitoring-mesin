"""
Live Mode generator (kotak C6, C7 di flowchart): melanjutkan sinyal dummy setelah data historis.

Dipakai oleh mock_mtconnect_agent.py; juga bisa dijalankan sendiri untuk memeriksa:
  python generator_live.py                 # periksa bahwa kelanjutan konsisten dengan data historis, tampilkan ringkasan
  python generator_live.py --mesin CMM1

Cara kerja (jujur): generator memakai seed dan rencana skenario yang sama dengan Historical Mode. Rencana sudah dibuat sampai
window_end + horizon_extra_days (lihat scenario_log, status 'terjadwal'). Live Mode membangkitkan ulang deret dari awal sampai batas
live, memastikan bagian historisnya IDENTIK dengan yang tersimpan di synthetic_signals (verifikasi, sebagai pengganti memuat state RNG),
lalu hanya mengeluarkan baris SETELAH generator_state.last_timestamp_utc. Jadi kelanjutan tidak patah dari historis.
State RNG dan sensor yang disimpan di generator_state dipakai sebagai pembanding, bukan sebagai titik mulai.
Batas live = akhir horizon rencana skenario (window_end + horizon_extra_days).
"""
import argparse
import hashlib
import json
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta

import generator_historis as gh


def _utc(t):
    return t.strftime(gh.FMT_UTC) if hasattr(gh, "FMT_UTC") else t.strftime("%Y-%m-%dT%H:%M:%SZ")


FMT = "%Y-%m-%dT%H:%M:%SZ"


def _info_turunan(metadata):
    """Mesin simulasi turunan (dibuat tambah_mesin_simulasi.py) menandai dirinya di machines.metadata: {"simulasi_turunan": true, "asal": "CMM1", "geser_hari": 14}.
    Mengembalikan (asal, geser_hari), atau None untuk mesin biasa."""
    try:
        d = json.loads(metadata or "{}")
    except (TypeError, ValueError):
        return None
    if isinstance(d, dict) and d.get("simulasi_turunan") and d.get("asal") and d.get("geser_hari") is not None:
        return d["asal"], int(d["geser_hari"])
    return None


def _hash_baris(daftar):
    return hashlib.md5(repr([(a, b, c, None if d is None else round(float(d), 5), e, f, g) for a, b, c, d, e, f, g in daftar]).encode()).hexdigest()


class LiveSource:
    def __init__(self, db, mid):
        self.db, self.mid = db, mid
        self.turunan = None
        con = sqlite3.connect(db)
        meta = con.execute("SELECT machine_type, metadata FROM machines WHERE machine_id=?", (mid,)).fetchone()
        ti = _info_turunan(meta[1]) if meta else None
        if ti:
            # Mesin turunan tidak punya seed, rencana skenario, atau generator_state sendiri. Kelanjutannya = kelanjutan mesin asal, digeser sama seperti
            # cara tambah_mesin_simulasi.py menggeser riwayatnya (kelipatan 7 hari, jadi jam kerja dan hari dalam pekan tetap sejajar).
            self.mt, self.turunan = meta[0], ti
            self.last_ts = con.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (mid,)).fetchone()[0]
            con.close()
            if not self.last_ts:
                raise SystemExit(f"{mid}: mesin turunan belum punya data di synthetic_signals. Jalankan tambah_mesin_simulasi.py dulu.")
            self.src = LiveSource(db, ti[0])
            return
        try:
            self.cfg = gh.Cfg(con)
            self.mt = con.execute("SELECT machine_type FROM machines WHERE machine_id=?", (mid,)).fetchone()
            if not self.mt:
                raise SystemExit(f"Mesin {mid} tidak ada di tabel machines")
            self.mt = self.mt[0]
            run = con.execute("SELECT seed FROM generator_run WHERE machine_id=? ORDER BY run_id DESC LIMIT 1", (mid,)).fetchone()
            st = con.execute("SELECT last_timestamp_utc FROM generator_state WHERE machine_id=?", (mid,)).fetchone()
            if not run or not st:
                raise SystemExit(f"{mid}: generator_run atau generator_state kosong. Jalankan generator_historis.py dulu.")
            self.seed, self.last_ts = run[0], st[0]
            cols = ["signal_id", "machine_type", "signal_name", "origin", "unit", "value_kind", "normal_mean", "normal_sd", "valid_min", "valid_max"]
            self.sigs = [dict(zip(cols, r)) for r in con.execute(f"SELECT {','.join(cols)} FROM signal_catalog WHERE machine_type=?", (self.mt,))]
            tcols = [r[1] for r in con.execute("PRAGMA table_info(scenario_templates)")]
            self.tpl = {}
            for r in con.execute("SELECT * FROM scenario_templates WHERE machine_type=?", (self.mt,)):
                d = dict(zip(tcols, r))
                self.tpl[(d["cause_group_id"], d["variant"])] = d
            self.mix = list(con.execute("SELECT cause_group_id, variant, weight FROM cause_mix WHERE machine_type=?", (self.mt,)))
            self.win0, self.win1 = gh.parse_dt(self.cfg.get("window_start")), gh.parse_dt(self.cfg.get("window_end"))
            self.horizon = self.win1 + timedelta(days=int(self.cfg.get("horizon_extra_days")), hours=23)
            self.plan_con = con
            self._plan()
        finally:
            pass

    def _plan(self):
        con = self.plan_con
        rng_plan = random.Random(self.seed * 1000 + 1)
        pl = gh.Planner(con, self.cfg, self.mid, self.mt, rng_plan, self.tpl, self.mix, self.win0, self.win1, self.horizon)
        self.scen = pl.plan()
        con.close()

    def _generate(self, end):
        out = []
        gen = gh.Signals(None, self.cfg, self.mid, self.mt, self.scen, random.Random(self.seed * 1000 + 2), self.win0, end, self.sigs,
                         random.Random(self.seed * 1000 + 3))
        info = gen.run(out, lambda: None)
        return out, info

    def rows_all(self):
        """Semua baris dari window_start sampai batas live."""
        if self.turunan:
            return self._geser_baris(self.src.rows_all())
        out, info = self._generate(self.horizon)
        return out

    def _geser_baris(self, rows):
        """Baris mesin asal -> baris mesin turunan: id mesin diganti, waktu digeser, timestamp_raw dikosongkan (sama seperti tambah_mesin_simulasi.py)."""
        delta = timedelta(days=self.turunan[1])
        cache, out = {}, []
        for r in rows:
            t = cache.get(r[1])
            if t is None:
                t = cache[r[1]] = (datetime.strptime(r[1], FMT) + delta).strftime(FMT)
            x = list(r)
            x[0], x[1] = self.mid, t
            if len(x) > 8:
                x[8] = None
            out.append(tuple(x))
        return out

    def _verify_turunan(self):
        """Salinan riwayat hanya memuat sebagian sinyal (status dan kualitas). Bagian itu harus identik dengan hasil geseran dari mesin asal."""
        rows = self.rows_all()
        con = sqlite3.connect(self.db)
        try:
            db = con.execute("""SELECT machine_id, timestamp_utc, signal_name, value_num, value_text, unit, data_source
                                FROM synthetic_signals WHERE machine_id=? AND timestamp_utc<=? ORDER BY timestamp_utc, signal_name""", (self.mid, self.last_ts)).fetchall()
        finally:
            con.close()
        ada = {r[2] for r in db}
        mine = sorted(((r[0], r[1], r[2], r[3], r[4], r[5], r[7]) for r in rows if r[1] <= self.last_ts and r[2] in ada), key=lambda r: (r[1], r[2]))
        if len(mine) != len(db) or _hash_baris(mine) != _hash_baris(db):
            raise SystemExit(f"{self.mid}: riwayat turunan di database TIDAK identik dengan geseran dari {self.turunan[0]} ({len(db)} vs {len(mine)} baris). "
                             f"Data {self.turunan[0]} berubah sejak tambah_mesin_simulasi.py dijalankan; jalankan ulang skrip itu.")
        new = [r for r in rows if r[1] > self.last_ts]
        return new, dict(historis=len(db), baru=len(new), mulai=new[0][1] if new else None, akhir=new[-1][1] if new else None)

    def verify_and_split(self):
        """Kembalikan (baris_baru, ringkasan). Gagal (SystemExit) kalau bagian historis tidak identik dengan database."""
        if self.turunan:
            return self._verify_turunan()
        rows = self.rows_all()
        hist = [r for r in rows if r[1] <= self.last_ts]
        con = sqlite3.connect(self.db)
        try:
            db = con.execute("""SELECT machine_id, timestamp_utc, signal_name, value_num, value_text, unit, data_source
                                FROM synthetic_signals WHERE machine_id=? AND timestamp_utc<=? ORDER BY timestamp_utc, signal_name""",
                             (self.mid, self.last_ts)).fetchall()
        finally:
            con.close()
        key = lambda r: (r[1], r[2])
        mine = sorted(((r[0], r[1], r[2], r[3], r[4], r[5], r[7]) for r in hist), key=lambda r: (r[1], r[2]))
        h = lambda L: hashlib.md5(repr([(a, b, c, None if d is None else round(float(d), 5), e, f, g) for a, b, c, d, e, f, g in L]).encode()).hexdigest()
        if len(mine) != len(db) or h(mine) != h(db):
            raise SystemExit(f"{self.mid}: data historis di database TIDAK identik dengan hasil bangkit ulang ({len(db)} vs {len(mine)} baris). "
                             "Seed, konfigurasi, atau data lain berubah sejak generator_historis.py terakhir. Jalankan python jalankan_semua.py dulu.")
        new = [r for r in rows if r[1] > self.last_ts]
        return new, dict(historis=len(db), baru=len(new), mulai=new[0][1] if new else None, akhir=new[-1][1] if new else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--mesin", nargs="*")
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    ms = [r[0] for r in con.execute("SELECT machine_id FROM machines ORDER BY 1")]
    con.close()
    if a.mesin:
        ms = [m for m in ms if m in set(a.mesin)]
    for mid in ms:
        new, info = LiveSource(a.db, mid).verify_and_split()
        print(f"{mid}: historis identik ({info['historis']} baris). Kelanjutan live: {info['baru']} baris, {info['mulai']} sampai {info['akhir']}")


if __name__ == "__main__":
    main()