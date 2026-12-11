"""Layanan Machine Learning (jalur 3): memuat model final, menghitung prediksi, menyimpan hasil dan membuat peringatan."""
import os
import sys
from datetime import datetime, timezone
from functools import lru_cache

from .db import DATASET_DB, MODEL_DIR, ROOT

sys.path.insert(0, ROOT)
import prediksi_model as pm  # noqa: E402


LABEL_SIMULASI = "SIMULASI: skor berasal dari model yang dilatih dan diuji dengan data sintetis, bukan probabilitas kerusakan aktual yang sudah tervalidasi pada mesin produksi."


def beri_label(d):
    """Menambahkan penanda simulasi ke satu baris prediksi (dict)."""
    d["simulasi"] = bool(d.get("is_simulated", 1))
    d["label_simulasi"] = LABEL_SIMULASI if d["simulasi"] else None
    return d


@lru_cache(maxsize=8)
def model_mesin(kode):
    return pm.muat_model(kode, MODEL_DIR)


@lru_cache(maxsize=8)
def model_rul(kode):
    """Model sisa waktu (RUL) aktif untuk satu mesin, atau None bila belum ada."""
    import joblib
    path = os.path.join(MODEL_DIR, f"rul_{kode}.joblib")
    return joblib.load(path) if os.path.exists(path) else None


def hapus_cache_model():
    model_mesin.cache_clear()
    model_rul.cache_clear()


def hitung_rul(kode, df, tingkat):
    """Perkiraan sisa waktu sampai berhenti (hari). Hanya dihitung saat risiko SEDANG atau TINGGI; rentang = persentil 10 dan 90 dari prediksi tiap pohon."""
    if tingkat == "RENDAH":
        return dict(status="tidak_berlaku", days=None, low=None, high=None, version=None)
    info = model_rul(kode)
    if info is None:
        return dict(status="tidak_tersedia", days=None, low=None, high=None, version=None)
    import numpy as np
    pipe = info["model"]
    X = pipe[:-1].transform(df.reindex(columns=info["features"]).values.astype(float))
    pr = np.array([t.predict(X)[0] for t in pipe[-1].estimators_])
    mx = float(info["maks_hari"])
    return dict(status="ok", days=float(min(max(pr.mean(), 0.0), mx)), low=float(min(max(np.percentile(pr, 10), 0.0), mx)), high=float(min(max(np.percentile(pr, 90), 0.0), mx)), version=info["version"])


def blok_rul(p):
    st = p["rul_status"]
    if st == "ok":
        return {"tersedia": True, "perkiraan_hari": round(p["rul_days"], 1), "rentang_hari": [round(p["rul_low"], 1), round(p["rul_high"], 1)], "versi_model": p["rul_version"],
                "catatan": "Perkiraan kasar sisa waktu sampai mesin berhenti, dari data simulasi. Rentang = sebaran 10% sampai 90% prediksi tiap pohon, bukan jaminan."}
    if st == "tidak_berlaku":
        return {"tersedia": False, "alasan": "Risiko RENDAH: tidak ada tanda penurunan kondisi, sisa waktu tidak dihitung"}
    if st == "tidak_tersedia":
        return {"tersedia": False, "alasan": "Model RUL belum tersedia untuk mesin ini (dilatih otomatis oleh pemantau model, atau lewat POST /api/models/{kode}/retrain)"}
    return {"tersedia": False, "alasan": "Prediksi ini dibuat sebelum fitur RUL ada"}


def ambil_fitur(kode, ws=None):
    """Sumber fitur sementara: dataset.db (hasil pipeline fitur). Nanti diganti pipeline fitur dari live_stream.db."""
    d = pm.muat_fitur(DATASET_DB, kode)
    info = model_mesin(kode)
    d = d.dropna(subset=info["features"][:3], how="all")
    if ws:
        d = d[d.ws == ws]
        if d.empty:
            return None
    return d.iloc[[-1]].reset_index(drop=True)


def rekomendasi(tingkat, fitur):
    """fitur: list (nama, kontribusi). Dikelompokkan per sinyal; hanya pendorong positif >= 0.02."""
    if tingkat == "RENDAH":
        return ["Tidak ada tindakan khusus; lanjutkan pemantauan rutin."]
    g = {}
    for n, c in fitur:
        k = pm.kelompok(n); g[k] = g.get(k, 0) + c
    top = sorted([(k, c) for k, c in g.items() if c >= 0.02], key=lambda x: -x[1])[:3]
    out = [f"{pm.KELOMPOK.get(k, (k, pm.UMUM))[0]}: {pm.KELOMPOK.get(k, (k, pm.UMUM))[1]}" for k, _ in top] or [pm.UMUM]
    if tingkat == "TINGGI":
        out.insert(0, "Jadwalkan pemeriksaan teknisi lebih awal; jangan menunggu mesin berhenti.")
    return out


def jalankan(db, mesin_row, ws=None, top=10, sumber="dataset"):
    kode = mesin_row["machine_code"]
    try:
        info = model_mesin(kode)
    except FileNotFoundError:
        raise LookupError(f"Model final untuk {kode} tidak ditemukan di {MODEL_DIR}")
    if sumber == "live":
        from . import layanan_integrasi as li
        X = li.fitur_live(db, mesin_row)
        if ws:
            X = X[X.ws == ws]
        df = X.iloc[[-1]].reset_index(drop=True) if len(X) else None
    else:
        df = ambil_fitur(kode, ws)
    if df is None:
        raise LookupError("Jendela waktu tidak ditemukan")
    h = pm.prediksi(info, df, top=top)[0]
    now = datetime.now(timezone.utc).isoformat()
    simulasi = 1 if info.get("generator_version") else 0   # model dilatih dari data buatan generator = simulasi
    r = hitung_rul(kode, df, h["tingkat"])
    cur = db.execute("INSERT INTO prediction_results(machine_id, window_start, predicted_at, prediction_score, risk_level, health_index, health_status, model_name, model_version, is_simulated, input_source, "
                     "rul_days, rul_low, rul_high, rul_status, rul_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (mesin_row["machine_id"], h["ws"], now, h["skor"], h["tingkat"], h["indeks"], h["status"], info["model_name"], info["version"], simulasi, sumber,
                      r["days"], r["low"], r["high"], r["status"], r["version"]))
    pid = cur.lastrowid
    import json as _json
    db.execute("INSERT INTO prediction_inputs(prediction_id, features) VALUES (?,?)",
               (pid, _json.dumps({f: (None if v != v else float(v)) for f, v in zip(info["features"], df.reindex(columns=info["features"]).iloc[0].values.astype(float))})))
    for f, c, v in h["fitur_teratas"]:
        db.execute("INSERT INTO prediction_features(prediction_id, feature_name, feature_value, contribution_value) VALUES (?,?,?,?)", (pid, f, None if v != v else float(v), float(c)))
    alert_id = buat_peringatan(db, mesin_row["machine_id"], pid, h["tingkat"], now)
    db.commit()
    return pid, alert_id


def buat_peringatan(db, machine_id, pid, tingkat, now):
    """RENDAH: tidak ada peringatan (SEDANG juga tidak bila pengaturan alert.prediktif_min_tingkat = TINGGI). SEDANG/TINGGI: buat peringatan prediktif baru (dengan riwayat dan notifikasi); bila sudah ada yang belum selesai dengan tingkat sama, cukup diperbarui."""
    from .pengaturan import ambil
    if tingkat == "RENDAH" or (tingkat == "SEDANG" and ambil(db, "alert.prediktif_min_tingkat") == "TINGGI"):
        return None
    from .layanan_alert import buat_alert
    p = db.execute("SELECT prediction_score, health_index FROM prediction_results WHERE prediction_id=?", (pid,)).fetchone()
    aid, _ = buat_alert(db, machine_id, "prediktif", tingkat.lower(), f"Risiko penurunan kondisi {tingkat.lower()}",
                        {"prediction_id": pid, "prediction_score": p["prediction_score"], "health_index": p["health_index"], "simulasi": True},
                        prediction_id=pid, alert_type="risiko_menurun")
    return aid


def detail(db, pid):
    p = db.execute("SELECT p.*, m.machine_code FROM prediction_results p JOIN machines m USING(machine_id) WHERE prediction_id=?", (pid,)).fetchone()
    if not p:
        return None
    fit = [dict(r) for r in db.execute("SELECT feature_name, feature_value, contribution_value FROM prediction_features WHERE prediction_id=? ORDER BY ABS(contribution_value) DESC", (pid,))]
    out = beri_label(dict(p))
    out["rul"] = blok_rul(p)
    out["fitur_teratas"] = fit
    out["rekomendasi"] = rekomendasi(p["risk_level"], [(f["feature_name"], f["contribution_value"]) for f in fit])
    return out
