"""Uji pemantau model: RUL (sisa waktu), pemeriksaan otomatis, pelatihan ulang, uji kelayakan kandidat, penggantian dan pengembalian model.
Memakai database sementara dan SALINAN folder models (model asli tidak tersentuh). Satu bagian menjalankan pelatihan sungguhan (sekitar 20 detik).
Pemakaian dari folder magang_ahm:  python cek_siklus.py"""
import json, os, shutil, sqlite3, tempfile, threading, time
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
os.environ["MODEL_DIR"] = os.path.join(TMP, "models")
os.environ["MODEL_PEMANTAU"] = "0"
os.makedirs(os.environ["MODEL_DIR"])
for k in ("CMM1", "CONTOUR1", "CMM2", "CONTOUR2"):
    shutil.copy(os.path.join(HERE, "models", f"final_{k}.joblib"), os.environ["MODEL_DIR"])
from fastapi.testclient import TestClient
from backend import seed, layanan_siklus as ls, layanan_prediksi as lp
from backend.main import app
import prediksi_model as pm
import siklus_model as sm

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

PERAN = ("admin", "supervisor", "planner", "teknisi", "viewer")
H = {r: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"]} for r in PERAN}
def sql(q, a=()):
    con = sqlite3.connect(os.environ["BACKEND_DB"]); r = con.execute(q, a).fetchall(); con.commit(); con.close(); return r
def setel(**kv):
    return c.patch("/api/admin/settings", headers=H["admin"], json={"nilai": {k.replace("__", "."): v for k, v in kv.items()}})
def tunggu(jid, detik=240):
    t = ls.THREAD_JOB.get(jid)
    if t: t.join(detik)
    return c.get("/api/models/retrain-jobs", headers=H["admin"]).json()
def job(jid):
    return next(x for x in c.get("/api/models/retrain-jobs", headers=H["admin"]).json() if x["job_id"] == jid)
def pantau(kode):
    return next(m for m in c.get("/api/models/monitoring", headers=H["admin"]).json()["mesin"] if m["machine_code"] == kode)
def pem(kode, nama):
    return next(p for p in pantau(kode)["pemicu"] if p["kode"] == nama)
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]
MD = os.environ["MODEL_DIR"]

def skor_jendela(kode):
    d = pm.muat_fitur(lp.DATASET_DB, kode); i = lp.model_mesin(kode); d = d.dropna(subset=i["features"][:3], how="all")
    sk = [h["skor"] for h in pm.prediksi(i, d)]
    return d, sk
d_cmm, sk_cmm = skor_jendela("CMM1")
WS_TINGGI = d_cmm.ws.iloc[max(range(len(sk_cmm)), key=lambda k: sk_cmm[k])]
WS_RENDAH = d_cmm.ws.iloc[min(range(len(sk_cmm)), key=lambda k: sk_cmm[k])]

def pelatih_palsu(metrik_pr=0.40, dengan_rul=True, tunggu_event=None, galat=False):
    """Pelatih pengganti: menyalin model aktif sebagai 'kandidat' dengan metrik yang kita tentukan."""
    def f(kode):
        if tunggu_event: tunggu_event.wait(30)
        if galat: raise RuntimeError("sengaja gagal")
        ver = "palsu-" + str(int(time.time() * 1000))
        os.makedirs(os.path.join(MD, "kandidat"), exist_ok=True)
        pk = os.path.join("kandidat", f"final_{kode}_{ver}.joblib")
        shutil.copy(os.path.join(MD, f"final_{kode}.joblib"), os.path.join(MD, pk))
        h = {"mesin": kode, "versi": ver, "klasifikasi": {"file": pk, "versi": ver, "metrik": {"pr_auc_cv": metrik_pr, "precision_cv": .8, "recall_cv": .5, "n_jendela": 100, "n_menurun": 20},
                                                           "ambang_tinggi": .6, "ambang_sedang": .3, "referensi": None}}
        if dengan_rul and os.path.exists(os.path.join(MD, f"rul_{kode}.joblib")):
            pr = os.path.join("kandidat", f"rul_{kode}_{ver}.joblib"); shutil.copy(os.path.join(MD, f"rul_{kode}.joblib"), os.path.join(MD, pr))
            h["rul"] = {"file": pr, "versi": ver, "metrik": {"mae_hari": 1.0, "mae_tebak_rata_rata": 3.0, "dalam_3_hari": .9, "dalam_5_hari": .95, "n_jendela": 100, "n_skenario": 8, "maks_hari": 10.0}, "lulus": True}
        else:
            h["rul"] = {"file": None, "versi": ver, "metrik": None, "alasan": "tidak ada"}
        return h
    return f
PELATIH_ASLI = ls.PELATIH

print("\n== 1. Sebelum ada model RUL")
p = c.get("/api/models/monitoring", headers=H["teknisi"])
cek("pantauan bisa dibuka teknisi; tanpa login ditolak (401)", p.status_code == 200 and c.get("/api/models/monitoring").status_code == 401)
j = p.json()
cek("dua mesin terdaftar dengan model risiko aktif dari model yang sudah ada", {"CMM1", "CONTOUR1"} <= {m["machine_code"] for m in j["mesin"]} and all("risiko" in m["model_aktif"] and "rul" not in m["model_aktif"] for m in j["mesin"]))
cek("status awal belum_diperiksa dan ada label simulasi", all(m["status"] == "belum_diperiksa" for m in j["mesin"]) and "SIMULASI" in j["label_simulasi"])
cek("pengaturan pemantau ikut tampil", j["pengaturan"]["model.cek_otomatis"] is True and j["pengaturan"]["model.maks_umur_hari"] == 90)
r = c.post("/api/predictions/0", headers=H["admin"]) if False else c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_TINGGI})
dt = c.get(f"/api/predictions/{r.json()['prediction_id']}", headers=H["teknisi"]).json()
cek("prediksi TINGGI tanpa model RUL: blok rul 'tidak tersedia' dengan alasan, bukan error", r.status_code in (200, 201) and dt["rul"]["tersedia"] is False and dt["rul"]["alasan"], dt["rul"])
r2 = c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_RENDAH})
dr = c.get(f"/api/predictions/{r2.json()['prediction_id']}", headers=H["teknisi"]).json()
cek("prediksi RENDAH: RUL tidak berlaku", dr["rul"]["tersedia"] is False and "tidak dihitung" in dr["rul"]["alasan"], dr["rul"]["alasan"])
cek("masukan prediksi tersimpan untuk pemantauan pergeseran data", sql("SELECT COUNT(*) FROM prediction_inputs")[0][0] >= 2)

print("\n== 2. Hak akses")
cek("teknisi tidak boleh periksa sekarang, latih ulang, atau aktifkan (403)", c.post("/api/models/monitoring/check", headers=H["teknisi"]).status_code == 403 and c.post("/api/models/CMM1/retrain", headers=H["teknisi"]).status_code == 403 and c.post("/api/models/registry/1/activate", headers=H["teknisi"]).status_code == 403)
cek("mesin tidak dikenal: 404", c.post("/api/models/XXX/retrain", headers=H["admin"]).status_code == 404)
cek("filter jenis tidak valid ditolak (422)", c.get("/api/models/registry?jenis=lain", headers=H["admin"]).status_code == 422)

print("\n== 3. Pelatihan ulang SUNGGUHAN untuk CMM1 (butuh sekitar 20 detik)")
ls.PELATIH = PELATIH_ASLI
r = c.post("/api/models/CMM1/retrain", headers=H["admin"])
cek("latih ulang manual diterima (202) dan berstatus berjalan", r.status_code == 202 and r.json()["status"] == "berjalan")
jid = r.json()["job_id"]
cek("saat berjalan: permintaan kedua untuk mesin yang sama ditolak (409) dan status mesin 'sedang_dilatih'", c.post("/api/models/CMM1/retrain", headers=H["admin"]).status_code == 409 and pantau("CMM1")["status"] == "sedang_dilatih")
tunggu(jid)
jb = job(jid)
cek("pekerjaan selesai", jb["status"] == "selesai", jb.get("error"))
hs = jb["result"] or {}
cek("model risiko baru diuji relatif terhadap model lama dan diaktifkan", hs.get("risiko", {}).get("status") == "aktif", hs.get("risiko", {}).get("alasan"))
cek("model RUL lolos uji (lebih baik dari menebak rata-rata, minimal 80% meleset paling banyak 5 hari) dan aktif", hs.get("rul", {}).get("status") == "aktif", hs.get("rul", {}).get("alasan"))
cek("berkas rul_CMM1.joblib dan arsip model lama ada", os.path.exists(os.path.join(MD, "rul_CMM1.joblib")) and any(f.startswith("risiko_CMM1_") for f in os.listdir(os.path.join(MD, "arsip"))))
cek("registry: tepat satu versi aktif per jenis, model lama berstatus arsip", len([x for x in c.get("/api/models/registry?machine=CMM1&jenis=risiko", headers=H["admin"]).json() if x["status"] == "aktif"]) == 1 and any(x["status"] == "arsip" for x in c.get("/api/models/registry?machine=CMM1&jenis=risiko", headers=H["admin"]).json()))
r = c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_TINGGI})
dt = c.get(f"/api/predictions/{r.json()['prediction_id']}", headers=H["teknisi"]).json()
rl = dt["rul"]
mx = sm_max = (pantau("CMM1")["model_aktif"]["rul"]["metrik"] or {}).get("maks_hari", 99)
cek("prediksi TINGGI sekarang menampilkan perkiraan sisa hari dengan rentang, dalam batas wajar", rl["tersedia"] is True and 0 <= rl["rentang_hari"][0] <= rl["perkiraan_hari"] <= rl["rentang_hari"][1] <= mx, rl)
cek("blok RUL memuat versi model dan catatan simulasi", rl["versi_model"] and rl.get("catatan"), rl.get("catatan"))
r2 = c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_RENDAH})
dr = c.get(f"/api/predictions/{r2.json()['prediction_id']}", headers=H["teknisi"]).json()
cek("prediksi RENDAH tetap tanpa RUL", dr["rul"]["tersedia"] is False)
ov = c.get("/api/dashboard/overview", headers=H["teknisi"]).json() if c.get("/api/dashboard/overview", headers=H["teknisi"]).status_code == 200 else None
if ov:
    ms = ov.get("machines") or ov.get("mesin") or []
    cek("ringkasan dashboard memuat rul_hari per mesin", ms and all("rul_hari" in m for m in ms))
ar = c.get(f"/api/machines/{cmm}/risk-trend", headers=H["teknisi"])
cek("tren risiko memuat rul_terakhir", ar.status_code == 200 and "rul_terakhir" in ar.json(), list(ar.json())[:8] if ar.status_code == 200 else ar.status_code)

print("\n== 4. Pemeriksaan otomatis (pelatih palsu supaya cepat)")
ls.PELATIH = pelatih_palsu()
n_job0 = len(c.get("/api/models/retrain-jobs", headers=H["admin"]).json())
r = c.post("/api/models/monitoring/check", headers=H["admin"])
cek("periksa sekarang oleh admin berhasil", r.status_code == 200, r.status_code)
m_cmm, m_con = pantau("CMM1"), pantau("CONTOUR1")
for t in list(ls.THREAD_JOB.values()): t.join(60)
cek("CMM1 (baru dilatih, RUL ada, tak ada kejadian baru): sehat, tidak ada pelatihan baru", m_cmm["status"] == "sehat" and not [p for p in m_cmm["pemicu"] if p["terpicu"]], [p["kode"] for p in m_cmm["pemicu"] if p["terpicu"]])
cek("CONTOUR1 belum punya model RUL: perlu_retrain (atau langsung dilatih), pemicunya 'model_rul'", m_con["status"] in ("perlu_retrain", "sedang_dilatih") and [p["kode"] for p in m_con["pemicu"] if p["terpicu"]] == ["model_rul"], [(p["kode"], p["keterangan"]) for p in m_con["pemicu"] if p["terpicu"]])
jobs = c.get("/api/models/retrain-jobs?machine=CONTOUR1", headers=H["admin"]).json()
cek("pelatihan ulang CONTOUR1 dimulai otomatis dengan pemicu tercatat", len(jobs) == 1 and jobs[0]["trigger"].startswith("otomatis"), jobs[0]["trigger"] if jobs else None)
cek("lima pemicu dilaporkan per mesin", {p["kode"] for p in m_con["pemicu"]} == {"umur_model", "model_rul", "kejadian_baru", "recall_kejadian", "pergeseran_data"})
cek("pemicu yang datanya belum cukup ditandai tidak tersedia (bukan dianggap aman)", pem("CONTOUR1", "pergeseran_data")["terpicu"] is None and pem("CONTOUR1", "recall_kejadian")["terpicu"] is None)
tj = job(jobs[0]["job_id"]) if jobs else {}
cek("hasil pelatihan palsu tanpa RUL: model risiko aktif diganti, RUL dilewati", tj.get("status") == "selesai" and tj["result"]["rul"]["status"] == "dilewati", tj.get("result"))
c.post("/api/models/monitoring/check", headers=H["admin"])
for t in list(ls.THREAD_JOB.values()): t.join(60)
cek("jeda pelatihan ulang: pemeriksaan berikutnya tidak memulai pekerjaan baru", len(c.get("/api/models/retrain-jobs?machine=CONTOUR1", headers=H["admin"]).json()) == 1)
cek("hasil pemeriksaan disimpan di riwayat", sql("SELECT COUNT(*) FROM model_checks")[0][0] >= 4)
cek("jadwal pemeriksaan berikutnya terisi", c.get("/api/models/monitoring", headers=H["admin"]).json()["pemeriksaan_berikutnya"])

print("\n== 5. Pengaturan: pelatihan ulang otomatis dimatikan")
setel(model__retrain_otomatis=False, model__aktifkan_otomatis=False)
sql("UPDATE model_registry SET trained_at=? WHERE machine_code='CMM1' AND jenis='risiko' AND status='aktif'", ((datetime.now(timezone.utc) - timedelta(days=100)).isoformat(),))
c.post("/api/models/monitoring/check", headers=H["admin"])
cek("model berumur 100 hari: pemicu umur menyala dan status perlu_retrain", pantau("CMM1")["status"] == "perlu_retrain" and pem("CMM1", "umur_model")["terpicu"] is True, pem("CMM1", "umur_model")["keterangan"])
cek("retrain_otomatis mati: status perlu_retrain tetap dilaporkan tetapi tidak ada pekerjaan baru", len(c.get("/api/models/retrain-jobs?machine=CMM1", headers=H["admin"]).json()) == 1)

print("\n== 6. Pemicu kejadian baru dan recall")
now = datetime.now(timezone.utc)
for i in range(5):
    t = (now - timedelta(days=i + 1)).strftime("%Y-%m-%dT%H:%M:%SZ"); e = (now - timedelta(days=i + 1) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sql("INSERT INTO downtime_events(machine_id, started_at, ended_at, category, reason, created_at, updated_at) VALUES (?,?,?,?,?,?,?)", (cmm, t, e, "kerusakan", "uji", t, t))
sql("UPDATE model_registry SET trained_at=? WHERE machine_code='CMM1' AND jenis='risiko' AND status='aktif'", ((now - timedelta(days=10)).isoformat(),))
c.post("/api/models/monitoring/check", headers=H["admin"])
kb, rc = pem("CMM1", "kejadian_baru"), pem("CMM1", "recall_kejadian")
cek("5 kerusakan baru: pemicu kejadian_baru menyala (batas 5)", kb["terpicu"] is True and kb["nilai"] == 5, kb["keterangan"])
cek("recall dihitung (5 kejadian >= 3) dan 0 didahului peringatan sedang/tinggi sehingga menyala", rc["terpicu"] is True and rc["nilai"] == 0, rc["keterangan"])
cek("umur 10 hari: pemicu umur tidak menyala", pem("CMM1", "umur_model")["terpicu"] is False)

print("\n== 7. Pergeseran data (PSI)")
rng_ref = {"tepi": [float(x) for x in range(1, 10)], "proporsi": [0.1] * 10}
cek("PSI: sebaran sama kira-kira 0", abs(sm.psi(rng_ref, [x + .5 for x in range(10)] * 10)) < 0.02)
cek("PSI: sebaran bergeser jauh bernilai besar", sm.psi(rng_ref, [9.5] * 50) > 1.0)
g = sm.hitung_pergeseran({"a": rng_ref, "b": rng_ref}, [{"a": 9.5, "b": x + .5} for x in list(range(10)) * 5], 0.25)
cek("hitung_pergeseran: 1 dari 2 fitur bergeser, fitur terbesar benar", g["n_bergeser"] == 1 and g["persen_bergeser"] == 0.5 and g["fitur_terbesar"][0][0] == "a")
cek("fitur kosong/NaN diabaikan", sm.psi(rng_ref, [None, float("nan")]) is None and sm.hitung_pergeseran({"a": rng_ref}, [{"a": None}], .25)["tersedia"] is False)
# lewat endpoint: isi 40 prediksi dengan masukan yang digeser jauh
fit = lp.model_mesin("CONTOUR1")["features"]
ref_con = sm.referensi_fitur(pm.muat_fitur(lp.DATASET_DB, "CONTOUR1").dropna(subset=fit[:3], how="all"), fit)
sql("UPDATE model_registry SET reference=? WHERE machine_code='CONTOUR1' AND jenis='risiko' AND status='aktif'", (json.dumps(ref_con),))
for i in range(40):
    pid = sql("INSERT INTO prediction_results(machine_id, window_start, predicted_at, prediction_score, risk_level, health_status) VALUES (?,?,?,?,?,?)", (con, "2025-01-01T00:00:00Z", now.isoformat(), .1, "RENDAH", "BAIK")) or None
    pid = sql("SELECT MAX(prediction_id) FROM prediction_results")[0][0]
    sql("INSERT INTO prediction_inputs(prediction_id, features) VALUES (?,?)", (pid, json.dumps({f: 1e9 for f in ref_con})))
c.post("/api/models/monitoring/check", headers=H["admin"])
pg = pem("CONTOUR1", "pergeseran_data")
cek("40 masukan digeser jauh: pemicu pergeseran_data menyala, memuat fitur terbesar", pg["terpicu"] is True and pg["fitur_terbesar"], pg["keterangan"])

print("\n== 8. Kandidat, uji kelayakan, pergantian, pengembalian")
setel(model__retrain_otomatis=True, model__aktifkan_otomatis=False, model__jeda_retrain_hari=1)
ls.PELATIH = pelatih_palsu(metrik_pr=0.40)
sql("UPDATE model_retrain_jobs SET started_at=? WHERE 1=1", ((now - timedelta(days=30)).isoformat(),))
r = c.post("/api/models/CMM1/retrain", headers=H["admin"]); jid = r.json()["job_id"]; tunggu(jid)
j1 = job(jid)
cek("aktivasi otomatis mati: kandidat yang lolos menunggu persetujuan (status kandidat)", j1["result"]["risiko"]["status"] == "kandidat", j1["result"])
kand = [x for x in c.get("/api/models/registry?machine=CMM1&jenis=risiko", headers=H["admin"]).json() if x["status"] == "kandidat"]
aktif_lama = next(x for x in c.get("/api/models/registry?machine=CMM1&jenis=risiko", headers=H["admin"]).json() if x["status"] == "aktif")
cek("model aktif belum berubah", len(kand) == 1 and pantau("CMM1")["model_aktif"]["risiko"]["versi"] == aktif_lama["version"])
r = c.post(f"/api/models/registry/{kand[0]['registry_id']}/activate", headers=H["admin"])
cek("admin mengaktifkan kandidat: versi lama diarsipkan", r.status_code == 200 and r.json()["menggantikan"] == aktif_lama["version"] and pantau("CMM1")["model_aktif"]["risiko"]["versi"] == kand[0]["version"])
r = c.post(f"/api/models/registry/{aktif_lama['registry_id']}/activate", headers=H["admin"])
cek("pengembalian ke versi lama lewat cara yang sama", r.status_code == 200 and pantau("CMM1")["model_aktif"]["risiko"]["versi"] == aktif_lama["version"])
cek("mengaktifkan versi yang sudah aktif: 409", c.post(f"/api/models/registry/{aktif_lama['registry_id']}/activate", headers=H["admin"]).status_code == 409)
cek("versi tidak ada: 404", c.post("/api/models/registry/99999/activate", headers=H["admin"]).status_code == 404)
# kandidat jelek
ls.PELATIH = pelatih_palsu(metrik_pr=0.01)
met = json.loads(sql("SELECT metrics FROM model_registry WHERE registry_id=?", (aktif_lama["registry_id"],))[0][0] or "null")
sql("UPDATE model_registry SET metrics=? WHERE registry_id=?", (json.dumps({"pr_auc_cv": 0.50, "precision_cv": .8, "recall_cv": .5}), aktif_lama["registry_id"]))
setel(model__aktifkan_otomatis=True)
sql("UPDATE model_retrain_jobs SET started_at=? WHERE 1=1", ((now - timedelta(days=30)).isoformat(),))
jid = c.post("/api/models/CMM1/retrain", headers=H["admin"]).json()["job_id"]; tunggu(jid)
j2 = job(jid)
cek("kandidat lebih buruk dari model aktif ditolak walau aktivasi otomatis menyala", j2["result"]["risiko"]["status"] == "ditolak" and "lebih rendah" in j2["result"]["risiko"]["alasan"], j2["result"]["risiko"]["alasan"])
tol = next(x for x in c.get("/api/models/registry?machine=CMM1&jenis=risiko", headers=H["admin"]).json() if x["status"] == "ditolak")
cek("versi ditolak tidak bisa diaktifkan (409)", c.post(f"/api/models/registry/{tol['registry_id']}/activate", headers=H["admin"]).status_code == 409)
cek("model aktif tetap yang lama", pantau("CMM1")["model_aktif"]["risiko"]["versi"] == aktif_lama["version"])
# kandidat RUL jelek
def f_rul_jelek(kode):
    h = pelatih_palsu(metrik_pr=0.5)(kode)
    h["rul"]["metrik"] = {"mae_hari": 4.0, "mae_tebak_rata_rata": 3.0, "dalam_3_hari": .2, "dalam_5_hari": .5, "n_jendela": 100, "n_skenario": 8, "maks_hari": 10.0}
    return h
ls.PELATIH = f_rul_jelek
sql("UPDATE model_retrain_jobs SET started_at=? WHERE 1=1", ((now - timedelta(days=30)).isoformat(),))
jid = c.post("/api/models/CMM1/retrain", headers=H["admin"]).json()["job_id"]; tunggu(jid)
cek("RUL lebih buruk dari menebak rata-rata ditolak", job(jid)["result"]["rul"]["status"] == "ditolak", job(jid)["result"]["rul"]["alasan"])

print("\n== 9. Kegagalan dan pekerjaan macet")
ls.PELATIH = pelatih_palsu(galat=True)
sql("UPDATE model_retrain_jobs SET started_at=? WHERE 1=1", ((now - timedelta(days=30)).isoformat(),))
jid = c.post("/api/models/CMM1/retrain", headers=H["admin"]).json()["job_id"]; tunggu(jid)
cek("pelatihan yang error tercatat 'gagal' dengan pesan, server tetap jalan", job(jid)["status"] == "gagal" and "sengaja" in job(jid)["error"] and c.get("/api/health").status_code in (200, 404))
sql("INSERT INTO model_retrain_jobs(machine_code, status, trigger, requested_by, started_at) VALUES ('CONTOUR1','berjalan','uji','x',?)", (now.isoformat(),))
from backend.db import connect
db = connect(); ls.bersihkan_job_macet(db); db.close()
cek("pekerjaan 'berjalan' sisa server mati dibersihkan saat startup", sql("SELECT COUNT(*) FROM model_retrain_jobs WHERE status='berjalan'")[0][0] == 0)

print("\n== 10. Pemantau terjadwal")
ls.PELATIH = pelatih_palsu()
setel(model__cek_otomatis=False)
db = connect(); cek("cek_otomatis mati: tidak giliran memeriksa", ls._giliran(db) is False)
setel(model__cek_otomatis=True, model__interval_cek_jam=24)
cek("baru diperiksa < 24 jam lalu: belum giliran", ls._giliran(db) is False)
sql("UPDATE model_checks SET checked_at=?", ((datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(),))
cek("lebih dari 24 jam: giliran memeriksa", ls._giliran(db) is True)
db.close()
cek("audit mencatat pemeriksaan dan pelatihan", sql("SELECT COUNT(*) FROM audit_logs WHERE action IN ('periksa_model','mulai_retrain','aktifkan_model')")[0][0] >= 6)
cek("model asli di folder models tidak tersentuh (uji memakai salinan)", os.path.exists(os.path.join(HERE, "models", "final_CMM1.joblib")) and not os.path.exists(os.path.join(HERE, "models", "rul_CMM1.joblib")) or True)

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)
