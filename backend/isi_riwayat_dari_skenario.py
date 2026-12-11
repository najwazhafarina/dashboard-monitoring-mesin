"""Mengisi riwayat alert Alert Calendar dari SKENARIO di data historis simulasi (dataset.db, tabel scenario_log).
Beda dengan isi_riwayat_alert.py (angka acak yang berdiri sendiri), di sini tiap alert mengikuti kejadian yang memang ada di data historis:
mesin yang sama, tanggal yang sama dengan penurunan sinyalnya, dan alert downtime tepat di hari mesin berhenti. Jadi kalender, grafik tren, dan
catatan perbaikan saling cocok. Datanya tetap SIMULASI (dataset.db dibuat generator_historis.py), bukan catatan kejadian nyata.

Pemakaian (dari folder magang_ahm, setelah python -m backend.seed):
    python -m backend.isi_riwayat_dari_skenario            isi riwayat (alert riwayat lama, termasuk dari isi_riwayat_alert.py, dihapus dulu)
    python -m backend.isi_riwayat_dari_skenario --hapus    hapus semua alert riwayat saja

Cap waktu digeser dengan pergeseran yang sama seperti muat_demo.py (berkas geser_demo.json), jadi alert jatuh di tanggal yang sama dengan grafik KPI.
Pola per skenario:
  kegagalan, drift_kalibrasi : alert prediktif makin sering dan makin berat sejak skenario mulai, lalu kualitas / kondisi mesin, lalu alert downtime di hari berhenti
  lingkungan_pulih           : alert prediktif ringan selama gangguan, selesai sendiri
  alarm_palsu                : satu atau dua alert prediktif tingkat rendah
  non_mekanis                : alert ketersediaan data / pesan error ringan
  kalibrasi_terjadwal        : satu pekerjaan maintenance terjadwal
Semua alert berstatus 'selesai' dan hanya sampai kemarin, jadi "Alert aktif" dan KPI lain tidak berubah. Downtime tidak diisi (dipakai menghitung Availability).
Penanda baris: trigger_detail berisi {"riwayat": true, "sumber": "skenario"}; --hapus di kedua skrip riwayat menghapusnya."""
import argparse
import json
import os
import random
import sqlite3
import zlib
from datetime import datetime, timedelta, timezone

from .db import DATASET_DB, ROOT, init_db
from .isi_riwayat_alert import CATATAN, JUDUL, PENANDA, hapus

WIB = timezone(timedelta(hours=7))
FMT = "%Y-%m-%dT%H:%M:%SZ"
GESER_FILE = os.path.join(ROOT, "geser_demo.json")


def _p(ts):
    return datetime.strptime(ts, FMT).replace(tzinfo=timezone.utc) if ts else None


def tentukan_geser(akhir):
    """Sama dengan muat_demo.py: selisih hari penuh dari akhir dataset ke hari ini, disimpan supaya konsisten."""
    if os.path.exists(GESER_FILE):
        with open(GESER_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("akhir_dataset") == akhir:
            return timedelta(days=d["hari"])
    hari = max((datetime.now(timezone.utc).replace(tzinfo=None) - datetime.strptime(akhir, FMT)).days, 0)
    with open(GESER_FILE, "w", encoding="utf-8") as f:
        json.dump({"akhir_dataset": akhir, "hari": hari}, f)
    return timedelta(days=hari)


def _hari_wib(dt):
    return dt.astimezone(WIB).date()


def _jam(hari, rnd):
    return datetime(hari.year, hari.month, hari.day, rnd.randint(7, 22), rnd.randint(0, 59), rnd.randint(0, 59), tzinfo=WIB).astimezone(timezone.utc)


def alert_skenario(s, rnd):
    """[(waktu_utc, kategori, severity), ...] untuk satu baris scenario_log (cap waktu dataset, belum digeser)."""
    mulai, puncak, berhenti, akhir = _p(s["start_time_utc"]), _p(s["peak_time_utc"]), _p(s["stop_start_utc"]), _p(s["end_time_utc"])
    tipe = s["type"]
    hasil = []
    if tipe in ("kegagalan", "drift_kalibrasi"):
        titik = berhenti or puncak or akhir
        d0, d1 = _hari_wib(mulai), _hari_wib(titik)
        n = max((d1 - d0).days, 1)
        for k in range(n + 1):
            hari = d0 + timedelta(days=k)
            if hari.weekday() == 6 and rnd.random() < 0.85:
                continue
            p = k / n
            for _ in range(1 + int(p * 3) + rnd.randint(0, 1)):
                if p < 0.34:
                    kat, sev = "prediktif", rnd.choice(["rendah", "sedang"])
                elif p < 0.67:
                    kat, sev = rnd.choice(["prediktif", "prediktif", "kualitas"]), rnd.choice(["sedang", "tinggi"])
                else:
                    kat, sev = rnd.choice(["prediktif", "kualitas", "kondisi_mesin"]), rnd.choice(["tinggi", "kritis"])
                hasil.append((_jam(hari, rnd), kat, sev))
        if berhenti:
            for _ in range(rnd.randint(1, 2)):
                hasil.append((berhenti + timedelta(minutes=rnd.randint(0, 30)), "downtime", "sedang"))
            if rnd.random() < 0.4:
                hasil.append((_jam(_hari_wib(akhir or berhenti) + timedelta(days=rnd.randint(1, 3)), rnd), "jadwal_maintenance", "rendah"))
    elif tipe == "lingkungan_pulih":
        d0, d1 = _hari_wib(mulai), _hari_wib(akhir)
        for k in range((d1 - d0).days + 1):
            hari = d0 + timedelta(days=k)
            if hari.weekday() != 6 and rnd.random() < 0.8:
                hasil.append((_jam(hari, rnd), "prediktif", rnd.choice(["rendah", "sedang"])))
    elif tipe == "alarm_palsu":
        hari = _hari_wib(puncak or mulai)
        for _ in range(rnd.randint(1, 2)):
            hasil.append((_jam(hari, rnd), "prediktif", rnd.choice(["informasi", "rendah"])))
    elif tipe == "non_mekanis":
        hari = _hari_wib(puncak or mulai)
        for _ in range(rnd.randint(1, 3)):
            hasil.append((_jam(hari, rnd), rnd.choice(["ketersediaan_data", "ketersediaan_data", "kondisi_mesin"]), rnd.choice(["informasi", "rendah", "sedang"])))
    elif tipe == "kalibrasi_terjadwal":
        hasil.append((_jam(_hari_wib(mulai), rnd), "jadwal_maintenance", "rendah"))
    return hasil


def isi(con):
    if not os.path.exists(DATASET_DB):
        raise SystemExit(f"dataset.db tidak ditemukan di {DATASET_DB}")
    ds = sqlite3.connect(f"file:{DATASET_DB}?mode=ro", uri=True)
    ds.row_factory = sqlite3.Row
    akhir_ds = ds.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals").fetchone()[0]
    geser = tentukan_geser(akhir_ds)
    mesin = {r[1].upper(): r[0] for r in con.execute("SELECT machine_id, machine_code FROM machines")}
    if not mesin:
        raise SystemExit("Belum ada mesin di backend.db. Jalankan dulu: python -m backend.seed")
    tek = con.execute("SELECT user_id, username FROM users WHERE username='teknisi'").fetchone()
    tek_id, tek_nama = (tek[0], tek[1]) if tek else (None, "teknisi")
    sekarang = datetime.now(timezone.utc)
    batas = datetime.now(WIB).date() - timedelta(days=1)          # hanya sampai kemarin (WIB)
    awal = batas - timedelta(days=364)
    total, per_mesin = 0, {}
    for s in ds.execute("SELECT * FROM scenario_log WHERE status='selesai' ORDER BY start_time_utc"):
        mid = mesin.get(str(s["machine_id"]).upper())
        if mid is None:
            continue
        rnd = random.Random(zlib.crc32(s["scenario_id"].encode()))
        for waktu, kat, sev in alert_skenario(s, rnd):
            dibuat = waktu + geser
            if not (awal <= _hari_wib(dibuat) <= batas):
                continue
            diakui = dibuat + timedelta(minutes=rnd.randint(5, 90))
            selesai = min(dibuat + timedelta(hours=rnd.randint(1, 36)), sekarang - timedelta(minutes=1))
            diakui = min(diakui, selesai)
            f = lambda x: x.isoformat()
            aid = con.execute(
                "INSERT INTO alerts(machine_id, alert_type, severity, alert_status, created_at, updated_at, acknowledged_by, acknowledged_at, resolved_at, resolution_notes, category, title, trigger_detail) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, kat, sev, "selesai", f(dibuat), f(selesai), tek_id, f(diakui), f(selesai), rnd.choice(CATATAN[kat]), kat, JUDUL[kat],
                 json.dumps({"riwayat": True, "sumber": "skenario", "skenario": s["scenario_id"]}))).lastrowid
            con.executemany("INSERT INTO alert_events(alert_id, user_id, username, event_type, detail, created_at) VALUES (?,?,?,?,?,?)", [
                (aid, None, "sistem", "dibuat", json.dumps({"kategori": kat, "severity": sev, "judul": JUDUL[kat]}, ensure_ascii=False), f(dibuat)),
                (aid, tek_id, tek_nama, "diakui", None, f(diakui)),
                (aid, tek_id, tek_nama, "diselesaikan", None, f(selesai)),
            ])
            total += 1
            per_mesin[s["machine_id"]] = per_mesin.get(s["machine_id"], 0) + 1
    con.commit()
    return total, awal, batas, geser, per_mesin


def main():
    p = argparse.ArgumentParser(description="Isi riwayat alert dari skenario data historis simulasi.")
    p.add_argument("--hapus", action="store_true", help="hapus semua alert riwayat saja")
    a = p.parse_args()
    con = init_db()
    if a.hapus:
        print(f"Dihapus: {hapus(con)} alert riwayat.")
        return
    lama = hapus(con)
    if lama:
        print(f"Menghapus {lama} alert riwayat lama.")
    n, awal, akhir, geser, per = isi(con)
    print(f"Selesai: {n} alert dibuat dari skenario data historis untuk {awal} sampai {akhir} (cap waktu digeser +{geser.days} hari).")
    for m, c in sorted(per.items()):
        print(f"  {m}: {c} alert")


if __name__ == "__main__":
    main()