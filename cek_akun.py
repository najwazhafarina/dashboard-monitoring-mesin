"""Uji pengajuan akun dan login dengan email atau username. Memakai database sementara (tidak menyentuh backend.db).
Pemakaian dari folder magang_ahm:  python cek_akun.py"""
import os, sqlite3, tempfile
tmp = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(tmp, "uji.db")
from fastapi.testclient import TestClient
from backend import seed
from backend.main import app

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

def masuk(u, p):
    r = c.post("/api/auth/login", data={"username": u, "password": p})
    return r, {"Authorization": "Bearer " + r.json().get("access_token", "")}

DATA = {"full_name": "Budi Santoso", "email": "Budi.Santoso@AHM.test", "department": "Maintenance", "job_title": "Technician", "requested_role": "supervisor", "password": "rahasia-123"}
_, Hadm = masuk("admin", "admin123")
_, Hviewer = masuk("viewer", "viewer123")

print("\n== 1. Login dengan email atau username")
cek("login dengan username tetap bisa", masuk("admin", "admin123")[0].status_code == 200)
cek("login dengan email akun contoh bisa", masuk("admin@sigap.local", "admin123")[0].status_code == 200)
cek("email tidak peka huruf besar/kecil", masuk("ADMIN@Sigap.Local", "admin123")[0].status_code == 200)
r = masuk("admin@sigap.local", "admin123")[0].json()
cek("respons login memuat nama lengkap dan role dari akun", r["full_name"] == "Administrator" and r["role"] == "admin")
cek("kata sandi salah ditolak (401)", masuk("admin@sigap.local", "salah")[0].status_code == 401)

print("\n== 2. Mengajukan akun")
r = c.post("/api/auth/register-request", json=DATA)
cek("pengajuan valid diterima (201) berstatus pending", r.status_code == 201 and r.json()["status"] == "pending", r.text[:80])
rid = r.json().get("request_id")
cek("pengajuan dengan email yang sama (beda huruf) saat masih pending ditolak (409)", c.post("/api/auth/register-request", json={**DATA, "email": "budi.santoso@ahm.test"}).status_code == 409)
cek("email akun yang sudah terdaftar ditolak (409)", c.post("/api/auth/register-request", json={**DATA, "email": "admin@sigap.local"}).status_code == 409)
cek("role tidak dikenal ditolak (422)", c.post("/api/auth/register-request", json={**DATA, "email": "x@ahm.test", "requested_role": "bos"}).status_code == 422)
cek("password kurang dari 8 karakter ditolak (422)", c.post("/api/auth/register-request", json={**DATA, "email": "x@ahm.test", "password": "pendek"}).status_code == 422)
cek("email tidak valid ditolak (422)", c.post("/api/auth/register-request", json={**DATA, "email": "bukan-email"}).status_code == 422)
con = sqlite3.connect(os.environ["BACKEND_DB"])
h = con.execute("SELECT password_hash FROM account_requests WHERE request_id=?", (rid,)).fetchone()[0]
cek("kata sandi di pengajuan tersimpan sebagai hash, bukan teks asli", "rahasia-123" not in h and len(h) > 30)

print("\n== 3. Login saat belum disetujui")
r = masuk("budi.santoso@ahm.test", "rahasia-123")[0]
cek("pending + kata sandi benar: 403 dengan pesan menunggu persetujuan", r.status_code == 403 and "menunggu" in r.json()["detail"].lower(), r.text[:90])
cek("pending + kata sandi salah: tetap 401 (status tidak bocor)", masuk("budi.santoso@ahm.test", "salah-salah")[0].status_code == 401)
cek("email yang tidak pernah mengajuan: 401", masuk("tidak.ada@ahm.test", "rahasia-123")[0].status_code == 401)

print("\n== 4. Sisi Administrator")
cek("tanpa login: daftar pengajuan 401", c.get("/api/admin/account-requests").status_code == 401)
cek("viewer tidak boleh melihat daftar pengajuan (403)", c.get("/api/admin/account-requests", headers=Hviewer).status_code == 403)
cek("viewer tidak boleh menyetujui (403)", c.post(f"/api/admin/account-requests/{rid}/approve", headers=Hviewer).status_code == 403)
d = c.get("/api/admin/account-requests", headers=Hadm).json()
cek("admin melihat 1 pending dan hash kata sandi tidak ikut terkirim", d["pending"] == 1 and "password_hash" not in d["items"][0], str(list(d["items"][0])[:5]))
cek("data pengajuan memuat role diajukan beserta nama tampilnya", d["items"][0]["requested_role"] == "supervisor" and d["items"][0]["requested_role_tampil"] == "Supervisor")
cek("pengajuan tidak ada: 404", c.post("/api/admin/account-requests/9999/approve", headers=Hadm).status_code == 404)

print("\n== 5. Setujui dengan role diubah")
r = c.post(f"/api/admin/account-requests/{rid}/approve", headers=Hadm, json={"role": "teknisi"})
cek("admin menyetujui dengan role teknisi (bukan supervisor yang diajukan)", r.status_code == 200 and r.json()["role"] == "teknisi" and r.json()["role_diubah"] is True, r.text[:120])
uname = r.json().get("username")
cek("username dibuat dari bagian depan email", uname == "budi.santoso", str(uname))
r1, r2 = masuk("budi.santoso@ahm.test", "rahasia-123")[0], masuk(uname, "rahasia-123")[0]
cek("setelah disetujui bisa login dengan email dan dengan username", r1.status_code == 200 and r2.status_code == 200)
cek("role akun mengikuti keputusan admin (teknisi), bukan yang diajukan", r1.json()["role"] == "teknisi" and r1.json()["full_name"] == "Budi Santoso")
cek("setujui ulang pengajuan yang sama ditolak (409)", c.post(f"/api/admin/account-requests/{rid}/approve", headers=Hadm).status_code == 409)
u = next(x for x in c.get("/api/admin/users", headers=Hadm).json() if x["username"] == uname)
cek("daftar pengguna menampilkan email, departemen, jabatan", u["email"] == "budi.santoso@ahm.test" and u["department"] == "Maintenance" and u["job_title"] == "Technician")

print("\n== 6. Tolak dan ajukan ulang")
r = c.post("/api/auth/register-request", json={**DATA, "email": "andi@ahm.test", "full_name": "Andi Pratama", "password": "andi-pass-1"})
rid2 = r.json()["request_id"]
cek("menolak tanpa alasan ditolak (422)", c.post(f"/api/admin/account-requests/{rid2}/reject", headers=Hadm, json={"reason": ""}).status_code == 422)
cek("admin menolak dengan alasan", c.post(f"/api/admin/account-requests/{rid2}/reject", headers=Hadm, json={"reason": "Jabatan tidak sesuai"}).status_code == 200)
r = masuk("andi@ahm.test", "andi-pass-1")[0]
cek("login pemohon ditolak: 403 memuat alasan penolakan", r.status_code == 403 and "Jabatan tidak sesuai" in r.json()["detail"], r.text[:100])
cek("pemohon yang ditolak boleh mengajukan ulang (201)", c.post("/api/auth/register-request", json={**DATA, "email": "andi@ahm.test", "password": "andi-pass-2"}).status_code == 201)
cek("filter status: daftar rejected hanya berisi yang ditolak", {x["status"] for x in c.get("/api/admin/account-requests", headers=Hadm, params={"status": "rejected"}).json()["items"]} == {"rejected"})

print("\n== 7. Log audit dan CORS")
aksi = {x["action"] for x in c.get("/api/admin/audit-log", headers=Hadm, params={"limit": 200}).json()["items"]}
cek("log audit mencatat ajukan_akun, setujui_akun, tolak_akun, login_ditolak_pengajuan", {"ajukan_akun", "setujui_akun", "tolak_akun", "login_ditolak_pengajuan"} <= aksi, ", ".join(sorted(aksi)))
r = c.options("/api/auth/register-request", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
cek("CORS: asal Vite (localhost:5173) diizinkan memanggil endpoint pengajuan", r.headers.get("access-control-allow-origin") == "http://localhost:5173", str(r.headers.get("access-control-allow-origin")))

print(f"\n{sum(hasil)}/{len(hasil)} cek lolos")
raise SystemExit(0 if all(hasil) else 1)
