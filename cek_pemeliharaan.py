"""Uji jalur 5-6 (pemeliharaan, inspeksi, suku cadang) dengan database sementara. Pemakaian: python cek_pemeliharaan.py"""
import os, tempfile
os.environ["BACKEND_DB"] = os.path.join(tempfile.mkdtemp(), "uji.db")
from fastapi.testclient import TestClient
from backend import seed
from backend.main import app
seed.main()
c = TestClient(app); hasil = []
def cek(n, ok, i=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + n + (f"  [{i}]" if i else ""))
H = {r: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"]} for r in ("admin", "supervisor", "teknisi")}
tek_id = c.get("/api/technicians", headers=H["supervisor"]).json()[0]["user_id"]
cek("teknisi tidak boleh melihat daftar teknisi untuk penugasan (403)", c.get("/api/technicians", headers=H["teknisi"]).status_code == 403)
mid = c.get("/api/machines", headers=H["admin"]).json()[0]["machine_id"]
r = c.post("/api/maintenance", headers=H["teknisi"], json={"machine_id": mid, "maintenance_type": "korektif", "description": "Getaran naik"})
pid = r.json()["maintenance_id"]; cek("ajukan pemeliharaan (201, status diajukan)", r.status_code == 201 and r.json()["maintenance_status"] == "diajukan")
cek("jenis pemeliharaan tidak valid ditolak (422)", c.post("/api/maintenance", headers=H["teknisi"], json={"machine_id": mid, "maintenance_type": "ngawur", "description": "xxx"}).status_code == 422)
cek("mesin tidak ada ditolak (404)", c.post("/api/maintenance", headers=H["teknisi"], json={"machine_id": 999, "maintenance_type": "korektif", "description": "xxx"}).status_code == 404)
cek("mulai sebelum ditugaskan ditolak (409)", c.post(f"/api/maintenance/{pid}/start", headers=H["supervisor"]).status_code == 409)
cek("teknisi tidak boleh menugaskan (403)", c.post(f"/api/maintenance/{pid}/assign", headers=H["teknisi"], json={"assigned_to": tek_id, "scheduled_at": "2026-11-20T01:00:00Z"}).status_code == 403)
cek("menugaskan ke non-teknisi ditolak (422)", c.post(f"/api/maintenance/{pid}/assign", headers=H["supervisor"], json={"assigned_to": 1, "scheduled_at": "2026-11-20T01:00:00Z"}).status_code == 422)
cek("supervisor menugaskan teknisi (dijadwalkan)", c.post(f"/api/maintenance/{pid}/assign", headers=H["supervisor"], json={"assigned_to": tek_id, "scheduled_at": "2026-11-20T01:00:00Z"}).json().get("maintenance_status") == "dijadwalkan")
cek("inspeksi sebelum dimulai ditolak (409)", c.post(f"/api/maintenance/{pid}/inspections", headers=H["teknisi"], json={"inspection_result": "normal", "inspection_notes": "cek"}).status_code == 409)
cek("teknisi yang ditugaskan memulai (dikerjakan)", c.post(f"/api/maintenance/{pid}/start", headers=H["teknisi"]).json().get("maintenance_status") == "dikerjakan")
cek("selesai tanpa inspeksi ditolak (409)", c.post(f"/api/maintenance/{pid}/complete", headers=H["teknisi"]).status_code == 409)
cek("catat inspeksi (201)", c.post(f"/api/maintenance/{pid}/inspections", headers=H["teknisi"], json={"inspection_result": "perlu_tindak_lanjut", "inspection_notes": "Bearing aus"}).status_code == 201)
# suku cadang
sp = c.post("/api/spare-parts", headers=H["supervisor"], json={"part_code": "BRG-01", "part_name": "Bearing udara", "stock_quantity": 3, "minimum_stock": 2})
sid = sp.json()["part_id"]; cek("tambah suku cadang (201)", sp.status_code == 201)
cek("kode ganda ditolak (409)", c.post("/api/spare-parts", headers=H["supervisor"], json={"part_code": "BRG-01", "part_name": "x"}).status_code == 409)
cek("teknisi tidak boleh menambah stok (403)", c.post(f"/api/spare-parts/{sid}/transactions", headers=H["teknisi"], json={"transaction_type": "masuk", "quantity": 1}).status_code == 403)
cek("keluar tanpa maintenance_id ditolak (422)", c.post(f"/api/spare-parts/{sid}/transactions", headers=H["teknisi"], json={"transaction_type": "keluar", "quantity": 1}).status_code == 422)
cek("keluar melebihi stok ditolak (409), stok tetap 3", c.post(f"/api/spare-parts/{sid}/transactions", headers=H["teknisi"], json={"transaction_type": "keluar", "quantity": 5, "maintenance_id": pid}).status_code == 409
    and next(x for x in c.get("/api/spare-parts", headers=H["teknisi"]).json() if x["part_id"] == sid)["stock_quantity"] == 3)
t = c.post(f"/api/spare-parts/{sid}/transactions", headers=H["teknisi"], json={"transaction_type": "keluar", "quantity": 2, "maintenance_id": pid}).json()
cek("pakai 2 bearing: stok jadi 1 dan ditandai stok rendah", t.get("stok_sekarang") == 1 and t.get("stok_rendah") is True, str(t))
cek("filter stok_rendah memuat bearing", any(x["part_id"] == sid for x in c.get("/api/spare-parts", headers=H["teknisi"], params={"stok_rendah": "true"}).json()))
d = c.get(f"/api/maintenance/{pid}", headers=H["teknisi"]).json()
cek("detail memuat 1 inspeksi dan 1 suku cadang terpakai", len(d["inspeksi"]) == 1 and len(d["suku_cadang_terpakai"]) == 1 and d["suku_cadang_terpakai"][0]["quantity"] == 2)
cek("selesaikan pekerjaan (selesai)", c.post(f"/api/maintenance/{pid}/complete", headers=H["teknisi"]).json().get("maintenance_status") == "selesai")
cek("pekerjaan selesai tidak bisa dibatalkan (409)", c.post(f"/api/maintenance/{pid}/cancel", headers=H["supervisor"]).status_code == 409)
cek("suku cadang tidak bisa dipakai pada pekerjaan selesai (409)", c.post(f"/api/spare-parts/{sid}/transactions", headers=H["teknisi"], json={"transaction_type": "keluar", "quantity": 1, "maintenance_id": pid}).status_code == 409)
# teknisi lain tidak boleh mengubah pekerjaan yang bukan miliknya + keterkaitan peringatan
p2 = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": mid, "maintenance_type": "preventif", "description": "Rutin"}).json()["maintenance_id"]
cek("daftar pemeliharaan menyaring status", all(x["maintenance_status"] == "diajukan" for x in c.get("/api/maintenance", headers=H["supervisor"], params={"status": "diajukan"}).json()))
cek("batalkan pekerjaan yang diajukan (batal)", c.post(f"/api/maintenance/{p2}/cancel", headers=H["supervisor"]).json().get("maintenance_status") == "batal")
cek("peringatan yang tidak ada ditolak (404)", c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": mid, "alert_id": 12345, "maintenance_type": "korektif", "description": "xxx"}).status_code == 404)
print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")