"""Pengirim notifikasi email/webhook. Jalankan di terminal terpisah dari folder magang_ahm selama server menyala:
    python kirim_notifikasi_tertunda.py            (terus berjalan, cek antrean tiap 15 detik; hentikan dengan Ctrl+C)
    python kirim_notifikasi_tertunda.py --sekali   (kirim yang menunggu sekali lalu selesai)"""
import sys, time
from backend.db import init_db
from backend.layanan_notifikasi import proses

sekali = "--sekali" in sys.argv
db = init_db()
try:
    while True:
        h = proses(db)
        if sekali or any(h.values()):
            print(time.strftime("%H:%M:%S"), h)
        if sekali:
            break
        time.sleep(15)
except KeyboardInterrupt:
    print("Dihentikan.")
