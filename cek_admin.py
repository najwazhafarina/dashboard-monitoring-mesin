"""Uji Tahap A: peran dan izin per modul, kelola pengguna, audit log, dan label Simulasi. Memakai database sementara (tidak menyentuh backend.db).
Pemakaian dari folder magang_ahm:  python cek_admin.py"""
import json, os, sqlite3, tempfile
tmp = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(tmp, "uji.db")
from fastapi.testclient import TestClient
from backend import seed
from backend.izin import IZIN_VALID
from backend.main import app

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

def masuk(u, p):
    r = c.post("/api/auth/login", data={"username": u, "password": p})
    return r, {"Authorization": "Bearer " + r.json().get("access_token", "")}

PERAN = ("admin", "supervisor", "planner", "teknisi", "viewer")
H, RES = {}, {}
for r in PERAN:
    RES[r], H[r] = masuk(r, r + "123")
cmm = next(m for m in c.get("/api/machines", headers=H["admin"]).json() if m["machine_code"] == "CMM1")["machine_id"]

print("\n== 1. Peran dan izin bawaan")
cek("kelima peran bisa login dan punya nama tampil", all(RES[r].status_code == 200 and RES[r].json()["role_tampil"] for r in PERAN),
    ", ".join(RES[r].json().get("role_tampil", "?") for r in PERAN))
izin = {r: set(c.get("/api/auth/me", headers=H[r]).json()["izin"]) for r in PERAN}
cek("admin memegang semua izin", izin["admin"] == set(IZIN_VALID), f"{len(izin['admin'])} izin")
cek("viewer hanya punya izin lihat", all(i.endswith(".lihat") for i in izin["viewer"]) and len(izin["viewer"]) > 0)
cek("teknisi bisa menjalankan prediksi dan menangani alert, tapi tidak menugaskan", {"prediction.buat", "alert.kerjakan"} <= izin["teknisi"] and "maintenance.tugaskan" not in izin["teknisi"])
cek("planner bisa menugaskan, tapi tidak menjalankan prediksi", "maintenance.tugaskan" in izin["planner"] and "prediction.buat" not in izin["planner"])

print("\n== 2. Izin ditegakkan di endpoint")
cek("viewer boleh melihat daftar mesin (200)", c.get("/api/machines", headers=H["viewer"]).status_code == 200)
r = c.post(f"/api/machines/{cmm}/predict", headers=H["viewer"], json={})
cek("viewer tidak boleh menjalankan prediksi (403, pesan menyebut izinnya)", r.status_code == 403 and "prediction.buat" in r.json()["detail"], r.json()["detail"])
cek("viewer tidak boleh menambah mesin (403)", c.post("/api/machines", headers=H["viewer"], json={"machine_code": "Z1", "machine_name": "z", "machine_type": "CMM"}).status_code == 403)
cek("planner tidak boleh menjalankan prediksi (403)", c.post(f"/api/machines/{cmm}/predict", headers=H["planner"], json={}).status_code == 403)
pm = c.post("/api/maintenance", headers=H["planner"], json={"machine_id": cmm, "maintenance_type": "preventif", "description": "Rutin bulanan"})
cek("planner boleh mengajukan pemeliharaan (201)", pm.status_code == 201)
tek = c.get("/api/technicians", headers=H["planner"]).json()
asg = {"assigned_to": tek[0]["user_id"], "scheduled_at": "2026-11-25T01:00:00Z"}
cek("planner tidak bisa menugaskan permintaan yang belum disetujui supervisor (409)", c.post(f"/api/maintenance/{pm.json()['maintenance_id']}/assign", headers=H["planner"], json=asg).status_code == 409)
cek("planner tidak boleh menyetujui permintaan (403)", c.post(f"/api/maintenance/{pm.json()['maintenance_id']}/review", headers=H["planner"], json={"keputusan": "setujui"}).status_code == 403)
cek("supervisor menyetujui, lalu planner boleh melihat daftar teknisi dan menugaskan (200)", c.post(f"/api/maintenance/{pm.json()['maintenance_id']}/review", headers=H["supervisor"], json={"keputusan": "setujui"}).status_code == 200
    and len(tek) >= 1 and c.post(f"/api/maintenance/{pm.json()['maintenance_id']}/assign", headers=H["planner"], json=asg).status_code == 200)
cek("viewer tidak boleh mengajukan pemeliharaan (403)", c.post("/api/maintenance", headers=H["viewer"], json={"machine_id": cmm, "maintenance_type": "preventif", "description": "xxx"}).status_code == 403)
cek("teknisi tidak boleh membuka menu administrasi (403)", c.get("/api/admin/users", headers=H["teknisi"]).status_code == 403)
cek("supervisor tidak boleh membuka menu administrasi (403)", c.get("/api/admin/audit-log", headers=H["supervisor"]).status_code == 403)
cek("endpoint /api/users yang lama sudah tidak ada (404)", c.get("/api/users", headers=H["admin"]).status_code == 404)
cek("tanpa token ditolak (401)", c.get("/api/admin/users").status_code == 401)

print("\n== 3. Kelola pengguna (hanya admin)")
cek("daftar pengguna berisi 5 akun contoh", len(c.get("/api/admin/users", headers=H["admin"]).json()) >= 5)
baru = {"username": "budi.teknisi", "password": "rahasia123", "full_name": "Budi Teknisi", "role": "teknisi"}
cek("kata sandi kurang dari 8 karakter ditolak (422)", c.post("/api/admin/users", headers=H["admin"], json={**baru, "password": "pendek"}).status_code == 422)
cek("peran yang tidak ada ditolak (422)", c.post("/api/admin/users", headers=H["admin"], json={**baru, "role": "dewa"}).status_code == 422)
r = c.post("/api/admin/users", headers=H["admin"], json=baru)
cek("tambah pengguna (201), kata sandi tidak ikut dikembalikan", r.status_code == 201 and "password" not in json.dumps(r.json()).lower(), str(r.json().get("username")))
uid = r.json()["user_id"]
cek("username kembar ditolak (409)", c.post("/api/admin/users", headers=H["admin"], json=baru).status_code == 409)
rb, Hb = masuk("budi.teknisi", "rahasia123")
cek("pengguna baru bisa login dengan peran teknisi", rb.status_code == 200 and rb.json()["role"] == "teknisi")
cek("supervisor tidak boleh menambah pengguna (403)", c.post("/api/admin/users", headers=H["supervisor"], json={**baru, "username": "x.y"}).status_code == 403)
r = c.patch(f"/api/admin/users/{uid}", headers=H["admin"], json={"role": "planner"})
cek("admin mengubah peran pengguna (planner)", r.status_code == 200 and r.json()["role"] == "planner")
cek("izin mengikuti peran baru tanpa login ulang (token lama tetap, izin berubah)", "maintenance.tugaskan" in c.get("/api/auth/me", headers=Hb).json()["izin"])
r = c.post(f"/api/admin/users/{uid}/reset-password", headers=H["admin"], json={"new_password": "baru-12345"})
cek("atur ulang kata sandi: yang lama gagal, yang baru berhasil", r.status_code == 200 and masuk("budi.teknisi", "rahasia123")[0].status_code == 401 and masuk("budi.teknisi", "baru-12345")[0].status_code == 200)
cek("atur ulang dengan kata sandi pendek ditolak (422)", c.post(f"/api/admin/users/{uid}/reset-password", headers=H["admin"], json={"new_password": "123"}).status_code == 422)
r = c.patch(f"/api/admin/users/{uid}", headers=H["admin"], json={"account_status": "nonaktif"})
cek("nonaktifkan pengguna: login ditolak dan token lama tidak berlaku lagi (401)", r.status_code == 200 and masuk("budi.teknisi", "baru-12345")[0].status_code == 401 and c.get("/api/machines", headers=Hb).status_code == 401)
cek("pengguna yang tidak ada (404)", c.patch("/api/admin/users/9999", headers=H["admin"], json={"full_name": "Xx"}).status_code == 404)

print("\n== 4. Penjagaan administrator")
admin_id = next(u["user_id"] for u in c.get("/api/admin/users", headers=H["admin"]).json() if u["username"] == "admin")
cek("tidak boleh menonaktifkan akun sendiri (409)", c.patch(f"/api/admin/users/{admin_id}", headers=H["admin"], json={"account_status": "nonaktif"}).status_code == 409)
cek("tidak boleh menurunkan satu-satunya admin aktif (409)", c.patch(f"/api/admin/users/{admin_id}", headers=H["admin"], json={"role": "viewer"}).status_code == 409)
r2 = c.post("/api/admin/users", headers=H["admin"], json={"username": "admin2", "password": "admin2-12345", "full_name": "Admin Kedua", "role": "admin"})
cek("setelah ada admin kedua, admin pertama boleh diturunkan (200)", r2.status_code == 201 and c.patch(f"/api/admin/users/{admin_id}", headers=H["supervisor"], json={"role": "viewer"}).status_code == 403
    and c.patch(f"/api/admin/users/{admin_id}", headers=masuk("admin2", "admin2-12345")[1], json={"role": "viewer"}).status_code == 200)
Hadm = masuk("admin2", "admin2-12345")[1]
c.patch(f"/api/admin/users/{admin_id}", headers=Hadm, json={"role": "admin"})   # kembalikan

print("\n== 5. Ubah izin peran")
rl = c.get("/api/admin/roles", headers=Hadm).json()
cek("daftar peran memuat 5 peran dan 30 izin valid", len(rl["peran"]) == 5 and len(rl["izin_valid"]) == 30)
cek("supervisor tidak boleh mengubah izin (403)", c.put("/api/admin/roles/viewer/permissions", headers=H["supervisor"], json={"permissions": ["machine.lihat"]}).status_code == 403)
cek("izin yang tidak dikenal ditolak (422)", c.put("/api/admin/roles/viewer/permissions", headers=Hadm, json={"permissions": ["machine.lihat", "dunia.kuasai"]}).status_code == 422)
cek("peran admin tidak boleh kehilangan admin.kelola (422)", c.put("/api/admin/roles/admin/permissions", headers=Hadm, json={"permissions": ["machine.lihat", "admin.lihat"]}).status_code == 422)
cek("peran yang tidak ada (422)", c.put("/api/admin/roles/hantu/permissions", headers=Hadm, json={"permissions": ["machine.lihat"]}).status_code == 422)
viewer_lama = sorted(izin["viewer"])
r = c.put("/api/admin/roles/viewer/permissions", headers=Hadm, json={"permissions": viewer_lama + ["prediction.buat"]})
cek("beri viewer izin prediction.buat (200)", r.status_code == 200)
rp = c.post(f"/api/machines/{cmm}/predict", headers=H["viewer"], json={})
cek("viewer langsung bisa menjalankan prediksi (201), tanpa login ulang", rp.status_code == 201)
c.put("/api/admin/roles/viewer/permissions", headers=Hadm, json={"permissions": viewer_lama})
cek("izin dicabut kembali: viewer ditolak lagi (403)", c.post(f"/api/machines/{cmm}/predict", headers=H["viewer"], json={}).status_code == 403)
c.put("/api/admin/roles/teknisi/permissions", headers=Hadm, json={"permissions": sorted(izin["teknisi"] - {"machine.lihat"})})
cek("izin machine.lihat dicabut dari teknisi: daftar mesin ditolak (403)", c.get("/api/machines", headers=H["teknisi"]).status_code == 403)
c.put("/api/admin/roles/teknisi/permissions", headers=Hadm, json={"permissions": sorted(izin["teknisi"])})
cek("izin dikembalikan: teknisi bisa lagi (200)", c.get("/api/machines", headers=H["teknisi"]).status_code == 200)
seed.main()
cek("menjalankan seed ulang tidak menimpa perubahan izin dari admin", sorted(c.get("/api/admin/roles", headers=Hadm).json()["peran"][4]["izin"]) == viewer_lama)

print("\n== 6. Label Simulasi")
r = c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={})
j = r.json()
cek("hasil prediksi memuat simulasi=true dan label berawalan SIMULASI", r.status_code == 201 and j["simulasi"] is True and j["label_simulasi"].startswith("SIMULASI"))
cek("detail mesin: prediksi terakhir ikut berlabel simulasi", c.get(f"/api/machines/{cmm}", headers=H["viewer"]).json()["prediksi_terakhir"]["simulasi"] is True)
cek("riwayat prediksi dan detail prediksi berlabel simulasi", all(x["simulasi"] for x in c.get(f"/api/machines/{cmm}/predictions", headers=H["viewer"]).json())
    and c.get(f"/api/predictions/{j['prediction_id']}", headers=H["viewer"]).json()["label_simulasi"] is not None)
con = sqlite3.connect(os.environ["BACKEND_DB"])
cek("database menyimpan is_simulated=1 dan input_source=dataset", con.execute("SELECT is_simulated, input_source FROM prediction_results WHERE prediction_id=?", (j["prediction_id"],)).fetchone() == (1, "dataset"))
inf = c.get("/api/system/info", headers=H["viewer"]).json()
cek("info sistem: label simulasi dan model berpenanda simulasi", inf["label_simulasi"].startswith("SIMULASI") and all(m.get("simulasi") for m in inf["model"] if m.get("model_name")), f"{len(inf['model'])} model")

print("\n== 7. Log audit")
a = c.get("/api/admin/audit-log", headers=Hadm, params={"limit": 500}).json()
aksi = {x["action"] for x in a["items"]}
cek("log memuat login, login_gagal, tambah_pengguna, ubah_pengguna, ubah_izin_peran, jalankan_prediksi",
    {"login", "tambah_pengguna", "ubah_pengguna", "ubah_izin_peran", "jalankan_prediksi"} <= aksi, ", ".join(sorted(aksi)))
c.post("/api/auth/login", data={"username": "penyusup", "password": "salah-banget"})
g = c.get("/api/admin/audit-log", headers=Hadm, params={"aksi": "login_gagal"}).json()
cek("login gagal tercatat beserta username yang dicoba", g["total"] >= 1 and g["items"][0]["username"] == "penyusup")
cek("saring menurut username dan modul", all(x["username"] == "admin2" for x in c.get("/api/admin/audit-log", headers=Hadm, params={"username": "admin2"}).json()["items"])
    and all(x["module"] == "admin" for x in c.get("/api/admin/audit-log", headers=Hadm, params={"modul": "admin"}).json()["items"]))
p1 = c.get("/api/admin/audit-log", headers=Hadm, params={"limit": 3, "offset": 0}).json(); p2 = c.get("/api/admin/audit-log", headers=Hadm, params={"limit": 3, "offset": 3}).json()
cek("halaman log (limit dan offset) tidak tumpang tindih", len(p1["items"]) == 3 and not ({x["log_id"] for x in p1["items"]} & {x["log_id"] for x in p2["items"]}))
cek("saring rentang waktu: masa depan kosong", c.get("/api/admin/audit-log", headers=Hadm, params={"dari": "2999-01-01T00:00:00"}).json()["total"] == 0)
teks = json.dumps(a["items"]) + json.dumps(c.get("/api/admin/audit-log", headers=Hadm, params={"limit": 500}).json())
cek("kata sandi tidak pernah muncul di log", not any(k in teks for k in ("rahasia123", "baru-12345", "admin2-12345", "admin123")))
ub = next(x for x in a["items"] if x["action"] == "ubah_izin_peran")
cek("log perubahan izin mencatat apa yang ditambah dan dicabut", "ditambah" in ub["detail"] and "dicabut" in ub["detail"])
cek("planner tidak boleh membuka log audit (403)", c.get("/api/admin/audit-log", headers=H["planner"]).status_code == 403)

print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
