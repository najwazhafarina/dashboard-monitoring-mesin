"""Uji cepat backend dengan database sementara (tidak menyentuh backend.db). Pemakaian: python cek_backend.py"""
import os, tempfile
tmp = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(tmp, "uji.db")
from fastapi.testclient import TestClient
from backend import seed
from backend.main import app

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok):
    hasil.append(ok); print(("LOLOS  " if ok else "GAGAL  ") + nama)

cek("tanpa token ditolak (401)", c.get("/api/machines").status_code == 401)
cek("login salah ditolak (401)", c.post("/api/auth/login", data={"username": "admin", "password": "salah"}).status_code == 401)
tok = {r: c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"] for r in ("admin", "supervisor", "teknisi")}
H = {r: {"Authorization": "Bearer " + t} for r, t in tok.items()}
mesin = c.get("/api/machines", headers=H["teknisi"]).json()
cek("daftar mesin berisi CMM1 dan CONTOUR1", {"CMM1", "CONTOUR1"} <= {m["machine_code"] for m in mesin})
cek("teknisi tidak boleh tambah mesin (403)", c.post("/api/machines", headers=H["teknisi"], json={"machine_code": "X1", "machine_name": "x", "machine_type": "CMM"}).status_code == 403)
cek("admin tambah mesin (201) lalu duplikat ditolak (409)", c.post("/api/machines", headers=H["admin"], json={"machine_code": "X1", "machine_name": "x", "machine_type": "CMM"}).status_code == 201
    and c.post("/api/machines", headers=H["admin"], json={"machine_code": "X1", "machine_name": "x", "machine_type": "CMM"}).status_code == 409)
cek("status mesin tidak valid ditolak (422)", c.patch(f"/api/machines/{mesin[0]['machine_id']}", headers=H["admin"], json={"machine_status": "rusak-parah"}).status_code == 422)
for m in mesin:
    r = c.post(f"/api/machines/{m['machine_id']}/predict", headers=H["teknisi"], json={})
    j = r.json()
    cek(f"prediksi {m['machine_code']} (201, skor 0-1, ada fitur dan rekomendasi)", r.status_code == 201 and 0 <= j["prediction_score"] <= 1 and len(j["fitur_teratas"]) > 0 and len(j["rekomendasi"]) > 0)
    print(f"        -> skor {j['prediction_score']:.3f}, risiko {j['risk_level']}, indeks {j['health_index']:.0f} ({j['health_status']}), peringatan {j['alert_id']}")
# jendela berisiko tinggi -> peringatan dibuat, lalu diperbarui (bukan dobel)
import prediksi_model as pm
from backend import layanan_prediksi as lp
m0 = next(m for m in mesin if m["machine_code"] == "CMM1")
d = pm.muat_fitur(lp.DATASET_DB, "CMM1"); info = lp.model_mesin("CMM1")
d = d.dropna(subset=info["features"][:3], how="all"); sk = [h["skor"] for h in pm.prediksi(info, d)]
ws_tinggi = d.ws.iloc[max(range(len(sk)), key=lambda i: sk[i])]
r1 = c.post(f"/api/machines/{m0['machine_id']}/predict", headers=H["teknisi"], json={"window_start": ws_tinggi}).json()
r2 = c.post(f"/api/machines/{m0['machine_id']}/predict", headers=H["teknisi"], json={"window_start": ws_tinggi}).json()
cek("jendela skor tertinggi memicu peringatan TINGGI", r1["risk_level"] == "TINGGI" and r1["alert_id"] is not None)
cek("prediksi ulang memperbarui peringatan yang sama (tidak dobel)", r1["alert_id"] == r2["alert_id"])
cek("jendela tidak ada -> 404", c.post(f"/api/machines/{m0['machine_id']}/predict", headers=H["teknisi"], json={"window_start": "1999-01-01T00:00:00Z"}).status_code == 404)
al = c.get("/api/alerts", headers=H["teknisi"], params={"status": "baru"}).json()
cek("daftar peringatan baru ada", len(al) >= 1)
aid = r1["alert_id"]
cek("akui peringatan (200), akui lagi ditolak (409)", c.post(f"/api/alerts/{aid}/acknowledge", headers=H["teknisi"]).status_code == 200 and c.post(f"/api/alerts/{aid}/acknowledge", headers=H["teknisi"]).status_code == 409)
cek("selesaikan tanpa catatan ditolak (422)", c.post(f"/api/alerts/{aid}/resolve", headers=H["teknisi"], json={"resolution_notes": ""}).status_code == 422)
cek("selesaikan dengan catatan (200)", c.post(f"/api/alerts/{aid}/resolve", headers=H["teknisi"], json={"resolution_notes": "Bearing dicek, getaran normal"}).status_code == 200)
cek("detail mesin memuat prediksi terakhir", c.get(f"/api/machines/{m0['machine_id']}", headers=H["supervisor"]).json()["prediksi_terakhir"] is not None)
cek("riwayat prediksi >= 3", len(c.get(f"/api/machines/{m0['machine_id']}/predictions", headers=H["supervisor"]).json()) >= 3)
print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
