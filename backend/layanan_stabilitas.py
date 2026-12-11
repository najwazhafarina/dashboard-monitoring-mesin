"""Stabilitas model prediksi: pergeseran data masukan (PSI) yang dihitung dari data live, ditambah status model dan jadwal pemeriksaannya.

Yang dihitung di sini adalah TANDA BAHAYA DINI, bukan akurasi model. Akurasi baru terbukti setelah ada kerusakan nyata.

Cara kerja angka live (satu angka per titik data, kira-kira tiap detik):
  1. Ambil titik sensor live terakhir tiap mesin (tabel live_sensor), dipotong pada JENDELA_TITIK terakhir (bawaan 3600 titik, sekitar 1 jam).
  2. Untuk tiap sinyal, nilai normal waktu pelatihan diambil dari signal_catalog (rata-rata dan simpangan baku), sama dengan skor kesehatan live.
     Sebaran normal itu dipotong menjadi 10 kotak berpeluang sama (persentil 10, 20, ... 90). Pada data normal, tiap kotak berisi sekitar 10% titik.
  3. PSI satu sinyal = jumlah (porsi_nyata - 0,10) x ln(porsi_nyata / 0,10) di semua kotak. Patokan umum: < 0,10 stabil, 0,10 sampai 0,25 mulai bergeser, >= 0,25 bergeser jelas.
  4. Satu angka gabungan = rata-rata PSI dari sinyal yang paling bergeser, sebanyak porsi model.maks_fitur_bergeser dari seluruh sinyal (dibulatkan ke atas).
     Jadi angka gabungan >= batas (model.ambang_drift_psi) kira-kira sama dengan aturan pemantau 24 jam: "porsi sinyal yang bergeser sudah terlalu besar".
Penilaian DITAHAN (angka tidak dihitung, bukan diganti nol) bila: di luar jam operasi (Senin sampai Sabtu 07:00 sampai 23:00 WIB, sama dengan aturan downtime),
data live terlambat, titik dalam jendela kurang dari MIN_TITIK, atau lebih dari BATAS_RUSAK titik memuat nilai yang jelas rusak (bukan angka, atau jauh di luar sebaran normal).
Pelatihan ulang TIDAK dipicu dari sini. Pemicunya tetap pemantau 24 jam di layanan_siklus.py. Data yang diragukan tidak boleh dipakai melatih ulang model, jadi di sini ia hanya ditandai.
Data adalah SIMULASI selama sumbernya simulator sensor."""
import json
import math
import sqlite3
import time
from bisect import bisect_right
from collections import deque
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

from fastapi import APIRouter, Depends, HTTPException, Query

from . import layanan_live as ll
from . import layanan_prediksi as lp
from . import layanan_siklus as ls
from .db import DATASET_DB, get_db
from .layanan_alert import WIB
from .pengaturan import ambil
from .security import butuh_izin

router = APIRouter(prefix="/api/machines", tags=["Model"])

JENDELA_TITIK = 3600      # titik yang dibandingkan dengan pola normal (sekitar 1 jam pada 1 titik per detik). Jendela 5 menit terlalu pendek: suhu dan sinyal lambat lain
                          # hanya melewati sepotong sebaran normalnya, sehingga PSI selalu tinggi walau tidak ada pergeseran sungguhan.
MIN_TITIK = 600           # kurang dari ini (sekitar 10 menit), sebaran belum cukup untuk dibandingkan
BATAS_WASPADA = 0.10      # PSI mulai bergeser
BATAS_RUSAK = 0.10        # porsi titik rusak yang masih ditoleransi
Z_RUSAK = 10.0            # nilai sejauh ini dari rata-rata normal dianggap rusak (bukan sekadar bergeser)
JUMLAH_KOTAK = 10
MAKS_SERI_DETIK = 600
JENDELA_SKOR = 24         # jumlah jendela 4 jam yang ditampilkan

_Z = [NormalDist().inv_cdf(i / JUMLAH_KOTAK) for i in range(1, JUMLAH_KOTAK)]
_cache = {}   # kode -> (ms titik terakhir, porsi, hasil)


def _sekarang_ms():
    return int(time.time() * 1000)   # diganti pengujian


def dalam_jam_operasi(ms):
    """Aturan yang sama dengan layanan_alert._jam_operasi: Senin sampai Sabtu, 07:00 sampai 23:00 WIB."""
    d = datetime.fromtimestamp(ms / 1000, WIB)
    return d.weekday() < 6 and 7 <= d.hour < 23


def dasar_sinyal(machine_type):
    """{sinyal: (rata normal, sd normal)}: nilai bawaan, ditimpa signal_catalog bila terbaca."""
    jenis = ll._jenis(machine_type)
    d = {**ll.BAWAAN_LAIN, **ll.BAWAAN_KESEHATAN[jenis], **ll._katalog(machine_type)}
    return {n: (m, s) for n, (m, s, _u) in d.items() if s}


def psi_dari_hitungan(hitungan, n):
    if n <= 0:
        return 0.0
    s = 0.0
    e = 1.0 / JUMLAH_KOTAK
    for c in hitungan:
        a = max(c / n, 1e-4)
        s += (a - e) * math.log(a / e)
    return s


def hitung_stabilitas(titik, dasar, porsi_gabungan, jendela=JENDELA_TITIK, min_titik=MIN_TITIK):
    """titik: [(ms, {sinyal: nilai})] urut waktu naik (SUDAH disaring jam operasi). dasar: {sinyal: (rata, sd)}.
    Mengembalikan {'seri': [(ms, gabungan)], 'akhir': {...}}. 'akhir' memuat PSI per sinyal pada titik terakhir, jumlah titik jendela, dan porsi titik rusak."""
    sinyal = [n for n in dasar if any(n in v for _, v in titik)]
    hit = {n: [0] * JUMLAH_KOTAK for n in sinyal}
    jml = {n: 0 for n in sinyal}
    antri = deque()                   # tiap elemen: (ms, {sinyal: kotak}, rusak)
    seri, akhir = [], None
    k = max(1, math.ceil(porsi_gabungan * len(sinyal))) if sinyal else 0
    tepi = {n: [dasar[n][0] + z * dasar[n][1] for z in _Z] for n in sinyal}
    for ms, v in titik:
        kotak, rusak = {}, False
        for n in sinyal:
            x = v.get(n)
            mu, sd = dasar[n]
            if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x) or abs((x - mu) / sd) > Z_RUSAK:
                if n in v:
                    rusak = True
                continue
            kotak[n] = bisect_right(tepi[n], x)
        antri.append((ms, kotak, rusak))
        for n, b in kotak.items():
            hit[n][b] += 1
            jml[n] += 1
        if len(antri) > jendela:
            _, lama, _ = antri.popleft()
            for n, b in lama.items():
                hit[n][b] -= 1
                jml[n] -= 1
        if len(antri) < min_titik:
            continue
        per = {n: psi_dari_hitungan(hit[n], jml[n]) for n in sinyal if jml[n] >= min_titik}
        if not per:
            continue
        atas = sorted(per.values(), reverse=True)[:k]
        gab = sum(atas) / len(atas)
        seri.append((ms, gab))
        akhir = {"ms": ms, "per_sinyal": per, "gabungan": gab, "titik": len(antri), "rusak": sum(1 for a in antri if a[2]) / len(antri),
                 "mulai_ms": antri[0][0]}
    return {"seri": seri, "akhir": akhir}


def _tahap_status(psi, ambang):
    return "perlu_latih_ulang" if psi >= ambang else "waspada" if psi >= BATAS_WASPADA else "stabil"


def _model_aktif(db, kode, mesin):
    a = ls._aktif(db, kode, "risiko")
    if not a:
        ls.pastikan_registry(db)   # registry belum terisi (mis. server baru menyala): daftarkan berkas model yang ada, lalu baca lagi
        a = ls._aktif(db, kode, "risiko")
    if not a:
        return None
    info = {"versi": a["version"], "dilatih_pada": a["trained_at"], "umur_hari": (ls.now() - ls._dt(a["trained_at"])).days, "algoritma": None, "n_fitur": None}
    # algoritma dan jumlah fitur dari dataset.db (model_final); mesin salinan memakai model mesin asal bertipe sama
    asal = kode
    try:
        con = sqlite3.connect(f"file:{DATASET_DB}?mode=ro", uri=True, timeout=2)
        try:
            r = con.execute("SELECT model_name, n_features FROM model_final WHERE machine_id=?", (kode,)).fetchone()
            if r is None:
                asal = "CONTOUR1" if ll._jenis(mesin["machine_type"]) == "contour" else "CMM1"
                r = con.execute("SELECT model_name, n_features FROM model_final WHERE machine_id=?", (asal,)).fetchone()
        finally:
            con.close()
        if r:
            info["algoritma"], info["n_fitur"] = r[0], r[1]
    except sqlite3.Error:
        pass
    return info


def _alur_model(db, kode, status_live):
    """Tahap yang sedang dijalani model: perlu_latih_ulang, sedang_dilatih, kandidat_diuji, atau aktif. Mengikuti alur nyata di layanan_siklus."""
    jalan = db.execute("SELECT job_id, trigger, started_at FROM model_retrain_jobs WHERE machine_code=? AND status='berjalan'", (kode,)).fetchone()
    cand = db.execute("SELECT version, created_at FROM model_registry WHERE machine_code=? AND jenis='risiko' AND status='kandidat' ORDER BY registry_id DESC LIMIT 1", (kode,)).fetchone()
    cek = db.execute("SELECT checked_at, status, detail FROM model_checks WHERE machine_code=? ORDER BY check_id DESC LIMIT 1", (kode,)).fetchone()
    akhir = db.execute("SELECT job_id, status, trigger, started_at, finished_at FROM model_retrain_jobs WHERE machine_code=? ORDER BY job_id DESC LIMIT 1", (kode,)).fetchone()
    terpicu = []
    if cek:
        try:
            terpicu = json.loads(cek["detail"]).get("pemicu_terpicu", [])
        except (ValueError, TypeError):
            terpicu = []
    if jalan:
        tahap = "sedang_dilatih"
    elif cand:
        tahap = "kandidat_diuji"
    elif status_live == "perlu_latih_ulang" or (cek and cek["status"] == "perlu_retrain"):
        tahap = "perlu_latih_ulang"
    else:
        tahap = "aktif"
    interval = ambil(db, "model.interval_cek_jam")
    oto = ambil(db, "model.cek_otomatis")
    return {
        "tahap": tahap,
        "pelatihan_berjalan": {"mulai": jalan["started_at"], "pemicu": jalan["trigger"]} if jalan else None,
        "kandidat": {"versi": cand["version"], "dibuat": cand["created_at"]} if cand else None,
        "pelatihan_terakhir": {"status": akhir["status"], "pemicu": akhir["trigger"], "mulai": akhir["started_at"], "selesai": akhir["finished_at"]} if akhir else None,
        "pemeriksaan_terakhir": cek["checked_at"] if cek else None,
        "pemeriksaan_berikutnya": (ls._iso(ls._dt(cek["checked_at"]) + timedelta(hours=interval)) if cek else None) if oto else None,
        "pemeriksaan_otomatis": bool(oto),
        "status_pemeriksaan": cek["status"] if cek else None,
        "pemicu_terpicu": terpicu,
    }


def _skor_jendela(db, machine_id):
    rows = db.execute("SELECT window_start, predicted_at, prediction_score, risk_level FROM prediction_results WHERE machine_id=? ORDER BY prediction_id DESC LIMIT ?", (machine_id, JENDELA_SKOR)).fetchall()
    return [{"mulai": r["window_start"] or r["predicted_at"], "skor": round(r["prediction_score"], 4), "level": r["risk_level"]} for r in reversed(rows)]


def _hitung_mesin(kode, mesin_type, porsi):
    """Bagian berat (baca titik, hitung PSI). Di-cache sampai titik baru masuk."""
    ll._pastikan_tabel()
    con = ll._buka()
    try:
        akhir = con.execute("SELECT MAX(ts_ms) FROM live_sensor WHERE machine_code=?", (kode,)).fetchone()[0]
        if akhir is None:
            return None
        ada = _cache.get(kode)
        if ada and ada[0] == akhir and ada[1] == porsi:
            return ada[2]
        # ambil cukup titik untuk satu jendela penuh ditambah seri MAKS_SERI_DETIK, bahkan bila jam di luar operasi ikut terambil
        rows = con.execute("SELECT ts_ms, vals FROM live_sensor WHERE machine_code=? ORDER BY ts_ms DESC LIMIT ?", (kode, JENDELA_TITIK + MAKS_SERI_DETIK + 120)).fetchall()
    finally:
        con.close()
    rows.reverse()
    titik = [(ms, json.loads(v)) for ms, v in rows if dalam_jam_operasi(ms)]
    hasil = hitung_stabilitas(titik, dasar_sinyal(mesin_type), porsi)
    isi = {"akhir_ms": akhir, "titik_jam_operasi": len(titik), **hasil}
    _cache[kode] = (akhir, porsi, isi)
    return isi


@router.get("/{machine_id}/model-stability", summary="Stabilitas model: pergeseran data live, status model, dan jadwal pemeriksaan")
def stabilitas_model(machine_id: int,
                     detik: int = Query(90, ge=10, le=MAKS_SERI_DETIK, description="Berapa detik terakhir deret angka yang diminta"),
                     sejak: int = Query(None, description="Epoch milidetik. Bila diisi, deret hanya memuat titik yang lebih baru dari ini (untuk polling ringan tiap 1 sampai 2 detik)."),
                     db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Angka pergeseran data (PSI) gabungan yang bergerak mengikuti data live, status Stabil/Waspada/Perlu dilatih ulang, skor tiap jendela 4 jam,
    model aktif (versi, umur), dan kapan pemeriksaan terakhir dan berikutnya. Penilaian ditahan di luar jam operasi atau saat data terlambat atau diragukan."""
    m = db.execute("SELECT machine_id, machine_code, machine_name, machine_type FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    kode = m["machine_code"]
    ambang = float(ambil(db, "model.ambang_drift_psi"))
    porsi = float(ambil(db, "model.maks_fitur_bergeser"))
    sekarang = _sekarang_ms()
    keluar = {
        "machine_code": kode, "machine_name": m["machine_name"], "label_simulasi": lp.LABEL_SIMULASI, "sekarang_ms": sekarang,
        "jam_operasi": dalam_jam_operasi(sekarang), "batas": {"waspada": BATAS_WASPADA, "lewat": ambang},
        "jendela_titik": JENDELA_TITIK, "model": _model_aktif(db, kode, m), "jendela": _skor_jendela(db, machine_id),
    }
    try:
        isi = _hitung_mesin(kode, m["machine_type"], porsi)
    except sqlite3.Error as e:
        isi = None
        keluar["alasan"] = f"Penyimpanan live tidak bisa dibuka: {e}"
    status, tahan, psi, sinyal, seri, titik_terakhir = "ditahan", None, None, [], [], None
    akhir = None
    if isi is None:
        tahan = "tanpa_data"
    else:
        titik_terakhir = isi["akhir_ms"]
        akhir = isi["akhir"]
        umur = max(0.0, (sekarang - titik_terakhir) / 1000)
        if not keluar["jam_operasi"]:
            tahan = "luar_jam_operasi"
        elif umur > ll._usang_detik():
            tahan = "data_terlambat"
        elif akhir is None:
            tahan = "data_kurang"
        elif akhir["rusak"] > BATAS_RUSAK:
            tahan = "data_diragukan"
    if akhir is not None:
        dari = titik_terakhir - detik * 1000
        seri = [{"t": ms, "psi": round(g, 4)} for ms, g in isi["seri"] if ms >= dari and (sejak is None or ms > sejak)]
        sinyal = sorted(({"nama": n, "psi": round(p, 4), "bergeser": p >= ambang} for n, p in akhir["per_sinyal"].items()), key=lambda x: -x["psi"])
        keluar.update({"psi_terakhir": round(akhir["gabungan"], 4), "psi_terakhir_ms": akhir["ms"], "titik_jendela": akhir["titik"], "porsi_rusak": round(akhir["rusak"], 3),
                       "porsi_bergeser": round(sum(1 for x in sinyal if x["bergeser"]) / len(sinyal), 3) if sinyal else 0.0})
        if tahan is None:
            psi = round(akhir["gabungan"], 4)
            status = _tahap_status(psi, ambang)
    keluar.update({"tersedia": isi is not None, "status": status, "alasan_tahan": tahan, "psi": psi, "titik_terakhir_ms": titik_terakhir, "sinyal": sinyal, "seri": seri})
    keluar["alur"] = _alur_model(db, kode, status)
    return ls._tanpa_nan(keluar)