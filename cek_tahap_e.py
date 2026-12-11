"""Uji Tahap E: downtime, biaya, basis pengetahuan, shift, laporan dan ekspor, serta administrasi sistem. Memakai database sementara.
Pemakaian dari folder magang_ahm:  python cek_tahap_e.py"""
import csv, io, os, tempfile
from datetime import datetime, timedelta, timezone
TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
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
def waktu(**k):
    return (sekarang + timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%SZ")
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]

print("\n== 1. Downtime")
r = c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=-5), "ended_at": waktu(hours=-3), "category": "kerusakan", "reason": "Probe macet"})
D1 = r.json().get("downtime_id")
cek("catat downtime selesai (201)", r.status_code == 201 and r.json()["status"] == "selesai")
cek("viewer tidak boleh mencatat (403)", c.post("/api/downtime", headers=H["viewer"], json={"machine_id": cmm, "started_at": waktu(hours=-1), "category": "lain", "reason": "uji"}).status_code == 403)
cek("selesai sebelum mulai ditolak (422)", c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=-1), "ended_at": waktu(hours=-2), "category": "lain", "reason": "uji"}).status_code == 422)
cek("mulai di masa depan ditolak (422)", c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=5), "category": "lain", "reason": "uji"}).status_code == 422)
cek("kategori tidak valid ditolak (422)", c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=-1), "category": "xx", "reason": "uji"}).status_code == 422)
cek("mesin tidak ada (404)", c.post("/api/downtime", headers=H["planner"], json={"machine_id": 9999, "started_at": waktu(hours=-1), "category": "lain", "reason": "uji"}).status_code == 404)
r = c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=-2), "category": "menunggu_suku_cadang", "reason": "Tunggu bearing"})
D2 = r.json().get("downtime_id")
cek("downtime berjalan (tanpa ended_at)", r.status_code == 201 and r.json()["status"] == "berjalan")
cek("downtime berjalan kedua di mesin sama ditolak (409)", c.post("/api/downtime", headers=H["planner"], json={"machine_id": cmm, "started_at": waktu(hours=-1), "category": "lain", "reason": "uji"}).status_code == 409)
cek("mesin lain boleh punya downtime berjalan sendiri", c.post("/api/downtime", headers=H["planner"], json={"machine_id": con, "started_at": waktu(hours=-1), "category": "kalibrasi", "reason": "Kalibrasi"}).status_code == 201)
dl = c.get("/api/downtime?status=berjalan", headers=H["viewer"]).json()
cek("daftar: filter berjalan = 2", dl["total"] == 2 and all(x["status"] == "berjalan" for x in dl["items"]))
cek("durasi downtime selesai = 2 jam", next(x for x in c.get("/api/downtime?status=selesai", headers=H["viewer"]).json()["items"] if x["downtime_id"] == D1)["durasi_jam"] == 2.0)
cek("tutup downtime: durasi sekitar 2 jam", abs(c.post(f"/api/downtime/{D2}/close", headers=H["planner"], json={}).json()["durasi_jam"] - 2.0) < 0.1)
cek("tutup ulang ditolak (409)", c.post(f"/api/downtime/{D2}/close", headers=H["planner"], json={}).status_code == 409)
cek("ubah alasan downtime", c.patch(f"/api/downtime/{D1}", headers=H["planner"], json={"reason": "Probe macet, diganti"}).status_code == 200)
cek("ubah tanpa field ditolak (422)", c.patch(f"/api/downtime/{D1}", headers=H["planner"], json={}).status_code == 422)
sm = c.get("/api/downtime/summary", headers=H["viewer"]).json()
cek("ringkasan: 3 kejadian, CMM1 2 kejadian ~4 jam", sm["jumlah_kejadian"] == 3 and sm["per_mesin"]["CMM1"]["jumlah"] == 2 and abs(sm["per_mesin"]["CMM1"]["total_jam"] - 4.0) < 0.1, sm["per_mesin"].get("CMM1"))

print("\n== 2. Biaya dan kinerja")
kin0 = c.get("/api/maintenance/performance", headers=H["supervisor"]).json()
cek("kinerja: downtime kini tersedia", kin0["downtime"]["tersedia"] and kin0["downtime"]["jumlah_kejadian"] == 3, kin0["downtime"])
cek("kinerja: biaya belum ada = tersedia false", kin0["biaya"]["tersedia"] is False)
P = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "korektif", "description": "Ganti probe"}).json()["maintenance_id"]
P2 = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": con, "maintenance_type": "preventif", "description": "Cek rutin"}).json()["maintenance_id"]
cek("downtime dikaitkan ke pemeliharaan mesin yang sama", c.patch(f"/api/downtime/{D1}", headers=H["planner"], json={"maintenance_id": P}).status_code == 200)
cek("downtime dikaitkan ke pemeliharaan mesin lain ditolak (422)", c.patch(f"/api/downtime/{D1}", headers=H["planner"], json={"maintenance_id": P2}).status_code == 422)
cek("catat biaya (201)", c.post(f"/api/maintenance/{P}/costs", headers=H["planner"], json={"category": "suku_cadang", "amount": 1500000, "description": "Probe"}).status_code == 201)
cek("catat biaya kedua", c.post(f"/api/maintenance/{P}/costs", headers=H["planner"], json={"category": "tenaga_kerja", "amount": 500000.5}).status_code == 201)
cek("biaya 0 ditolak (422)", c.post(f"/api/maintenance/{P}/costs", headers=H["planner"], json={"category": "lain", "amount": 0}).status_code == 422)
cek("biaya negatif ditolak (422)", c.post(f"/api/maintenance/{P}/costs", headers=H["planner"], json={"category": "lain", "amount": -5}).status_code == 422)
cek("viewer tidak boleh mencatat biaya (403)", c.post(f"/api/maintenance/{P}/costs", headers=H["viewer"], json={"category": "lain", "amount": 10}).status_code == 403)
cek("teknisi tidak boleh melihat biaya (403, tanpa report.lihat)", c.get(f"/api/maintenance/{P}/costs", headers=H["teknisi"]).status_code == 403)
b = c.get(f"/api/maintenance/{P}/costs", headers=H["supervisor"]).json()
cek("total biaya 2.000.000,5 IDR", b["mata_uang"] == "IDR" and b["total"] == 2000000.5 and b["per_kategori"]["suku_cadang"] == 1500000, b["total"])
kin1 = c.get("/api/maintenance/performance", headers=H["supervisor"]).json()
cek("kinerja: biaya tersedia dan sama", kin1["biaya"]["tersedia"] and kin1["biaya"]["total"] == 2000000.5, kin1["biaya"])
cek("kinerja per mesin CONTOUR1: biaya tidak tersedia", c.get(f"/api/maintenance/performance?machine_id={con}", headers=H["supervisor"]).json()["biaya"]["tersedia"] is False)
c.post(f"/api/maintenance/{P2}/cancel", headers=H["supervisor"], json={"notes": "uji"})
cek("pekerjaan batal tidak bisa diberi biaya (409)", c.post(f"/api/maintenance/{P2}/costs", headers=H["planner"], json={"category": "lain", "amount": 10}).status_code == 409)
cek("pemeliharaan tidak ada (404)", c.post("/api/maintenance/9999/costs", headers=H["planner"], json={"category": "lain", "amount": 10}).status_code == 404)

print("\n== 3. Basis pengetahuan")
a = c.post("/api/knowledge", headers=H["teknisi"], json={"title": "Probe tidak terdeteksi", "category": "troubleshooting", "machine_type": "CMM", "symptoms": "Probe tidak membaca", "cause": "Kabel longgar", "solution": "Kencangkan konektor"})
A1 = a.json().get("article_id")
cek("teknisi menulis artikel: draf (201)", a.status_code == 201 and a.json()["status"] == "draft")
cek("viewer tidak melihat draf (daftar kosong)", c.get("/api/knowledge", headers=H["viewer"]).json() == [])
cek("viewer tidak bisa baca draf (404)", c.get(f"/api/knowledge/{A1}", headers=H["viewer"]).status_code == 404)
cek("penulis melihat drafnya sendiri", len(c.get("/api/knowledge", headers=H["teknisi"]).json()) == 1)
cek("supervisor melihat semua", len(c.get("/api/knowledge", headers=H["supervisor"]).json()) == 1)
cek("penulis mengubah drafnya", c.patch(f"/api/knowledge/{A1}", headers=H["teknisi"], json={"cause": "Kabel longgar atau putus"}).status_code == 200)
cek("teknisi tidak bisa menerbitkan (403)", c.post(f"/api/knowledge/{A1}/publish", headers=H["teknisi"]).status_code == 403)
A2 = c.post("/api/knowledge", headers=H["teknisi"], json={"title": "Tanpa solusi", "category": "gejala"}).json()["article_id"]
cek("terbit tanpa solusi ditolak (422)", c.post(f"/api/knowledge/{A2}/publish", headers=H["supervisor"]).status_code == 422)
cek("supervisor menerbitkan", c.post(f"/api/knowledge/{A1}/publish", headers=H["supervisor"]).json()["status"] == "terbit")
cek("terbit ulang ditolak (409)", c.post(f"/api/knowledge/{A1}/publish", headers=H["supervisor"]).status_code == 409)
cek("viewer kini melihat artikel terbit saja (1)", len(c.get("/api/knowledge", headers=H["viewer"]).json()) == 1)
cek("pencarian kata 'kabel' menemukan", len(c.get("/api/knowledge?q=kabel", headers=H["viewer"]).json()) == 1)
cek("pencarian kata tak ada = kosong", c.get("/api/knowledge?q=zzzz", headers=H["viewer"]).json() == [])
cek("filter tipe Contour: artikel CMM tidak muncul", c.get("/api/knowledge?machine_type=Contour", headers=H["viewer"]).json() == [])
cek("penulis tidak bisa ubah artikel terbit (403)", c.patch(f"/api/knowledge/{A1}", headers=H["teknisi"], json={"title": "Judul baru"}).status_code == 403)
cek("planner mengubah artikel terbit: kembali ke draf", c.patch(f"/api/knowledge/{A1}", headers=H["planner"], json={"title": "Probe tidak terdeteksi (rev)"}).json()["status"] == "draft")
c.post(f"/api/knowledge/{A1}/publish", headers=H["supervisor"])
cek("arsipkan", c.post(f"/api/knowledge/{A1}/archive", headers=H["supervisor"]).json()["status"] == "diarsipkan")
cek("arsip tidak tampil ke viewer", c.get("/api/knowledge", headers=H["viewer"]).json() == [])

print("\n== 4. Shift dan ketersediaan")
cek("shift: planner boleh membuat (201)", (s1 := c.post("/api/shifts", headers=H["planner"], json={"name": "Pagi", "start_time": "07:00", "end_time": "15:00"})).status_code == 201)
S1 = s1.json()["shift_id"]
S2 = c.post("/api/shifts", headers=H["planner"], json={"name": "Siang", "start_time": "15:00", "end_time": "23:00"}).json()["shift_id"]
cek("nama shift kembar ditolak (409)", c.post("/api/shifts", headers=H["planner"], json={"name": "Pagi", "start_time": "07:00", "end_time": "15:00"}).status_code == 409)
cek("jam tidak valid ditolak (422)", c.post("/api/shifts", headers=H["planner"], json={"name": "X", "start_time": "25:00", "end_time": "15:00"}).status_code == 422)
cek("viewer tidak boleh membuat shift (403)", c.post("/api/shifts", headers=H["viewer"], json={"name": "Y", "start_time": "07:00", "end_time": "15:00"}).status_code == 403)
cek("daftar shift = 2", len(c.get("/api/shifts", headers=H["viewer"]).json()) == 2)
tek = c.get("/api/technicians", headers=H["supervisor"]).json()[0]["user_id"]
hari = (sekarang + timedelta(days=1)).strftime("%Y-%m-%d")
cek("tempatkan teknisi", c.post("/api/shifts/assignments", headers=H["planner"], json={"user_id": tek, "work_date": hari, "shift_id": S1}).status_code == 201)
cek("tempatkan lagi di tanggal sama = mengganti", c.post("/api/shifts/assignments", headers=H["planner"], json={"user_id": tek, "work_date": hari, "shift_id": S2}).status_code == 201)
jd = c.get(f"/api/shifts/schedule?dari={hari}&sampai={hari}", headers=H["viewer"]).json()
cek("jadwal: satu personel, shift Siang", len(jd["hari"]) == 1 and len(jd["hari"][0]["personel"]) == 1 and jd["hari"][0]["personel"][0]["shift"] == "Siang")
cek("bukan teknisi ditolak (422)", c.post("/api/shifts/assignments", headers=H["planner"], json={"user_id": c.get("/api/auth/me", headers=H["viewer"]).json()["user_id"], "work_date": hari, "shift_id": S1}).status_code == 422)
cek("tanggal salah ditolak (422)", c.post("/api/shifts/assignments", headers=H["planner"], json={"user_id": tek, "work_date": "2026-13-45", "shift_id": S1}).status_code == 422)
cek("shift tidak ada (404)", c.post("/api/shifts/assignments", headers=H["planner"], json={"user_id": tek, "work_date": hari, "shift_id": 999}).status_code == 404)
cek("rentang jadwal terbalik ditolak (422)", c.get("/api/shifts/schedule?dari=2026-12-10&sampai=2026-12-01", headers=H["viewer"]).status_code == 422)
cek("rentang >62 hari ditolak (422)", c.get("/api/shifts/schedule?dari=2026-01-01&sampai=2026-12-01", headers=H["viewer"]).status_code == 422)
av = c.get(f"/api/technicians/availability?tanggal={hari}", headers=H["planner"]).json()
cek("ketersediaan: teknisi bertugas shift Siang", any(t["user_id"] == tek and t["bertugas"] and t["shift"]["name"] == "Siang" for t in av["teknisi"]))
cek("ketersediaan hari lain: tidak bertugas", all(not t["bertugas"] for t in c.get("/api/technicians/availability?tanggal=2030-01-01", headers=H["planner"]).json()["teknisi"]))
cek("viewer tidak boleh melihat ketersediaan (403)", c.get("/api/technicians/availability", headers=H["viewer"]).status_code == 403)
asg = jd["hari"][0]["personel"][0]["assignment_id"]
cek("hapus penempatan", c.delete(f"/api/shifts/assignments/{asg}", headers=H["planner"]).status_code == 200)
cek("hapus lagi (404)", c.delete(f"/api/shifts/assignments/{asg}", headers=H["planner"]).status_code == 404)

print("\n== 5. Laporan dan ekspor")
cek("daftar jenis laporan", len(c.get("/api/reports", headers=H["viewer"]).json()["jenis"]) == 9)
cek("jenis tidak dikenal (404)", c.get("/api/reports/ngawur", headers=H["viewer"]).status_code == 404)
for j in ("mesin", "kondisi", "kualitas", "prediksi", "alert", "pemeliharaan", "downtime", "kinerja", "suku_cadang"):
    r = c.get(f"/api/reports/{j}", headers=H["supervisor"])
    cek(f"laporan json {j}", r.status_code == 200 and "label" in r.json() and r.json()["jumlah_baris"] == len(r.json()["baris"]), r.json().get("jumlah_baris"))
N_MESIN = len(c.get("/api/machines", headers=H["viewer"]).json())   # jumlah mesin terdaftar (2 asli + 2 simulasi turunan bila tambah_mesin_simulasi.py sudah dijalankan)
cek("laporan mesin: satu baris per mesin terdaftar", c.get("/api/reports/mesin", headers=H["viewer"]).json()["jumlah_baris"] == N_MESIN)
cek("laporan downtime 3 baris", c.get("/api/reports/downtime", headers=H["supervisor"]).json()["jumlah_baris"] == 3)
cek("laporan downtime per mesin CONTOUR1 = 1", c.get(f"/api/reports/downtime?machine_id={con}", headers=H["supervisor"]).json()["jumlah_baris"] == 1)
cek("pilih kolom", c.get("/api/reports/downtime?kolom=machine_code,durasi_jam", headers=H["supervisor"]).json()["kolom"] == ["machine_code", "durasi_jam"])
cek("kolom tidak dikenal ditolak (422)", c.get("/api/reports/downtime?kolom=rahasia", headers=H["supervisor"]).status_code == 422)
cek("tanggal salah ditolak (422)", c.get("/api/reports/downtime?dari=bukan-tanggal", headers=H["supervisor"]).status_code == 422)
cek("mesin tidak ada (404)", c.get("/api/reports/downtime?machine_id=9999", headers=H["supervisor"]).status_code == 404)
cek("viewer boleh melihat laporan json (200) tapi tidak mengunduh (403)", c.get("/api/reports/downtime", headers=H["viewer"]).status_code == 200 and c.get("/api/reports/downtime?format=csv", headers=H["viewer"]).status_code == 403)
cek("teknisi tanpa report.lihat ditolak (403)", c.get("/api/reports/downtime", headers=H["teknisi"]).status_code == 403)
rp = c.get("/api/reports/pemeliharaan", headers=H["supervisor"]).json()["baris"]
cek("laporan pemeliharaan memuat biaya_idr 2000000.5", any(x["biaya_idr"] == 2000000.5 for x in rp))
kj = {x["indikator"]: x for x in c.get("/api/reports/kinerja", headers=H["supervisor"]).json()["baris"]}
cek("laporan kinerja: total_biaya dan total_downtime terisi", kj["total_biaya"]["nilai"] == 2000000.5 and kj["total_downtime"]["nilai"] is not None)
r = c.get("/api/reports/downtime?format=csv", headers=H["supervisor"])
baris = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
cek("csv: 200, header + 3 baris, nama berkas", r.status_code == 200 and len(baris) == 4 and "attachment" in r.headers["content-disposition"] and baris[0][0] == "downtime_id", len(baris))
cek("csv: teknisi ditolak (403)", c.get("/api/reports/downtime?format=csv", headers=H["teknisi"]).status_code == 403)
try:
    import openpyxl, reportlab
    x = c.get("/api/reports/downtime?format=xlsx", headers=H["supervisor"])
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    cek("xlsx: dapat dibuka, 4 baris", x.status_code == 200 and wb.active.max_row == 4, wb.active.max_row)
    pdf = c.get("/api/reports/downtime?format=pdf", headers=H["supervisor"])
    cek("pdf: diawali %PDF", pdf.status_code == 200 and pdf.content[:4] == b"%PDF")
except ImportError:
    cek("xlsx tanpa paket: 501 dengan petunjuk", c.get("/api/reports/downtime?format=xlsx", headers=H["supervisor"]).status_code == 501)
kosong = c.get("/api/reports/kualitas", headers=H["supervisor"]).json()["jumlah_baris"] == 0
cek("ekspor tanpa data ditolak (404), berkas tidak dibuat", (not kosong) or c.get("/api/reports/kualitas?format=csv", headers=H["supervisor"]).status_code == 404, f"kualitas kosong={kosong}")
aud = c.get("/api/admin/audit-log?aksi=ekspor_laporan", headers=H["admin"]).json()
cek("ekspor tercatat di audit log", (aud["total"] if isinstance(aud, dict) else len(aud)) >= 1)

print("\n== 6. Administrasi sistem")
h = c.get("/api/system/health", headers=H["admin"]).json()
cek("kesehatan: database aplikasi ok, ada jumlah baris", h["komponen"]["database_aplikasi"]["ok"] and h["jumlah_baris"]["downtime_events"] == 3, h["status"])
cek("kesehatan: planner ditolak (403)", c.get("/api/system/health", headers=H["planner"]).status_code == 403)
ig = c.get("/api/system/ingestion", headers=H["admin"]).json()
cek("ingestion: satu entri per mesin terdaftar dan ringkasan", len(ig["mesin"]) == N_MESIN and sum(ig["ringkasan"].values()) == N_MESIN)
dq = c.get("/api/system/data-quality", headers=H["admin"]).json()
cek("kualitas data: mesin tanpa sinyal = tersedia false (tanpa bagi nol)", all(m["persen_valid"]["tersedia"] is False for m in dq["mesin"] if m["jumlah_sinyal"] == 0))
cek("cadangan: supervisor ditolak (403)", c.post("/api/system/backups", headers=H["supervisor"]).status_code == 403)
bk = c.post("/api/system/backups", headers=H["admin"])
cek("cadangan: admin membuat (201)", bk.status_code == 201 and bk.json()["nama"].startswith("backend-"), bk.json())
lst = c.get("/api/system/backups", headers=H["admin"]).json()
cek("daftar cadangan = 1 dan berkas ada", lst["jumlah"] == 1 and os.path.exists(os.path.join(TMP, "backups", lst["items"][0]["nama"])))
import sqlite3
con2 = sqlite3.connect(os.path.join(TMP, "backups", lst["items"][0]["nama"]))
cek("cadangan dapat dibuka dan berisi data downtime", con2.execute("SELECT COUNT(*) FROM downtime_events").fetchone()[0] == 3)
con2.close()

print("\n== 7. Dokumentasi")
paths = c.get("/openapi.json").json()["paths"]
cek("endpoint Tahap E ada di OpenAPI", all(p in paths for p in ("/api/downtime", "/api/knowledge", "/api/shifts", "/api/reports/{jenis}", "/api/system/health", "/api/system/backups")))
cek("rute lama tidak tertangkap: /api/maintenance/performance tetap jalan", c.get("/api/maintenance/performance", headers=H["supervisor"]).status_code == 200)

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)