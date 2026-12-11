"""Pemantau model: memeriksa secara berkala apakah model perlu dilatih ulang, melatih ulang bila perlu, menguji kandidat, dan mengganti model aktif.
Alur singkat:
  1. Pemantau (utas di belakang layar, atau tombol POST /api/models/monitoring/check) memeriksa tiap mesin dengan lima pemicu: umur model, model RUL belum ada,
     kejadian kerusakan baru, kejadian baru yang tidak didahului peringatan (recall), dan pergeseran data masukan (PSI).
  2. Bila ada pemicu dan pelatihan ulang otomatis menyala, pekerjaan latih ulang dimulai (siklus_model.py dijalankan sebagai proses terpisah).
  3. Hasilnya menjadi KANDIDAT. Kandidat diuji kelayakannya; yang lolos menggantikan model aktif (bila aktivasi otomatis menyala), model lama diarsipkan dan bisa dikembalikan.
Semua ambang dan jadwal ada di pengaturan (model.*) dan merupakan USULAN yang perlu disepakati dengan Pak Edwin. Data adalah SIMULASI."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from . import layanan_prediksi as lp
from .audit import catat
from .db import DATASET_DB, MODEL_DIR, ROOT, connect, get_db
from .pengaturan import ambil
from .security import butuh_izin

router = APIRouter(prefix="/api/models", tags=["Model"])
MIN_KEJADIAN_RECALL = 3
MIN_INPUT_DRIFT = 30
JENDELA_RECALL = timedelta(days=7)
THREAD_JOB = {}   # job_id -> Thread (dipakai pengujian untuk menunggu pekerjaan selesai)


def now():
    return datetime.now(timezone.utc)


def _iso(d=None):
    return (d or now()).isoformat()


def _dt(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _sm():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import siklus_model
    return siklus_model


# ------------------------------------------------------------------ pelatih (bisa diganti pengujian)
def _pelatih_proses(kode):
    """Menjalankan siklus_model.py sebagai proses terpisah supaya server API tidak tertahan, lalu membaca hasilnya."""
    with tempfile.TemporaryDirectory() as d:
        keluar = os.path.join(d, "hasil.json")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "siklus_model.py"), "--retrain", kode, "--db", DATASET_DB, "--keluar", keluar, "--folder-model", MODEL_DIR],
                           capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            raise RuntimeError("Pelatihan gagal: " + (r.stdout + r.stderr)[-600:])
        with open(keluar) as f:
            return json.load(f)


def _ukur_aktif(kode):
    return _sm().metrik_model_aktif(kode, DATASET_DB)


PELATIH = _pelatih_proses
UKUR_AKTIF = _ukur_aktif


# ------------------------------------------------------------------ registry
def _path_aktif(kode, jenis):
    return os.path.join(MODEL_DIR, f"final_{kode}.joblib" if jenis == "risiko" else f"rul_{kode}.joblib")


def _aktif(db, kode, jenis):
    return db.execute("SELECT * FROM model_registry WHERE machine_code=? AND jenis=? AND status='aktif'", (kode, jenis)).fetchone()


def _waktu_latih_awal(kode, path):
    import sqlite3
    try:
        con = sqlite3.connect(DATASET_DB)
        r = con.execute("SELECT created_at FROM model_final WHERE machine_id=?", (kode,)).fetchone()
        con.close()
        if r and r[0]:
            return r[0]
    except sqlite3.Error:
        pass
    return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).isoformat()


def pastikan_registry(db):
    """Mendaftarkan model aktif yang sudah ada di folder models (sekali saja per mesin dan jenis)."""
    import joblib
    for m in db.execute("SELECT machine_code FROM machines").fetchall():
        kode = m["machine_code"]
        for jenis in ("risiko", "rul"):
            path = _path_aktif(kode, jenis)
            if _aktif(db, kode, jenis) or not os.path.exists(path):
                continue
            info = joblib.load(path)
            ver = str(info.get("version", "tidak-diketahui"))
            dilatih = _waktu_latih_awal(kode, path) if jenis == "risiko" else datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).isoformat()
            metrik = info.get("metrik") if jenis == "rul" else None
            db.execute("INSERT OR IGNORE INTO model_registry(machine_code, jenis, version, file, status, trained_at, metrics, note, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (kode, jenis, ver, os.path.basename(path), "aktif", dilatih, json.dumps(metrik) if metrik else None, "Terdaftar otomatis dari model yang sudah ada", _iso()))
    db.commit()


def _baris(r):
    d = dict(r)
    d["metrics"] = json.loads(d["metrics"]) if d.get("metrics") else None
    d.pop("reference", None)
    return _tanpa_nan(d)


def aktifkan(db, registry_id, oleh):
    r = db.execute("SELECT * FROM model_registry WHERE registry_id=?", (registry_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Versi model tidak ditemukan")
    if r["status"] not in ("kandidat", "arsip"):
        raise HTTPException(409, f"Hanya versi berstatus kandidat atau arsip yang bisa diaktifkan (status sekarang: {r['status']})")
    sumber = os.path.join(MODEL_DIR, r["file"])
    if not os.path.exists(sumber):
        raise HTTPException(409, "Berkas model untuk versi ini sudah tidak ada")
    kode, jenis = r["machine_code"], r["jenis"]
    tujuan = _path_aktif(kode, jenis)
    lama = _aktif(db, kode, jenis)
    if lama:
        os.makedirs(os.path.join(MODEL_DIR, "arsip"), exist_ok=True)
        arsip = os.path.join(MODEL_DIR, "arsip", f"{jenis}_{kode}_{lama['version']}.joblib")
        if os.path.exists(tujuan):
            shutil.copy2(tujuan, arsip)
        db.execute("UPDATE model_registry SET status='arsip', file=? WHERE registry_id=?", (os.path.relpath(arsip, MODEL_DIR), lama["registry_id"]))
    tmp = tujuan + ".tmp"
    shutil.copy2(sumber, tmp)
    os.replace(tmp, tujuan)
    db.execute("UPDATE model_registry SET status='aktif', file=? WHERE registry_id=?", (os.path.basename(tujuan), registry_id))
    db.commit()
    lp.hapus_cache_model()
    catat(db, None, "aktifkan_model", "prediction", "model", registry_id, {"mesin": kode, "jenis": jenis, "versi": r["version"], "menggantikan": lama["version"] if lama else None}, username=oleh)
    return {"registry_id": registry_id, "mesin": kode, "jenis": jenis, "versi": r["version"], "menggantikan": lama["version"] if lama else None}


# ------------------------------------------------------------------ pemeriksaan
def _pemicu(kode, nama, terpicu, nilai=None, batas=None, satuan=None, keterangan="", tersedia=True):
    return {"kode": kode, "nama": nama, "tersedia": tersedia, "terpicu": bool(terpicu) if tersedia else None, "nilai": nilai, "batas": batas, "satuan": satuan, "keterangan": keterangan}


def periksa_mesin(db, m):
    """Menghitung kelima pemicu untuk satu mesin. -> dict {status, pemicu, ...}. Hanya membaca data, kecuali mengisi referensi fitur model aktif bila belum ada."""
    kode, mid = m["machine_code"], m["machine_id"]
    akt = _aktif(db, kode, "risiko")
    if not akt:
        return {"status": "tanpa_model", "pemicu": [], "keterangan": "Mesin ini belum punya model risiko aktif"}
    dilatih = _dt(akt["trained_at"])
    umur = (now() - dilatih).days
    batas_umur = ambil(db, "model.maks_umur_hari")
    pem = [_pemicu("umur_model", "Umur model", umur >= batas_umur, umur, batas_umur, "hari", f"Model berumur {umur} hari (batas {batas_umur})")]
    rul = _aktif(db, kode, "rul")
    pem.append(_pemicu("model_rul", "Model sisa waktu (RUL)", rul is None, "ada" if rul else "belum ada", None, None,
                       "Model RUL aktif tersedia" if rul else "Belum ada model RUL, perlu dilatih agar perkiraan sisa waktu bisa ditampilkan"))
    kej = [r["started_at"] for r in db.execute("SELECT started_at FROM downtime_events WHERE machine_id=? AND category='kerusakan'", (mid,))]
    baru = [e for e in kej if _dt(e) > dilatih]
    batas_k = ambil(db, "model.min_kejadian_baru")
    pem.append(_pemicu("kejadian_baru", "Kejadian kerusakan baru sejak model dilatih", len(baru) >= batas_k, len(baru), batas_k, "kejadian", f"{len(baru)} kejadian baru (batas {batas_k})"))
    if len(baru) >= MIN_KEJADIAN_RECALL:
        tertangkap = 0
        for e in baru:
            t = _dt(e)
            ada = db.execute("SELECT 1 FROM prediction_results WHERE machine_id=? AND risk_level IN ('SEDANG','TINGGI') AND window_start>=? AND window_start<=? LIMIT 1",
                             (mid, (t - JENDELA_RECALL).strftime("%Y-%m-%dT%H:%M:%SZ"), t.strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchone()
            tertangkap += 1 if ada else 0
        rc = tertangkap / len(baru)
        bm = ambil(db, "model.min_recall_kejadian")
        pem.append(_pemicu("recall_kejadian", "Kejadian baru yang didahului peringatan", rc < bm, round(rc, 3), bm, "porsi", f"{tertangkap} dari {len(baru)} kejadian baru didahului peringatan sedang/tinggi dalam 7 hari sebelumnya"))
    else:
        pem.append(_pemicu("recall_kejadian", "Kejadian baru yang didahului peringatan", None, len(baru), MIN_KEJADIAN_RECALL, "kejadian",
                           f"Baru {len(baru)} kejadian kerusakan baru, butuh minimal {MIN_KEJADIAN_RECALL} untuk dinilai", tersedia=False))
    masuk = [json.loads(r["features"]) for r in db.execute("SELECT i.features FROM prediction_inputs i JOIN prediction_results p USING(prediction_id) WHERE p.machine_id=? ORDER BY i.prediction_id DESC LIMIT 100", (mid,))]
    if len(masuk) < MIN_INPUT_DRIFT:
        pem.append(_pemicu("pergeseran_data", "Pergeseran data masukan", None, len(masuk), MIN_INPUT_DRIFT, "prediksi", f"Baru {len(masuk)} prediksi tercatat, butuh minimal {MIN_INPUT_DRIFT} untuk membandingkan sebaran data", tersedia=False))
    else:
        ref = json.loads(akt["reference"]) if akt["reference"] else None
        if ref is None:
            met, ref = UKUR_AKTIF(kode)
            db.execute("UPDATE model_registry SET reference=?, metrics=COALESCE(metrics, ?) WHERE registry_id=?", (json.dumps(ref), json.dumps(met), akt["registry_id"]))
            db.commit()
        g = _sm().hitung_pergeseran(ref, masuk, ambil(db, "model.ambang_drift_psi"))
        if not g["tersedia"]:
            pem.append(_pemicu("pergeseran_data", "Pergeseran data masukan", None, 0, None, None, "Tidak ada fitur yang bisa dibandingkan", tersedia=False))
        else:
            bs = ambil(db, "model.maks_fitur_bergeser")
            p = _pemicu("pergeseran_data", "Pergeseran data masukan", g["persen_bergeser"] >= bs, round(g["persen_bergeser"], 3), bs, "porsi fitur",
                        f"{g['n_bergeser']} dari {g['n_fitur']} fitur bergeser jelas (PSI rata-rata {g['psi_rata_rata']:.3f})")
            p["fitur_terbesar"] = [{"fitur": f, "psi": round(v, 3)} for f, v in g["fitur_terbesar"]]
            pem.append(p)
    terpicu = [x["nama"] for x in pem if x["terpicu"]]
    return {"status": "perlu_retrain" if terpicu else "sehat", "pemicu": pem, "pemicu_terpicu": terpicu}


def _boleh_otomatis(db, kode):
    if db.execute("SELECT 1 FROM model_retrain_jobs WHERE machine_code=? AND status='berjalan'", (kode,)).fetchone():
        return False
    j = db.execute("SELECT started_at FROM model_retrain_jobs WHERE machine_code=? ORDER BY job_id DESC LIMIT 1", (kode,)).fetchone()
    return j is None or now() - _dt(j["started_at"]) >= timedelta(days=ambil(db, "model.jeda_retrain_hari"))


def jalankan_pemeriksaan(db, mulai_otomatis=True, oleh="pemantau"):
    """Memeriksa semua mesin, menyimpan hasilnya, dan (bila diizinkan pengaturan) memulai pelatihan ulang untuk yang perlu."""
    pastikan_registry(db)
    hasil = []
    for m in db.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code").fetchall():
        h = periksa_mesin(db, m)
        mulai = None
        if h["status"] == "perlu_retrain" and mulai_otomatis and ambil(db, "model.retrain_otomatis") and _boleh_otomatis(db, m["machine_code"]):
            mulai = mulai_retrain(db, m["machine_code"], "otomatis: " + "; ".join(h["pemicu_terpicu"]), oleh)
        h["pelatihan_dimulai"] = mulai
        db.execute("INSERT INTO model_checks(machine_code, checked_at, status, detail) VALUES (?,?,?,?)", (m["machine_code"], _iso(), h["status"], json.dumps(h)))
        db.execute("DELETE FROM model_checks WHERE machine_code=? AND check_id NOT IN (SELECT check_id FROM model_checks WHERE machine_code=? ORDER BY check_id DESC LIMIT 100)", (m["machine_code"], m["machine_code"]))
        db.commit()
        hasil.append({"machine_code": m["machine_code"], **h})
    catat(db, None, "periksa_model", "prediction", "model", None, {"status": {x["machine_code"]: x["status"] for x in hasil}}, username=oleh)
    return hasil


# ------------------------------------------------------------------ pelatihan ulang
def mulai_retrain(db, kode, pemicu, oleh):
    if db.execute("SELECT 1 FROM model_retrain_jobs WHERE machine_code=? AND status='berjalan'", (kode,)).fetchone():
        raise HTTPException(409, "Pelatihan ulang untuk mesin ini sedang berjalan")
    jid = db.execute("INSERT INTO model_retrain_jobs(machine_code, status, trigger, requested_by, started_at) VALUES (?,?,?,?,?)", (kode, "berjalan", pemicu, oleh, _iso())).lastrowid
    db.commit()
    t = threading.Thread(target=_kerjakan, args=(jid, kode), daemon=True)
    THREAD_JOB[jid] = t
    t.start()
    catat(db, None, "mulai_retrain", "prediction", "model", jid, {"mesin": kode, "pemicu": pemicu}, username=oleh)
    return jid


def _kerjakan(jid, kode):
    db = connect()
    try:
        hasil = PELATIH(kode)
        out = _proses_hasil(db, jid, kode, hasil)
        db.execute("UPDATE model_retrain_jobs SET status='selesai', finished_at=?, result=? WHERE job_id=?", (_iso(), json.dumps(out), jid))
    except Exception as e:  # apa pun yang salah dicatat pada pekerjaan, bukan menjatuhkan server
        db.execute("UPDATE model_retrain_jobs SET status='gagal', finished_at=?, error=? WHERE job_id=?", (_iso(), str(e)[:600], jid))
    finally:
        db.commit()
        db.close()


def _proses_hasil(db, jid, kode, hasil):
    sm = _sm()
    out = {}
    oto = ambil(db, "model.aktifkan_otomatis")
    # --- model risiko
    k = hasil["klasifikasi"]
    akt = _aktif(db, kode, "risiko")
    pr_aktif = None
    if akt:
        met = json.loads(akt["metrics"]) if akt["metrics"] else None
        if not met or "pr_auc_cv" not in met:
            met, ref = UKUR_AKTIF(kode)
            db.execute("UPDATE model_registry SET metrics=?, reference=COALESCE(reference, ?) WHERE registry_id=?", (json.dumps(met), json.dumps(ref), akt["registry_id"]))
            db.commit()
        pr_aktif = met["pr_auc_cv"]
    lulus, alasan = sm.lulus_klasifikasi(k["metrik"], pr_aktif)
    rid = db.execute("INSERT INTO model_registry(machine_code, jenis, version, file, status, trained_at, metrics, reference, note, job_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (kode, "risiko", k["versi"], k["file"], "kandidat" if lulus else "ditolak", _iso(), json.dumps({**k["metrik"], "ambang_tinggi": k["ambang_tinggi"], "ambang_sedang": k["ambang_sedang"]}),
                      json.dumps(k.get("referensi")), alasan, jid, _iso())).lastrowid
    db.commit()
    status = "ditolak" if not lulus else "kandidat"
    if lulus and oto:
        aktifkan(db, rid, "pemantau")
        status = "aktif"
    out["risiko"] = {"registry_id": rid, "status": status, "alasan": alasan, "metrik": k["metrik"], "pr_auc_model_aktif_sebelumnya": pr_aktif}
    # --- model RUL
    r = hasil.get("rul") or {}
    if not r.get("file"):
        out["rul"] = {"status": "dilewati", "alasan": r.get("alasan", "Tidak ada model RUL yang dihasilkan")}
    else:
        lulus_r = sm.lulus_rul(r["metrik"])
        m = r["metrik"]
        alasan_r = (f"Rata-rata meleset {m['mae_hari']:.2f} hari (menebak rata-rata: {m['mae_tebak_rata_rata']:.2f} hari); {m['dalam_5_hari']:.0%} prediksi meleset paling banyak 5 hari "
                    f"({'memenuhi' if lulus_r else 'tidak memenuhi'}: harus lebih baik dari menebak rata-rata dan minimal {sm.RUL_MIN_DALAM_5_HARI:.0%} dalam 5 hari)")
        rid2 = db.execute("INSERT INTO model_registry(machine_code, jenis, version, file, status, trained_at, metrics, note, job_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (kode, "rul", r["versi"], r["file"], "kandidat" if lulus_r else "ditolak", _iso(), json.dumps(m), alasan_r, jid, _iso())).lastrowid
        db.commit()
        status2 = "ditolak" if not lulus_r else "kandidat"
        if lulus_r and oto:
            aktifkan(db, rid2, "pemantau")
            status2 = "aktif"
        out["rul"] = {"registry_id": rid2, "status": status2, "alasan": alasan_r, "metrik": m}
    return out


def bersihkan_job_macet(db):
    """Pekerjaan yang masih 'berjalan' saat server baru menyala pasti terhenti (prosesnya ikut mati)."""
    db.execute("UPDATE model_retrain_jobs SET status='gagal', finished_at=?, error='Terhenti karena server dimulai ulang' WHERE status='berjalan'", (_iso(),))
    db.commit()


# ------------------------------------------------------------------ pemantau di belakang layar
def _giliran(db):
    if not ambil(db, "model.cek_otomatis"):
        return False
    r = db.execute("SELECT MAX(checked_at) FROM model_checks").fetchone()[0]
    return r is None or now() - _dt(r) >= timedelta(hours=ambil(db, "model.interval_cek_jam"))


def _loop():
    time.sleep(15)
    while True:
        db = None
        try:
            db = connect()
            if _giliran(db):
                jalankan_pemeriksaan(db)
        except Exception as e:  # pemantau tidak boleh mati karena satu kegagalan
            print("[pemantau model] kesalahan:", e)
        finally:
            if db is not None:
                db.close()
        time.sleep(60)


def mulai_pemantau():
    """Dipanggil sekali saat server menyala. Gunakan satu proses server saja (tanpa banyak worker) supaya pemeriksaan tidak ganda."""
    db = connect()
    try:
        bersihkan_job_macet(db)
    finally:
        db.close()
    threading.Thread(target=_loop, daemon=True, name="pemantau-model").start()


# ------------------------------------------------------------------ endpoint
def _pekerjaan(r):
    d = dict(r)
    d["result"] = json.loads(d["result"]) if d.get("result") else None
    return _tanpa_nan(d)


def _tanpa_nan(o):
    """JSON tidak boleh memuat NaN atau tak hingga (membuat respons error). Nilai seperti itu diganti null."""
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    if isinstance(o, dict):
        return {k: _tanpa_nan(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_tanpa_nan(v) for v in o]
    return o


def ringkasan(db):
    pastikan_registry(db)
    mesin = []
    for m in db.execute("SELECT machine_id, machine_code, machine_name FROM machines ORDER BY machine_code").fetchall():
        kode = m["machine_code"]
        cek = db.execute("SELECT checked_at, status, detail FROM model_checks WHERE machine_code=? ORDER BY check_id DESC LIMIT 1", (kode,)).fetchone()
        jalan = db.execute("SELECT * FROM model_retrain_jobs WHERE machine_code=? AND status='berjalan'", (kode,)).fetchone()
        akhir = db.execute("SELECT * FROM model_retrain_jobs WHERE machine_code=? ORDER BY job_id DESC LIMIT 1", (kode,)).fetchone()
        aktif = {}
        for jenis in ("risiko", "rul"):
            a = _aktif(db, kode, jenis)
            if a:
                met = json.loads(a["metrics"]) if a["metrics"] else None
                aktif[jenis] = {"versi": a["version"], "dilatih_pada": a["trained_at"], "umur_hari": (now() - _dt(a["trained_at"])).days, "metrik": met}
        det = json.loads(cek["detail"]) if cek else None
        status = "sedang_dilatih" if jalan else (cek["status"] if cek else "belum_diperiksa")
        if not aktif.get("risiko"):
            status = "tanpa_model"
        mesin.append({"machine_code": kode, "machine_name": m["machine_name"], "status": status, "diperiksa_pada": cek["checked_at"] if cek else None,
                      "pemicu": det["pemicu"] if det else [], "model_aktif": aktif, "pelatihan_berjalan": _pekerjaan(jalan) if jalan else None, "pelatihan_terakhir": _pekerjaan(akhir) if akhir else None})
    terakhir = db.execute("SELECT MAX(checked_at) FROM model_checks").fetchone()[0]
    oto = ambil(db, "model.cek_otomatis")
    return _tanpa_nan({"label_simulasi": lp.LABEL_SIMULASI,
            "pengaturan": {k: ambil(db, k) for k in ("model.cek_otomatis", "model.interval_cek_jam", "model.retrain_otomatis", "model.aktifkan_otomatis", "model.maks_umur_hari", "model.min_kejadian_baru",
                                                      "model.ambang_drift_psi", "model.maks_fitur_bergeser", "model.min_recall_kejadian", "model.jeda_retrain_hari")},
            "pemeriksaan_terakhir": terakhir,
            "pemeriksaan_berikutnya": (_iso(_dt(terakhir) + timedelta(hours=ambil(db, "model.interval_cek_jam"))) if terakhir else "segera setelah server menyala") if oto else None,
            "mesin": mesin})


@router.get("/monitoring", summary="Pantauan model dan status pelatihan ulang")
def pantauan(db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Untuk dashboard: per mesin, apakah model perlu dilatih ulang (lima pemicu), model aktif (versi, umur, metrik), dan pelatihan ulang terakhir atau yang sedang berjalan."""
    return ringkasan(db)


@router.post("/monitoring/check", summary="Periksa model sekarang")
def periksa_sekarang(db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Menjalankan pemeriksaan saat ini juga (tanpa menunggu jadwal). Pelatihan ulang dimulai bila diizinkan pengaturan model.retrain_otomatis."""
    jalankan_pemeriksaan(db, oleh=u["username"])
    return ringkasan(db)


@router.post("/{kode}/retrain", status_code=202, summary="Latih ulang model satu mesin")
def latih_manual(kode: str, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Memulai pelatihan ulang sekarang (berjalan di belakang layar). Hasilnya kandidat yang diuji dulu; lihat GET /api/models/retrain-jobs."""
    if not db.execute("SELECT 1 FROM machines WHERE machine_code=?", (kode,)).fetchone():
        raise HTTPException(404, "Mesin tidak ditemukan")
    pastikan_registry(db)
    if not _aktif(db, kode, "risiko"):
        raise HTTPException(409, "Mesin ini belum punya model risiko aktif")
    return {"job_id": mulai_retrain(db, kode, "manual", u["username"]), "status": "berjalan"}


@router.get("/retrain-jobs", summary="Riwayat pelatihan ulang")
def daftar_pekerjaan(machine: str = Query(None), limit: int = Query(20, ge=1, le=100), db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    q, a = "SELECT * FROM model_retrain_jobs", []
    if machine:
        q += " WHERE machine_code=?"; a.append(machine)
    return [_pekerjaan(r) for r in db.execute(q + " ORDER BY job_id DESC LIMIT ?", (*a, limit))]


@router.get("/registry", summary="Daftar versi model")
def daftar_versi(machine: str = Query(None), jenis: str = Query(None, pattern="^(risiko|rul)$"), db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    """Semua versi model (aktif, kandidat, arsip, ditolak) beserta metrik dan alasan keputusan."""
    pastikan_registry(db)
    w, a = ["1=1"], []
    if machine:
        w.append("machine_code=?"); a.append(machine)
    if jenis:
        w.append("jenis=?"); a.append(jenis)
    return [_baris(r) for r in db.execute("SELECT * FROM model_registry WHERE " + " AND ".join(w) + " ORDER BY registry_id DESC", a)]


@router.post("/registry/{registry_id}/activate", summary="Aktifkan versi model")
def aktifkan_versi(registry_id: int, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Menjadikan versi kandidat atau arsip sebagai model aktif. Versi yang sedang aktif diarsipkan, jadi pengembalian ke versi lama bisa dilakukan dengan cara yang sama."""
    return aktifkan(db, registry_id, u["username"])
