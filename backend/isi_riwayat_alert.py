"""Mengisi riwayat alert satu tahun ke belakang (data contoh) supaya grafik Alert Calendar di Overview tidak kosong.
Alert asli baru terkumpul sejak sistem live menyala, jadi tanpa ini kalender hanya berisi beberapa hari terakhir.

Pemakaian (dari folder magang_ahm, setelah python -m backend.seed):
    python -m backend.isi_riwayat_alert            isi riwayat (bila sudah pernah diisi, tidak menambah lagi)
    python -m backend.isi_riwayat_alert --ulang    hapus isian lama, lalu isi ulang
    python -m backend.isi_riwayat_alert --hapus    hapus isian saja

Pola yang dibuat, per mesin (sama dengan alur sistem: gejala lebih dulu, perbaikan kemudian):
  1. Episode penurunan kondisi: 4 sampai 9 hari alert prediktif yang makin sering dan makin berat, lalu alert kualitas dan kondisi mesin,
     berakhir pada hari perbaikan (alert downtime). Jarak antar-perbaikan 14 sampai 60 hari, sesuai catatan perbaikan CMM dan Contour.
  2. Latar belakang: alert ketersediaan data atau prediktif ringan yang muncul sesekali pada hari operasi (Senin sampai Sabtu).
  3. Beberapa hari gangguan koneksi: banyak alert ketersediaan data dalam satu hari.

Semua alert yang dibuat berstatus 'selesai' dan hanya sampai kemarin, jadi angka "Alert aktif" dan KPI lain tidak berubah.
Downtime sengaja tidak diisi: tabel downtime_events dipakai menghitung Availability, jadi mengisinya akan mengubah angka KPI.
Penanda baris isian: trigger_detail berisi {"riwayat": true}. Hanya baris bertanda ini yang dihapus oleh --hapus dan --ulang."""
import argparse
import json
import random
from datetime import datetime, timedelta, timezone

from .db import init_db

WIB = timezone(timedelta(hours=7))
PENANDA = '%"riwayat": true%'

JUDUL = {
    "prediktif": "Risiko penurunan kondisi meningkat",
    "kondisi_mesin": "Pesan error pada mesin",
    "kualitas": "Quality rate di bawah batas",
    "jadwal_maintenance": "Pekerjaan maintenance melewati tenggat",
    "downtime": "Mesin berhenti (STOPPED) pada jam operasi",
    "ketersediaan_data": "Data mesin terlambat diterima",
}
CATATAN = {
    "prediktif": ["Diperiksa teknisi, kondisi kembali normal.", "Pemeriksaan dilakukan lebih awal, komponen dibersihkan dan dilumasi."],
    "kondisi_mesin": ["Pesan error diperiksa dan dihapus setelah mesin diuji ulang.", "Teknisi memeriksa mesin dan mengembalikannya ke kondisi normal."],
    "kualitas": ["Probe dan kalibrasi diperiksa, hasil ukur kembali dalam batas.", "Kalibrasi ulang dilakukan, quality rate pulih."],
    "jadwal_maintenance": ["Pekerjaan dijadwalkan ulang dan sudah dikerjakan."],
    "downtime": ["Mesin diperbaiki dan kembali berjalan.", "Penyebab henti ditangani, mesin kembali beroperasi."],
    "ketersediaan_data": ["Koneksi agent MTConnect pulih.", "Gateway sensor diperiksa, data masuk kembali."],
}


def _waktu(hari, rnd):
    """Waktu acak pada jam operasi (07:00 sampai 22:59 WIB) di tanggal WIB 'hari', dikembalikan dalam UTC."""
    return datetime(hari.year, hari.month, hari.day, rnd.randint(7, 22), rnd.randint(0, 59), rnd.randint(0, 59), tzinfo=WIB).astimezone(timezone.utc)


def rencana_mesin(rnd, awal, akhir):
    """{tanggal: [(kategori, severity), ...]} untuk satu mesin."""
    hasil = {}

    def tambah(d, kat, sev):
        if awal <= d <= akhir:
            hasil.setdefault(d, []).append((kat, sev))

    d = awal + timedelta(days=rnd.randint(8, 30))
    while d <= akhir + timedelta(days=9):
        panjang = rnd.randint(4, 9)
        for k in range(panjang + 1):
            hari = d - timedelta(days=panjang - k)
            p = k / panjang
            if hari.weekday() == 6 and rnd.random() < 0.85:
                continue                                    # Minggu hampir tidak ada operasi
            for _ in range(1 + int(p * 3) + rnd.randint(0, 1)):
                if p < 0.34:
                    tambah(hari, "prediktif", rnd.choice(["rendah", "sedang"]))
                elif p < 0.67:
                    tambah(hari, rnd.choice(["prediktif", "prediktif", "kualitas"]), rnd.choice(["sedang", "tinggi"]))
                else:
                    tambah(hari, rnd.choice(["prediktif", "kualitas", "kondisi_mesin"]), rnd.choice(["tinggi", "kritis"]))
        for _ in range(rnd.randint(1, 3)):
            tambah(d, "downtime", "sedang")
        if rnd.random() < 0.4:
            tambah(d + timedelta(days=rnd.randint(1, 3)), "jadwal_maintenance", "rendah")
        d += timedelta(days=rnd.randint(14, 60))

    h = awal
    while h <= akhir:
        if h.weekday() < 6:
            if rnd.random() < 0.07:
                tambah(h, "ketersediaan_data", rnd.choice(["informasi", "rendah"]))
            if rnd.random() < 0.03:
                tambah(h, "prediktif", "informasi")
        h += timedelta(days=1)

    for _ in range(rnd.randint(1, 3)):
        h = awal + timedelta(days=rnd.randint(0, (akhir - awal).days))
        for _ in range(rnd.randint(5, 11)):
            tambah(h, "ketersediaan_data", rnd.choice(["rendah", "sedang"]))
    return hasil


def hapus(con):
    ids = [r[0] for r in con.execute("SELECT alert_id FROM alerts WHERE trigger_detail LIKE ?", (PENANDA,))]
    for i in range(0, len(ids), 500):
        blok = ids[i:i + 500]
        tanda = ",".join("?" * len(blok))
        con.execute(f"DELETE FROM alert_events WHERE alert_id IN ({tanda})", blok)
        con.execute(f"DELETE FROM alerts WHERE alert_id IN ({tanda})", blok)
    con.commit()
    return len(ids)


def isi(con, seed, hari):
    sekarang = datetime.now(timezone.utc)
    akhir = datetime.now(WIB).date() - timedelta(days=1)
    awal = akhir - timedelta(days=hari - 1)
    mesin = [r[0] for r in con.execute("SELECT machine_id FROM machines ORDER BY machine_id")]
    if not mesin:
        raise SystemExit("Belum ada mesin di backend.db. Jalankan dulu: python -m backend.seed")
    tek = con.execute("SELECT user_id, username FROM users WHERE username='teknisi'").fetchone()
    tek_id, tek_nama = (tek[0], tek[1]) if tek else (None, "teknisi")
    total = 0
    for mid in mesin:
        rnd = random.Random(seed * 1000 + mid)
        for tgl, daftar in sorted(rencana_mesin(rnd, awal, akhir).items()):
            for kat, sev in daftar:
                dibuat = _waktu(tgl, rnd)
                diakui = dibuat + timedelta(minutes=rnd.randint(5, 90))
                selesai = min(dibuat + timedelta(hours=rnd.randint(1, 36)), sekarang - timedelta(minutes=1))
                diakui = min(diakui, selesai)
                f = lambda x: x.isoformat()
                judul = JUDUL[kat]
                aid = con.execute(
                    "INSERT INTO alerts(machine_id, alert_type, severity, alert_status, created_at, updated_at, acknowledged_by, acknowledged_at, resolved_at, resolution_notes, category, title, trigger_detail) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, kat, sev, "selesai", f(dibuat), f(selesai), tek_id, f(diakui), f(selesai), rnd.choice(CATATAN[kat]), kat, judul, json.dumps({"riwayat": True}))).lastrowid
                con.executemany("INSERT INTO alert_events(alert_id, user_id, username, event_type, detail, created_at) VALUES (?,?,?,?,?,?)", [
                    (aid, None, "sistem", "dibuat", json.dumps({"kategori": kat, "severity": sev, "judul": judul}, ensure_ascii=False), f(dibuat)),
                    (aid, tek_id, tek_nama, "diakui", None, f(diakui)),
                    (aid, tek_id, tek_nama, "diselesaikan", None, f(selesai)),
                ])
                total += 1
    con.commit()
    return total, awal, akhir


def main():
    p = argparse.ArgumentParser(description="Isi riwayat alert 1 tahun (data contoh) untuk grafik Alert Calendar.")
    p.add_argument("--ulang", action="store_true", help="hapus isian lama lalu isi ulang")
    p.add_argument("--hapus", action="store_true", help="hapus isian saja")
    p.add_argument("--hari", type=int, default=365, help="panjang riwayat dalam hari (bawaan 365)")
    p.add_argument("--seed", type=int, default=2027, help="angka acak; seed sama menghasilkan pola yang sama")
    a = p.parse_args()
    con = init_db()
    if a.hapus:
        print(f"Dihapus: {hapus(con)} alert riwayat.")
        return
    ada = con.execute("SELECT COUNT(*) FROM alerts WHERE trigger_detail LIKE ?", (PENANDA,)).fetchone()[0]
    if ada and not a.ulang:
        print(f"Riwayat sudah terisi ({ada} alert). Tidak ada yang ditambah. Pakai --ulang untuk mengisi ulang.")
        return
    if ada:
        print(f"Menghapus {hapus(con)} alert riwayat lama.")
    n, awal, akhir = isi(con, a.seed, a.hari)
    print(f"Selesai: {n} alert riwayat dibuat untuk {awal} sampai {akhir}. Semuanya berstatus selesai.")


if __name__ == "__main__":
    main()