"""Membersihkan data bertanggal MASA DEPAN yang tercampur di database (biasanya dari agent simulasi yang berjalan 600x terlalu lama).
Pemakaian dari folder utama, SETELAH semua proses dimatikan (Ctrl+C, lalu taskkill /F /IM python.exe di Windows):
    python bersihkan_data_masa_depan.py
Yang dilakukan:
  - machine_signals dan kpi_harian: baris yang tanggalnya lebih dari 1 jam di depan jam sekarang dihapus. Data yang wajar tidak disentuh.
  - stream_checkpoints: dikosongkan, supaya impor berikutnya mulai bersih dari aliran agent yang baru.
  - live_stream.db: isi live_observations dihapus (itu hanya penampung sementara; data yang wajar sudah disalin ke machine_signals).
Aman dijalankan berulang kali."""
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKEND_DB = os.environ.get("BACKEND_DB", os.path.join(ROOT, "backend.db"))
LIVE_DB = os.environ.get("LIVE_DB", os.path.join(ROOT, "live_stream.db"))
FMT = "%Y-%m-%dT%H:%M:%SZ"
WIB = timedelta(hours=7)


def main():
    sekarang = datetime.now(timezone.utc)
    batas = (sekarang + timedelta(hours=1)).strftime(FMT)
    hari_ini_wib = (sekarang + WIB).date().isoformat()
    print(f"Sekarang (UTC): {sekarang.strftime(FMT)}. Data di atas {batas} dianggap masa depan.\n")
    try:
        if os.path.exists(BACKEND_DB):
            db = sqlite3.connect(BACKEND_DB, timeout=10)
            db.execute("PRAGMA busy_timeout=10000")
            n = db.execute("DELETE FROM machine_signals WHERE recorded_at > ?", (batas,)).rowcount
            print(f"machine_signals: {n} baris masa depan dihapus")
            try:
                n = db.execute("DELETE FROM kpi_harian WHERE hari > ?", (hari_ini_wib,)).rowcount
                print(f"kpi_harian: {n} baris masa depan dihapus")
            except sqlite3.OperationalError:
                pass
            n = db.execute("DELETE FROM stream_checkpoints").rowcount
            print(f"stream_checkpoints: {n} baris dikosongkan (impor mulai bersih)")
            db.commit()
            r = db.execute("SELECT MAX(recorded_at) FROM machine_signals").fetchone()[0]
            print(f"Data terakhir di machine_signals sekarang: {r}")
            db.close()
        else:
            print(f"{BACKEND_DB} tidak ditemukan, dilewati.")
        if os.path.exists(LIVE_DB):
            lv = sqlite3.connect(LIVE_DB, timeout=10)
            lv.execute("PRAGMA busy_timeout=10000")
            try:
                n = lv.execute("DELETE FROM live_observations").rowcount
                print(f"live_stream.db: {n} pengamatan sementara dihapus")
            except sqlite3.OperationalError:
                print("live_stream.db: belum ada tabel pengamatan, dilewati")
            lv.commit()
            lv.close()
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower():
            sys.exit("Database sedang dipakai proses lain. Matikan dulu semua proses (Ctrl+C, lalu taskkill /F /IM python.exe), lalu ulangi.")
        raise
    print("\nSelesai. Sekarang nyalakan lagi: python jalankan_live.py --backend")


if __name__ == "__main__":
    main()