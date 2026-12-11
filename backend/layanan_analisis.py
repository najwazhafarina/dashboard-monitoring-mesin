"""Tahap C: pemantauan risiko dari waktu ke waktu, perbandingan antarmesin, dan informasi model prediksi.
Semua hasil berbasis model yang dilatih dengan data simulasi, jadi diberi label SIMULASI."""
import os
import sqlite3
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query

from . import layanan_pantau as pantau
from . import layanan_prediksi as lp
from .db import DATASET_DB, ROOT, get_db
from .security import butuh_izin

router = APIRouter()
URUTAN_RISIKO = {"RENDAH": 0, "SEDANG": 1, "TINGGI": 2}
BATAS_ESTIMASI_JAM = 720   # estimasi lebih jauh dari 30 hari tidak dilaporkan: terlalu jauh dari data yang dipakai
R2_MIN = 0.3


def estimasi_menuju_risiko_tinggi(db, machine_id, kode):
    """Perkiraan kasar kapan skor mencapai ambang TINGGI, dari garis tren (regresi linear) skor pada jendela waktu terbaru.
    BUKAN sisa umur atau waktu sampai rusak: model hanya menilai apakah kondisi menurun. Hasil tersedia=false bila datanya tidak cukup atau trennya tidak jelas."""
    from .pengaturan import ambil
    dasar = {"metode": "Regresi linear skor terhadap waktu jendela, lalu waktu yang dibutuhkan garis itu untuk mencapai ambang TINGGI", "label_simulasi": lp.LABEL_SIMULASI}
    try:
        ambang = lp.model_mesin(kode)["ambang_tinggi"]
    except FileNotFoundError:
        return {**dasar, "tersedia": False, "alasan": "Model mesin ini tidak ditemukan"}
    mn, mx = ambil(db, "estimasi.min_titik"), ambil(db, "estimasi.maks_titik")
    rows = db.execute("SELECT window_start, prediction_score FROM prediction_results WHERE machine_id=? AND window_start IS NOT NULL ORDER BY prediction_id DESC LIMIT ?", (machine_id, mx * 3)).fetchall()
    per_ws = {}
    for r in rows:                      # prediksi terbaru menang bila jendela yang sama dinilai berulang
        per_ws.setdefault(str(r["window_start"]), r["prediction_score"])
    titik = []
    for ws, skor in per_ws.items():
        try:
            d = datetime.fromisoformat(ws.replace("Z", "+00:00"))
        except ValueError:
            continue
        titik.append((d if d.tzinfo else d.replace(tzinfo=timezone.utc), skor))
    titik = sorted(titik)[-mx:]
    if len(titik) < mn:
        return {**dasar, "tersedia": False, "alasan": f"Baru ada {len(titik)} jendela berbeda, minimal {mn} (pengaturan estimasi.min_titik)"}
    if titik[-1][1] >= ambang:
        return {**dasar, "tersedia": False, "alasan": "Skor terbaru sudah mencapai tingkat TINGGI", "ambang_tinggi": ambang}
    x = [(d - titik[0][0]).total_seconds() / 3600 for d, _ in titik]
    y = [s for _, s in titik]
    n = len(x)
    mx_, my_ = sum(x) / n, sum(y) / n
    sxx = sum((a - mx_) ** 2 for a in x)
    if sxx == 0:
        return {**dasar, "tersedia": False, "alasan": "Semua titik berada di waktu yang sama"}
    sxy = sum((a - mx_) * (b - my_) for a, b in zip(x, y))
    sl = sxy / sxx
    ic = my_ - sl * mx_
    syy = sum((b - my_) ** 2 for b in y)
    r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 0.0
    if sl <= 0:
        return {**dasar, "tersedia": False, "alasan": "Tren skor tidak naik (stabil atau turun)", "jumlah_titik": n, "kemiringan_per_jam": round(sl, 6)}
    if r2 < R2_MIN:
        return {**dasar, "tersedia": False, "alasan": f"Tren terlalu acak untuk diperkirakan (r2 {r2:.2f} < {R2_MIN})", "jumlah_titik": n, "r2": round(r2, 3)}
    jam = max(0.0, (ambang - (ic + sl * x[-1])) / sl)
    if jam > BATAS_ESTIMASI_JAM:
        return {**dasar, "tersedia": False, "alasan": "Perkiraan lebih dari 30 hari, terlalu jauh dari data untuk diandalkan", "jumlah_titik": n, "r2": round(r2, 3)}
    return {**dasar, "tersedia": True, "perkiraan_jam": round(jam, 1), "perkiraan_hari": round(jam / 24, 1), "ambang_tinggi": ambang, "skor_terbaru": y[-1], "jumlah_titik": n, "kemiringan_per_jam": round(sl, 6),
            "r2": round(r2, 3), "catatan": "Estimasi kasar dari tren skor data simulasi: waktu kalender (bukan jam operasi) sampai skor mencapai ambang TINGGI, bukan waktu sampai mesin rusak."}


MODEL_DIPAKAI = ("CMM1", "CONTOUR1")
LAPORAN_FINAL = os.path.join(ROOT, "laporan_validasi_final.md")


def _mesin(db, machine_id):
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    return m


# ---------------------------------------------------------------- tren risiko
@router.get("/api/machines/{machine_id}/risk-trend", tags=["Prediksi"])
def tren_risiko(machine_id: int, limit: int = Query(100, ge=2, le=1000), db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Perubahan skor dan kelas risiko dari waktu ke waktu (lama ke baru). Butuh minimal 2 prediksi; selain itu tersedia=false."""
    from .pengaturan import ambil
    amb = ambil(db, "tren.ambang_arah")
    m = _mesin(db, machine_id)
    rows = list(reversed(db.execute("SELECT prediction_id, predicted_at, window_start, prediction_score, risk_level, health_index, health_status, is_simulated FROM prediction_results "
                                    "WHERE machine_id=? ORDER BY prediction_id DESC LIMIT ?", (machine_id, limit)).fetchall()))
    dasar = {"machine_code": m["machine_code"], "label_simulasi": lp.LABEL_SIMULASI, "estimasi_menuju_risiko_tinggi": estimasi_menuju_risiko_tinggi(db, machine_id, m["machine_code"]),
             "rul_terakhir": (lambda r: lp.blok_rul(r) if r else {"tersedia": False, "alasan": "Belum ada prediksi"})(db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (machine_id,)).fetchone())}
    if len(rows) < 2:
        return {**dasar, "tersedia": False, "alasan": f"Baru ada {len(rows)} prediksi, minimal 2 untuk melihat perubahan.", "titik": [dict(r) for r in rows]}
    titik, prev = [], None
    for r in rows:
        d = dict(r)
        if prev is None:
            d.update(selisih_skor=None, arah=None, perubahan_kelas=None)
        else:
            sel = round(r["prediction_score"] - prev["prediction_score"], 4)
            d.update(selisih_skor=sel, arah="naik" if sel > amb else ("turun" if sel < -amb else "stabil"),
                     perubahan_kelas=f"{prev['risk_level']} -> {r['risk_level']}" if r["risk_level"] != prev["risk_level"] else None)
        titik.append(d); prev = r
    a, z = rows[-2], rows[-1]
    sel = round(z["prediction_score"] - a["prediction_score"], 4)
    naik_kelas = URUTAN_RISIKO[z["risk_level"]] > URUTAN_RISIKO[a["risk_level"]]
    return {**dasar, "tersedia": True, "jumlah_titik": len(titik), "kelas_sekarang": z["risk_level"], "skor_sekarang": z["prediction_score"], "selisih_dari_sebelumnya": sel,
            "kelas_risiko_naik": naik_kelas, "titik": titik, "keterangan_arah": f"naik/turun bila selisih skor lebih dari {amb} (pengaturan tren.ambang_arah), selain itu stabil"}


# ---------------------------------------------------------------- perbandingan mesin
@router.get("/api/comparison", tags=["Prediksi"])
def bandingkan_mesin(ids: str = Query(..., description="ID mesin dipisah koma, 2 sampai 6 mesin, mis. 1,2"), db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Membandingkan kondisi, prediksi, kualitas, ketersediaan, alert, dan pemeliharaan beberapa mesin berdampingan."""
    try:
        daftar = list(dict.fromkeys(int(x) for x in ids.split(",") if x.strip()))
    except ValueError:
        raise HTTPException(422, "ids harus berisi angka dipisah koma")
    if not 2 <= len(daftar) <= 6:
        raise HTTPException(422, "Pilih 2 sampai 6 mesin untuk dibandingkan")
    out = []
    for i in daftar:
        m = _mesin(db, i)
        p = db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (i,)).fetchone()
        q = pantau._deret_kualitas(db, i, 1)
        st = db.execute("SELECT SUM(CASE WHEN value_text='STOPPED' THEN 1 ELSE 0 END), COUNT(*) FROM machine_signals WHERE machine_id=? AND signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED')", (i,)).fetchone()
        out.append({"machine_id": i, "machine_code": m["machine_code"], "machine_name": m["machine_name"], "machine_type": m["machine_type"], "machine_status": m["machine_status"],
                    "prediksi": {"risk_level": p["risk_level"], "prediction_score": p["prediction_score"], "health_index": p["health_index"], "health_status": p["health_status"], "predicted_at": p["predicted_at"],
                                 "model": p["model_name"], "simulasi": bool(p["is_simulated"])} if p else None,
                    "kesegaran_data": pantau.kesegaran(db, i, pantau.konfigurasi_mesin(m))["status"],
                    "quality_rate": (q[0]["quality_rate"] if q and q[0]["quality_rate"] is not None else "N/A"),
                    "ketersediaan_persen": round((st[1] - st[0]) / st[1] * 100, 1) if st[1] else None,
                    "alert_terbuka": db.execute("SELECT COUNT(*) FROM alerts WHERE machine_id=? AND alert_status IN ('baru','diakui')", (i,)).fetchone()[0],
                    "pemeliharaan_berjalan": db.execute("SELECT COUNT(*) FROM maintenance_records WHERE machine_id=? AND maintenance_status IN ('diajukan','dijadwalkan','dikerjakan')", (i,)).fetchone()[0],
                    "pemeliharaan_selesai_terakhir": db.execute("SELECT MAX(completed_at) FROM maintenance_records WHERE machine_id=? AND maintenance_status='selesai'", (i,)).fetchone()[0]})
    peringatan = []
    if len({x["machine_type"] for x in out}) > 1:
        peringatan.append("Mesin berbeda jenis memakai model berbeda dengan ambang berbeda. Skor prediksi tidak bisa dibandingkan angka demi angka; bandingkan kelas risikonya.")
    return {"mesin": out, "peringatan": peringatan, "label_simulasi": lp.LABEL_SIMULASI, "catatan": "Nilai None atau N/A berarti datanya belum tersedia."}


# ---------------------------------------------------------------- informasi model
def _kriteria(kode):
    """Baris pemeriksaan kriteria K1 sampai K6 dari laporan_validasi_final.md (kriteria itu usulan)."""
    try:
        with open(LAPORAN_FINAL, encoding="utf-8") as f:
            for baris in f:
                sel = [x.strip() for x in baris.strip().strip("|").split("|")]
                if len(sel) == 8 and sel[0] == kode:
                    return dict(zip(["K1_pr_auc", "K2_lebih_baik_dari_hanya_waktu", "K3_episode_terdeteksi", "K4_lead_time_hari", "K5_precision_recall", "K6_pr_auc_terendah", "hasil"], sel[1:]))
    except OSError:
        pass
    return None


@router.get("/api/models", tags=["Prediksi"])
def info_model(db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Nama, versi, tanggal pelatihan, fitur, ambang, dan hasil pemeriksaan kriteria tiap model final. Kriteria keberhasilan adalah usulan."""
    meta = {}
    try:
        con = sqlite3.connect(DATASET_DB)
        try:
            for r in con.execute("SELECT machine_id, created_at, n_windows, n_positive, n_features, cara_ambang, presisi_tinggi, presisi_sedang FROM model_final"):
                meta[r[0]] = dict(zip(["dilatih_pada", "jumlah_jendela", "jumlah_jendela_menurun", "jumlah_fitur", "cara_ambang", "presisi_ambang_tinggi", "presisi_ambang_sedang"], r[1:]))
        finally:
            con.close()
    except sqlite3.Error:
        pass
    out = []
    for kode in MODEL_DIPAKAI:
        try:
            i = lp.model_mesin(kode)
        except FileNotFoundError:
            out.append({"machine_code": kode, "tersedia": False, "alasan": "Berkas model final tidak ditemukan"})
            continue
        out.append({"machine_code": kode, "tersedia": True, "model_name": i["model_name"], "model_version": i["version"], "tugas_model": i.get("task"),
                    "ambang_sedang": i["ambang_sedang"], "ambang_tinggi": i["ambang_tinggi"], "fitur": list(i["features"]), "jumlah_fitur": len(i["features"]),
                    "generator_version": i.get("generator_version"), "simulasi": bool(i.get("generator_version")), "status_model": "aktif (dilatih dengan data simulasi)",
                    **meta.get(kode, {}), "pemeriksaan_kriteria": _kriteria(kode)})
    return {"model": out, "label_simulasi": lp.LABEL_SIMULASI, "estimasi_menuju_risiko_tinggi": {"tersedia": True, "keterangan": "Dihitung per mesin lewat GET /api/machines/{id}/risk-trend (tren skor, bukan sisa umur mesin)"},
            "catatan": "Kriteria K1 sampai K6 dan target precision 80% adalah usulan, belum disepakati dengan Pak Edwin."}