"""
Pemeriksa hasil streaming (Live Mode).   Pemakaian: python cek_live.py [--live live_stream.db] [--db dataset.db]
Hanya membaca. Keluar dengan kode 1 kalau ada pemeriksaan yang gagal.
Memeriksa: tidak ada nomor urut ganda, urutan tidak bolong (kecuali tercatat di live_gaps), cap waktu tidak mundur,
data live menyambung SETELAH data historis, dan tiap data item dikenal di data_item_definitions.
"""
import argparse
import os
import sqlite3
import sys

gagal = 0


def cek(judul, masalah):
    global gagal
    m = list(masalah)
    if m:
        gagal += 1
        print(f"[GAGAL] {judul}")
        for x in m[:6]:
            print("        -", x)
        if len(m) > 6:
            print(f"        ... dan {len(m) - 6} lainnya")
    else:
        print(f"[ OK  ] {judul}")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", default=os.path.join(here, "live_stream.db"))
    ap.add_argument("--db", default=os.path.join(here, "dataset.db"))
    a = ap.parse_args()
    if not os.path.exists(a.live):
        sys.exit(f"{a.live} tidak ada. Jalankan stream_client.py dulu.")
    lv = sqlite3.connect(a.live)
    q = lambda s, p=(): lv.execute(s, p).fetchall()
    n = q("SELECT COUNT(*) FROM live_observations")[0][0]
    if n == 0:
        sys.exit("live_observations kosong.")
    # nomor urut tidak bolong, kecuali celah yang tercatat
    probs = []
    for dev, inst in q("SELECT DISTINCT device, instance_id FROM live_observations"):
        seqs = [r[0] for r in q("SELECT sequence FROM live_observations WHERE device=? AND instance_id=? ORDER BY sequence", (dev, inst))]
        gaps = q("SELECT expected_from, resumed_at FROM live_gaps WHERE device=? AND instance_id=?", (dev, inst))
        for a1, b1 in zip(seqs, seqs[1:]):
            if b1 != a1 + 1 and not any(g[0] <= a1 + 1 and b1 <= g[1] for g in gaps):
                probs.append(f"{dev}/{inst}: loncat {a1} -> {b1} tanpa catatan di live_gaps")
    cek("Nomor urut berurutan (celah hanya yang tercatat di live_gaps)", probs)
    cek("Cap waktu tidak mundur sepanjang nomor urut (per aliran)", (
        f"{r[0]}/{r[1]}: urutan {r[2]}" for r in q(
            """SELECT a.device, a.instance_id, b.sequence FROM live_observations a JOIN live_observations b
               ON a.device=b.device AND a.instance_id=b.instance_id AND b.sequence=a.sequence+1 WHERE b.timestamp_utc < a.timestamp_utc LIMIT 10""")))
    cek("Tidak ada data item kosong atau nilai kosong untuk Samples", (
        f"{r[0]} urutan {r[1]}" for r in q("SELECT data_item_id, sequence FROM live_observations WHERE data_item_id='' OR (element_type!='' AND value IS NULL) LIMIT 10")))
    if os.path.exists(a.db):
        hs = sqlite3.connect(a.db)
        probs = []
        for dev, mn in q("SELECT device, MIN(timestamp_utc) FROM live_observations GROUP BY 1"):
            r = hs.execute("SELECT last_timestamp_utc FROM generator_state WHERE machine_id=?", (dev,)).fetchone()
            if r and mn[:19] + "Z" <= r[0]:
                probs.append(f"{dev}: data live mulai {mn}, padahal data historis sampai {r[0]}")
        cek("Data live menyambung SETELAH data historis (tidak tumpang tindih)", probs)
        known = {r[0] for r in hs.execute("SELECT DISTINCT data_item_id FROM data_item_definitions")}
        cek("Setiap data item dikenal di data_item_definitions", (i for (i,) in q("SELECT DISTINCT data_item_id FROM live_observations") if i not in known))
    for dev, c, a1, b1 in q("SELECT device, COUNT(*), MIN(timestamp_utc), MAX(timestamp_utc) FROM live_observations GROUP BY 1"):
        print(f"[ info] {dev}: {c} pengamatan, {a1} .. {b1}")
    print()
    print("SEMUA LOLOS" if not gagal else f"{gagal} pemeriksaan GAGAL")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
