"""Uji Tahap C: alert (kategori, penugasan, riwayat, evaluasi aturan), notifikasi, tren risiko, perbandingan mesin, informasi model. Memakai database sementara.
Pemakaian dari folder magang_ahm:  python cek_alert.py"""
import os, tempfile
from datetime import datetime, timedelta, timezone
os.environ["BACKEND_DB"] = os.path.join(tempfile.mkdtemp(), "uji.db")
from fastapi.testclient import TestClient
from backend import seed
from backend.main import app

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

PERAN = ("admin", "supervisor", "planner", "teknisi", "viewer")
H = {r: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"]} for r in PERAN}
sekarang = datetime.now(timezone.utc).replace(microsecond=0)
def T(**k):
    return (sekarang - timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%SZ")
def kirim(mid, daftar):
    return c.post(f"/api/machines/{mid}/signals", headers=H["admin"], json={"signals": [
        {"recorded_at": w, "signal_name": s, "value_num": n, "value_text": t, "unit": u} for w, s, n, t, u in daftar]})
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]
def notif(r):
    return c.get("/api/notifications", headers=H[r]).json()

# jendela dengan skor tertinggi supaya prediksi memicu alert (jendela terakhir berisiko rendah)
import prediksi_model as pm
from backend import layanan_prediksi as lp
_d = pm.muat_fitur(lp.DATASET_DB, "CMM1"); _i = lp.model_mesin("CMM1")
_d = _d.dropna(subset=_i["features"][:3], how="all"); _sk = [h["skor"] for h in pm.prediksi(_i, _d)]
WS_TINGGI = _d.ws.iloc[max(range(len(_sk)), key=lambda k: _sk[k])]

print("\n== 1. Alert prediktif: kategori, riwayat, notifikasi")
cek("kategori alert: 6 kategori dan 5 tingkat keparahan", len(c.get("/api/alerts/categories", headers=H["viewer"]).json()["kategori"]) == 6 and len(c.get("/api/alerts/categories", headers=H["viewer"]).json()["tingkat_keparahan"]) == 5)
r = c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_TINGGI})
cek("prediksi dibuat (201)", r.status_code == 201)
r = c.get("/api/alerts", headers=H["viewer"]).json()
n_awal = len(r)
cek("hasil prediksi CMM1 memicu alert berkategori prediktif", n_awal >= 1 and all(x["category"] == "prediktif" for x in r), str([(x["severity"], x["category"]) for x in r]))
aid = r[0]["alert_id"]
d = c.get(f"/api/alerts/{aid}", headers=H["viewer"]).json()
cek("detail alert: pemicu, prediksi, rekomendasi, label simulasi, dan riwayat 'dibuat'", d["trigger_detail"]["prediction_score"] is not None and d["prediksi"] is not None and len(d["rekomendasi"]) >= 1 and d["label_simulasi"]
    and [e["event_type"] for e in d["riwayat"]] == ["dibuat"])
cek("supervisor dan admin menerima notifikasi alert baru", notif("supervisor")["belum_dibaca"] >= 1 and notif("admin")["belum_dibaca"] >= 1)
cek("teknisi, planner, dan viewer tidak menerima notifikasi alert baru", all(notif(x)["belum_dibaca"] == 0 for x in ("teknisi", "planner", "viewer")))
c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS_TINGGI})
cek("prediksi ulang memperbarui alert yang sama, tidak dobel", len(c.get("/api/alerts", headers=H["viewer"]).json()) == n_awal)
cek("detail alert yang tidak ada (404)", c.get("/api/alerts/99999", headers=H["viewer"]).status_code == 404)
cek("filter kategori, tingkat, dan status", len(c.get("/api/alerts", headers=H["viewer"], params={"kategori": "prediktif", "status": "baru"}).json()) == n_awal and c.get("/api/alerts", headers=H["viewer"], params={"kategori": "downtime"}).json() == []
    and c.get("/api/alerts", headers=H["viewer"], params={"kategori": "ngawur"}).status_code == 422)

print("\n== 2. Penugasan, pengakuan, penyelesaian")
ass = c.get("/api/alerts/assignees", headers=H["supervisor"]).json()
tek = next(x["user_id"] for x in ass if x["username"] == "teknisi")
cek("calon penerima tugas: hanya peran yang bisa mengerjakan alert", {"teknisi", "supervisor", "admin"} <= {x["username"] for x in ass} and "viewer" not in {x["username"] for x in ass})
cek("teknisi tidak boleh melihat calon penerima atau menugaskan (403)", c.get("/api/alerts/assignees", headers=H["teknisi"]).status_code == 403 and c.post(f"/api/alerts/{aid}/assign", headers=H["teknisi"], json={"assigned_to": tek}).status_code == 403)
viewer_id = next(u["user_id"] for u in c.get("/api/admin/users", headers=H["admin"]).json() if u["username"] == "viewer")
cek("menugaskan ke viewer ditolak (422)", c.post(f"/api/alerts/{aid}/assign", headers=H["supervisor"], json={"assigned_to": viewer_id}).status_code == 422)
r = c.post(f"/api/alerts/{aid}/assign", headers=H["supervisor"], json={"assigned_to": tek, "catatan": "Tolong cek bearing"})
cek("supervisor menugaskan alert ke teknisi (200)", r.status_code == 200 and r.json()["assigned_to"] == tek)
cek("teknisi menerima notifikasi penugasan", any("ditugaskan" in x["message"] for x in notif("teknisi")["items"]))
cek("filter ditugaskan_ke_saya memuat alert itu untuk teknisi, kosong untuk viewer", [x["alert_id"] for x in c.get("/api/alerts", headers=H["teknisi"], params={"ditugaskan_ke_saya": "true"}).json()] == [aid]
    and c.get("/api/alerts", headers=H["viewer"], params={"ditugaskan_ke_saya": "true"}).json() == [])
cek("akui (200), akui lagi ditolak (409)", c.post(f"/api/alerts/{aid}/acknowledge", headers=H["teknisi"]).status_code == 200 and c.post(f"/api/alerts/{aid}/acknowledge", headers=H["teknisi"]).status_code == 409)
cek("viewer tidak boleh mengakui (403)", c.post(f"/api/alerts/{aid}/acknowledge", headers=H["viewer"]).status_code == 403)
cek("selesaikan tanpa catatan ditolak (422)", c.post(f"/api/alerts/{aid}/resolve", headers=H["teknisi"], json={"resolution_notes": ""}).status_code == 422)
cek("selesaikan dengan catatan (200)", c.post(f"/api/alerts/{aid}/resolve", headers=H["teknisi"], json={"resolution_notes": "Bearing dicek, getaran normal"}).status_code == 200)
cek("alert selesai tidak bisa ditugaskan lagi (409)", c.post(f"/api/alerts/{aid}/assign", headers=H["supervisor"], json={"assigned_to": tek}).status_code == 409)
d = c.get(f"/api/alerts/{aid}", headers=H["viewer"]).json()
cek("riwayat alert lengkap berurutan: dibuat, ditugaskan, diakui, diselesaikan", [e["event_type"] for e in d["riwayat"]] == ["dibuat", "ditugaskan", "diakui", "diselesaikan"], str([e["event_type"] for e in d["riwayat"]]))
rh = c.get("/api/alerts/history", headers=H["viewer"], params={"jenis": "ditugaskan"}).json()
cek("riwayat global bisa disaring menurut jenis peristiwa", rh["total"] == 1 and rh["items"][0]["username"] == "supervisor" and rh["items"][0]["machine_code"] == "CMM1")

print("\n== 3. Notifikasi")
n = notif("teknisi")
cek("jumlah belum dibaca sesuai", n["belum_dibaca"] == len([x for x in n["items"] if x["read_at"] is None]) >= 1)
nid = n["items"][0]["notif_id"]
cek("tandai satu dibaca (200)", c.post(f"/api/notifications/{nid}/read", headers=H["teknisi"]).status_code == 200 and notif("teknisi")["belum_dibaca"] == n["belum_dibaca"] - 1)
cek("notifikasi pengguna lain tidak bisa ditandai (404)", c.post(f"/api/notifications/{nid}/read", headers=H["viewer"]).status_code == 404)
c.post("/api/notifications/read-all", headers=H["supervisor"])
cek("tandai semua dibaca", notif("supervisor")["belum_dibaca"] == 0 and len(c.get("/api/notifications", headers=H["supervisor"], params={"belum_dibaca": "true"}).json()["items"]) == 0)
cek("notifikasi butuh login (401)", c.get("/api/notifications").status_code == 401)

print("\n== 4. Evaluasi aturan alert")
cek("tanpa izin monitoring.kerjakan ditolak (403)", c.post("/api/alerts/evaluate", headers=H["viewer"], json={}).status_code == 403)
cek("mesin tidak ada (404)", c.post("/api/alerts/evaluate", headers=H["admin"], json={"machine_id": 9999}).status_code == 404)
kirim(con, [(T(minutes=3), "execution", None, "STOPPED", ""), (T(minutes=3), "error_text", None, "FATAL ERROR", ""),
            (T(minutes=3), "characteristics_all", 100, None, "hitungan"), (T(minutes=3), "characteristics_good", 70, None, "hitungan"), (T(minutes=3), "characteristics_bad", 30, None, "hitungan")])
cek("atur quality_rate_min=90 pada konfigurasi mesin (200)", c.patch(f"/api/machines/{con}", headers=H["supervisor"], json={"configuration": {"quality_rate_min": 90}}).status_code == 200)
cek("quality_rate_min di atas 100 ditolak (422)", c.patch(f"/api/machines/{con}", headers=H["supervisor"], json={"configuration": {"quality_rate_min": 150}}).status_code == 422)
ev = c.post("/api/alerts/evaluate", headers=H["teknisi"], json={"machine_id": con}).json()
kat = {(x["kategori"], x["severity"]) for x in ev["dibuat"]}
cek("data segar: downtime sedang, error fatal tinggi, kualitas tinggi (70 < 90-10)", {("downtime", "sedang"), ("kondisi_mesin", "tinggi"), ("kualitas", "tinggi")} <= kat, str(sorted(kat)))
ev2 = c.post("/api/alerts/evaluate", headers=H["teknisi"], json={"machine_id": con}).json()
cek("evaluasi ulang tidak membuat alert dobel (hanya diperbarui)", ev2["dibuat"] == [] and len(ev2["diperbarui"]) >= 3)
kirim(cmm, [(T(hours=30), "execution", None, "ACTIVE", "")])
a3 = c.post("/api/alerts/evaluate", headers=H["admin"], json={"machine_id": cmm}).json()
cek("CMM1: data lama 30 jam -> alert ketersediaan_data sedang; downtime tidak dihitung dari data basi", ("ketersediaan_data", "sedang") in {(x["kategori"], x["severity"]) for x in a3["dibuat"]} and not any(x["kategori"] == "downtime" for x in a3["dibuat"]), str(a3["dibuat"]))
tek_id = tek
pm = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": con, "maintenance_type": "preventif", "description": "Rutin"}).json()["maintenance_id"]
c.post(f"/api/maintenance/{pm}/assign", headers=H["supervisor"], json={"assigned_to": tek_id, "scheduled_at": "2020-01-01T01:00:00Z"})
a4 = c.post("/api/alerts/evaluate", headers=H["admin"], json={"machine_id": con}).json()
cek("pekerjaan lewat tenggat -> alert jadwal_maintenance rendah", ("jadwal_maintenance", "rendah") in {(x["kategori"], x["severity"]) for x in a4["dibuat"]})
cek("detail alert non-prediktif memuat rekomendasi sesuai kategorinya", any("Periksa" in x or "Tinjau" in x or "Pastikan" in x for x in c.get(f"/api/alerts/{ev['dibuat'][0]['alert_id']}", headers=H["viewer"]).json()["rekomendasi"]))
cek("evaluasi semua mesin berjalan dan memuat aturan", c.post("/api/alerts/evaluate", headers=H["admin"], json={}).json()["mesin_dievaluasi"] >= 2 and len(ev["aturan"]) >= 5)
cek("alert hasil evaluasi tercatat di log audit", any(x["action"] == "evaluasi_alert" for x in c.get("/api/admin/audit-log", headers=H["admin"], params={"modul": "alert"}).json()["items"]))

print("\n== 5. Tren risiko, perbandingan, informasi model")
tr = c.get(f"/api/machines/{cmm}/risk-trend", headers=H["viewer"]).json()
cek("tren risiko dengan 2 prediksi: tersedia, urut lama ke baru, label simulasi, estimasi menuju risiko tinggi belum tersedia (data kurang)", tr["tersedia"] and tr["jumlah_titik"] == 2 and tr["titik"][0]["predicted_at"] <= tr["titik"][1]["predicted_at"]
    and tr["label_simulasi"].startswith("SIMULASI") and tr["estimasi_menuju_risiko_tinggi"]["tersedia"] is False)
tr0 = c.get(f"/api/machines/{con}/risk-trend", headers=H["viewer"]).json()
cek("mesin tanpa prediksi: tersedia=false dengan alasan", tr0["tersedia"] is False and "minimal 2" in tr0["alasan"])
cek("tren risiko butuh izin prediction.lihat dan mesin harus ada", c.get("/api/machines/9999/risk-trend", headers=H["viewer"]).status_code == 404 and c.get(f"/api/machines/{cmm}/risk-trend").status_code == 401)
cp = c.get("/api/comparison", headers=H["viewer"], params={"ids": f"{cmm},{con}"}).json()
cek("perbandingan 2 mesin: memuat prediksi, kualitas, ketersediaan, alert", len(cp["mesin"]) == 2 and cp["mesin"][0]["prediksi"] is not None and cp["mesin"][1]["prediksi"] is None
    and cp["mesin"][1]["quality_rate"] == 70.0 and cp["mesin"][1]["alert_terbuka"] >= 3)
cek("beda jenis mesin: ada peringatan skor tidak sebanding", len(cp["peringatan"]) == 1 and cp["label_simulasi"].startswith("SIMULASI"))
cek("ids kurang dari 2, bukan angka, atau mesin tidak ada ditolak", c.get("/api/comparison", headers=H["viewer"], params={"ids": str(cmm)}).status_code == 422 and c.get("/api/comparison", headers=H["viewer"], params={"ids": "a,b"}).status_code == 422
    and c.get("/api/comparison", headers=H["viewer"], params={"ids": f"{cmm},9999"}).status_code == 404)
mo = c.get("/api/models", headers=H["viewer"]).json()
m1 = next(x for x in mo["model"] if x["machine_code"] == "CMM1")
cek("informasi model: nama, versi, fitur, ambang, simulasi", m1["tersedia"] and m1["model_name"] == "random_forest" and m1["jumlah_fitur"] == len(m1["fitur"]) > 0 and m1["ambang_tinggi"] > m1["ambang_sedang"] and m1["simulasi"] is True, f"{m1['jumlah_fitur']} fitur")
cek("informasi model memuat tanggal pelatihan dan pemeriksaan kriteria dari laporan", m1.get("dilatih_pada") is not None and (m1["pemeriksaan_kriteria"] is None or "hasil" in m1["pemeriksaan_kriteria"]), str((m1.get("pemeriksaan_kriteria") or {}).get("hasil")))
cek("model: estimasi menuju risiko tinggi dijelaskan dihitung lewat risk-trend", mo["estimasi_menuju_risiko_tinggi"]["tersedia"] is True and "risk-trend" in mo["estimasi_menuju_risiko_tinggi"]["keterangan"])

print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
