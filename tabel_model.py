"""
Menampilkan tabel perbandingan model (tahap kestabilan) di terminal, per mesin.
Pemakaian:  python tabel_model.py             (angka dalam persen, bawaan)
            python tabel_model.py --desimal   (angka asli 0 sampai 1, sama seperti laporan)
Angka dibaca dari laporan_stabilitas.md (hasil analisis_stabilitas.py), jadi selalu sama dengan laporan.
Kolom: PR-AUC validasi (median), simpangan, PR-AUC test (median), episode terdeteksi, recall (median).
Model yang dipilih menurut aturan ditandai dengan "<< DIPILIH". Data adalah simulasi.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BERKAS = os.path.join(HERE, "laporan_stabilitas.md")
KOLOM = {  # nama kolom di laporan -> judul di tabel terminal
    "Model": "Model",
    "PR-AUC val median": "PR-AUC validasi (median)",
    "PR-AUC val simpangan": "Simpangan",
    "PR-AUC test median": "PR-AUC test (median)",
    "Episode terdeteksi (semua seed)": "Episode terdeteksi",
    "Recall (median)": "Recall (median)",
}


def baca_laporan(path):
    with open(path, encoding="utf-8") as f:
        baris = f.read().splitlines()
    hasil, mesin, pemenang, i = {}, None, {}, 0
    while i < len(baris):
        b = baris[i]
        if b.startswith("## "):
            mesin = b[3:].strip()
        m = re.search(r"Pemenang (\w+): \*\*(\w+)\*\*", b)
        if m:
            pemenang[m.group(1)] = m.group(2)
        # tabel perbandingan model = tabel pertama di bawah judul mesin yang kolom pertamanya "Model"
        if b.startswith("| Model |") and mesin and mesin not in hasil:
            judul = [c.strip() for c in b.strip().strip("|").split("|")]
            baris_data = []
            i += 2  # lewati garis pemisah
            while i < len(baris) and baris[i].startswith("|"):
                baris_data.append([c.strip() for c in baris[i].strip().strip("|").split("|")])
                i += 1
            hasil[mesin] = (judul, baris_data)
            continue
        i += 1
    return hasil, pemenang


def ke_persen(teks, satuan="%"):
    """'0.737' -> '73.7%'. Teks yang bukan angka (misalnya '11/11') dibiarkan."""
    try:
        return f"{float(teks) * 100:.1f}{satuan}"
    except ValueError:
        return teks


def cetak(judul_tabel, header, rows):
    lebar = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    garis = "+" + "+".join("-" * (w + 2) for w in lebar) + "+"
    dobel = "+" + "+".join("=" * (w + 2) for w in lebar) + "+"
    fmt = lambda r: "| " + " | ".join(c.ljust(lebar[i]) for i, c in enumerate(r)) + " |"
    print(judul_tabel)
    print(garis)
    print(fmt(header))
    print(dobel)
    for r in rows:
        print(fmt(r))
        print(garis)
    print()


def main():
    desimal = "--desimal" in sys.argv[1:]
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if not os.path.exists(BERKAS):
        print("laporan_stabilitas.md tidak ditemukan di folder ini. Jalankan dulu: python analisis_stabilitas.py")
        sys.exit(1)
    hasil, pemenang = baca_laporan(BERKAS)
    print("PERBANDINGAN MODEL (tahap kestabilan, 4 variasi data simulasi)\n")
    for mesin, (judul, data) in hasil.items():
        idx = [judul.index(k) for k in KOLOM]
        header = [KOLOM[k] for k in KOLOM] + [""]
        if not desimal:
            header[2] = "Simpangan (poin %)"
        rows = []
        for r in data:
            tanda = "<< DIPILIH" if r[0] == pemenang.get(mesin) else ""
            sel = [r[j] for j in idx]
            if not desimal:  # kolom 0 = nama model, kolom 4 = episode (tetap apa adanya)
                sel = [sel[0], ke_persen(sel[1]), ke_persen(sel[2], " poin"), ke_persen(sel[3]), sel[4], ke_persen(sel[5])]
            rows.append(sel + [tanda])
        cetak(mesin, header, rows)
    if not desimal:
        print("Angka dalam persen (0.737 = 73.7%). Simpangan dalam poin persen: makin kecil makin stabil.")
    print("Aturan: median PR-AUC validasi tertinggi; selisih < 2 poin (0.02) diputuskan oleh simpangan terkecil.")
    print("Data adalah simulasi. Kriteria keberhasilan masih usulan yang menunggu persetujuan Pak Edwin.")


if __name__ == "__main__":
    main()