"""OEE = Availability x Performance x Quality, per mesin. Gabungan beberapa mesin = rata-rata sederhana.
Availability = MTBF / (MTBF + MTTR), dari sinyal execution (satu rentetan STOPPED = satu kali berhenti).
Quality = karakteristik dalam toleransi / total karakteristik.
Performance = output / kapasitas. Output per benda belum tercatat, jadi ANGKA SIMULASI (tetap untuk mesin dan tanggal yang sama)."""
import random

MENIT_STANDAR = {"CMM": 17, "Contour": 12}   # CMM: dari XML CMM1 (mulai s.d. perkiraan selesai); Contour: asumsi
MENIT_INTERVAL = 10                          # jarak antar data status


def _availability(db, mid, dari, sampai):
    rows = db.execute("SELECT value_text FROM machine_signals WHERE machine_id=? AND signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') "
                      "AND recorded_at>=? AND recorded_at<? ORDER BY recorded_at", (mid, dari, sampai)).fetchall()
    hidup = mati = kali = 0
    sebelum = None
    for r in rows:
        if r[0] == "STOPPED":
            mati += 1
            kali += sebelum != "STOPPED"
        else:
            hidup += 1
        sebelum = r[0]
    if not rows:
        return None, 0
    if not kali:
        return 1.0, hidup
    mtbf, mttr = hidup / kali, mati / kali
    return mtbf / (mtbf + mttr), hidup


def hitung(db, mesin, dari, sampai, kualitas):
    """mesin: baris tabel machines (machine_id). dari/sampai: teks ISO. kualitas(mid) -> persen atau None."""
    hasil = []
    for m in mesin:
        mid = m["machine_id"]
        jenis = db.execute("SELECT machine_type FROM machines WHERE machine_id=?", (mid,)).fetchone()[0]
        a, hidup = _availability(db, mid, dari, sampai)
        q = kualitas(mid)
        kapasitas = hidup * MENIT_INTERVAL / MENIT_STANDAR.get(jenis, 15)
        if a is None or q is None or kapasitas < 1:
            continue
        output = round(kapasitas * random.Random(f"{mid}-{sampai[:10]}").uniform(0.80, 0.95))
        p = output / kapasitas
        hasil.append((a * 100, p * 100, q, a * p * q))
    if not hasil:
        return None
    r = [round(sum(x[i] for x in hasil) / len(hasil), 1) for i in range(4)]
    return {"availability": r[0], "performance": r[1], "quality": r[2], "oee": r[3]}