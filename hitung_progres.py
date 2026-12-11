"""
Tabel progres proyek (versi lengkap). Jalankan di terminal:  python hitung_progres.py
Ubah angka di TAHAPAN: (nama, bobot, persen selesai). Bobot diskalakan otomatis agar jumlahnya 100.
"""
import sys

TAHAPAN = [
    ("Pengumpulan dan pemahaman data (XML, catatan perbaikan)", 5,  100.0),
    ("Perancangan database",                                    5,  100.0),
    ("Pembuatan dataset (generator, fitur, label, split)",      15, 100.0),
    ("Validasi dataset",                                        5,  100.0),
    ("Model prediksi",                                          20, 100.0),
    ("Backend",                                                 20, 87.5),
    ("Streaming MTConnect (Mock Agent dan klien)",              5,  100.0),
    ("Koneksi ke Agent MTConnect mesin asli",                   5,  0.0),
    ("Dashboard",                                               15, 5.0),
    ("Pengujian sistem",                                        5,  20.0),
    ("Dokumentasi",                                             5,  30.0),
]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    jml = sum(b for _, b, _ in TAHAPAN)
    f = lambda x: f"{x:.1f}".replace(".", ",")
    rows, total = [], 0.0
    for i, (nama, bobot, pct) in enumerate(TAHAPAN, 1):
        bobot = bobot * 100 / jml
        kon = bobot * pct / 100
        total += kon
        rows.append((f"{i}. {nama}", f(bobot), f"{f(pct)}%", f(kon)))
    w0 = max(len(r[0]) for r in rows) + 4
    garis = "─" * (w0 + 10 + 12 + 12)
    print()
    print(f"{'Tahap':<{w0}}{'Bobot':<10}{'Selesai':<12}{'Kontribusi'}")
    print(garis)
    for r in rows:
        print(f"{r[0]:<{w0}}{r[1]:<10}{r[2]:<12}{r[3]}")
    print(garis)
    print(f"{'Total':<{w0}}{'':<10}{'':<12}{f(total)}%")
    print()


if __name__ == "__main__":
    main()