"""Tren histori dan proyeksi Health Index per mesin (kotak "Tren Health Index" di Manajemen Mesin).

Sumber: kolom health_index pada prediction_results, yaitu angka yang sama dengan cincin skor di daftar mesin.
Langkah:
  1. Ambil riwayat tiap mesin pada `hari` terakhir (dihitung mundur dari data terbaru di seluruh mesin, bukan dari jam server,
     jadi semua mesin selaras dan data simulasi yang berhenti beberapa hari lalu tetap tampil utuh).
  2. Rata-ratakan per ember waktu (6 jam bila hari <= 14, selain itu 1 hari), celah antar ember diisi interpolasi linear.
  3. Proyeksi: pemulusan eksponensial ganda (Holt) dengan tren yang diredam (phi 0,95), jadi tren tidak melaju terus tanpa batas.
     Pita = +/- 1,28 x simpangan galat satu langkah x akar(langkah), kira-kira rentang 80 persen. Nilai dijepit ke 0 sampai 100.
  4. `menuju_batas`: ember proyeksi pertama yang nilai tengahnya turun di bawah batas Waspada (65), bila ada.
Minimal MIN_EMBER ember berisi data; kurang dari itu tersedia=false, tidak ditebak.
Ini ESTIMASI KASAR dari tren angka, bukan keluaran model prediksi dan bukan jaminan waktu rusak."""
import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query

from .db import get_db
from .security import butuh_izin

router = APIRouter()

BATAS_SEHAT, BATAS_WASPADA = 85.0, 65.0
MIN_EMBER = 4
ALFA, BETA, PHI = 0.5, 0.2, 0.95
Z80 = 1.28
CATATAN = "Estimasi kasar dari tren Health Index (pemulusan eksponensial ganda dengan tren diredam). Bukan keluaran model prediksi dan bukan jaminan waktu kerusakan."


def _ms(iso):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def _ember(titik, langkah_ms):
    """titik: [(ms, nilai)] -> deret teratur [(ms_awal_ember, rata-rata)] dengan celah diisi interpolasi linear."""
    per = {}
    for ms, v in titik:
        per.setdefault(ms // langkah_ms, []).append(v)
    if not per:
        return [], 0
    asli = {k: sum(v) / len(v) for k, v in per.items()}
    k0, k1 = min(asli), max(asli)
    ada = sorted(asli)
    out, j = [], 0
    for k in range(k0, k1 + 1):
        if k in asli:
            out.append((k * langkah_ms, asli[k]))
            continue
        while ada[j + 1] < k:
            j += 1
        a, b = ada[j], ada[j + 1]
        out.append((k * langkah_ms, asli[a] + (asli[b] - asli[a]) * (k - a) / (b - a)))
    return out, len(asli)


def proyeksi_holt(nilai, langkah_ke_depan):
    """Mengembalikan (daftar (tengah, bawah, atas) per langkah, kemiringan per langkah). Murni, tanpa database."""
    level, tren = nilai[0], (nilai[-1] - nilai[0]) / max(1, len(nilai) - 1) if len(nilai) > 1 else 0.0
    galat = []
    for y in nilai[1:]:
        taksir = level + PHI * tren
        galat.append(y - taksir)
        baru = ALFA * y + (1 - ALFA) * taksir
        tren = BETA * (baru - level) + (1 - BETA) * PHI * tren
        level = baru
    sd = math.sqrt(sum(e * e for e in galat) / len(galat)) if galat else 0.0
    out, kumulatif = [], 0.0
    for h in range(1, langkah_ke_depan + 1):
        kumulatif += PHI ** h
        tengah = level + kumulatif * tren
        lebar = Z80 * sd * math.sqrt(h)
        out.append((max(0.0, min(100.0, tengah)), max(0.0, min(100.0, tengah - lebar)), max(0.0, min(100.0, tengah + lebar))))
    return out, tren


@router.get("/api/health-forecast", tags=["Mesin"])
def proyeksi_health(hari: int = Query(30, ge=3, le=180, description="Panjang riwayat dalam hari, dihitung mundur dari data terbaru"),
                    ke_depan: int = Query(7, ge=1, le=30, description="Panjang proyeksi dalam hari"),
                    db=Depends(get_db), u=Depends(butuh_izin("machine.lihat"))):
    """Riwayat Health Index dan proyeksinya untuk semua mesin, siap digambar sebagai satu grafik garis."""
    langkah_ms = (6 if hari <= 14 else 24) * 3600 * 1000
    mesin = db.execute("SELECT machine_id, machine_code, machine_name FROM machines ORDER BY machine_code").fetchall()
    mentah = {}
    for m in mesin:
        baris = db.execute("SELECT COALESCE(window_start, predicted_at) AS waktu, health_index FROM prediction_results WHERE machine_id=? AND health_index IS NOT NULL", (m["machine_id"],)).fetchall()
        titik = [(ms, float(r["health_index"])) for r in baris if (ms := _ms(r["waktu"])) is not None]
        mentah[m["machine_id"]] = sorted(titik)
    terbaru = max((t[-1][0] for t in mentah.values() if t), default=None)
    out = []
    for m in mesin:
        dasar = {"machine_id": m["machine_id"], "machine_code": m["machine_code"], "machine_name": m["machine_name"]}
        if terbaru is None:
            out.append({**dasar, "tersedia": False, "alasan": "Belum ada prediksi", "riwayat": [], "proyeksi": []})
            continue
        awal = terbaru - hari * 24 * 3600 * 1000
        deret, n_asli = _ember([t for t in mentah[m["machine_id"]] if t[0] >= awal], langkah_ms)
        riwayat = [[ms, round(v, 2)] for ms, v in deret]
        if n_asli < MIN_EMBER:
            out.append({**dasar, "tersedia": False, "alasan": f"Baru {n_asli} titik data pada periode ini, minimal {MIN_EMBER} untuk proyeksi", "riwayat": riwayat, "proyeksi": []})
            continue
        langkah = max(1, round(ke_depan * 24 * 3600 * 1000 / langkah_ms))
        hasil, tren = proyeksi_holt([v for _, v in deret], langkah)
        t_akhir = deret[-1][0]
        proyeksi = [[t_akhir + (i + 1) * langkah_ms, round(a, 2), round(b, 2), round(c, 2)] for i, (a, b, c) in enumerate(hasil)]
        batas = next(({"batas": BATAS_WASPADA, "ms": p[0], "hari": round((p[0] - t_akhir) / 86400000, 1)} for p in proyeksi if p[1] < BATAS_WASPADA), None) if deret[-1][1] >= BATAS_WASPADA else None
        out.append({**dasar, "tersedia": True, "riwayat": riwayat, "proyeksi": proyeksi, "terakhir": {"ms": t_akhir, "nilai": round(deret[-1][1], 2)},
                    "kemiringan_per_hari": round(tren * 24 * 3600 * 1000 / langkah_ms, 3), "menuju_batas": batas})
    return {"mesin": out, "langkah_jam": langkah_ms // 3600000, "batas": {"sehat": BATAS_SEHAT, "waspada": BATAS_WASPADA}, "terbaru_ms": terbaru, "catatan": CATATAN}