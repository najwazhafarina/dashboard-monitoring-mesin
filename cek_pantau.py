"""Uji Tahap B: manajemen mesin, pemantauan, kualitas pengukuran, dan overview. Memakai database sementara (tidak menyentuh backend.db).
Pemakaian dari folder magang_ahm:  python cek_pantau.py"""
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

H = {r: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"]} for r in ("admin", "supervisor", "planner", "teknisi", "viewer")}
sekarang = datetime.now(timezone.utc).replace(microsecond=0)
def T(**k):
    return (sekarang - timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%SZ")
def kirim(mid, daftar):
    """daftar: (waktu, sinyal, angka|None, teks|None, unit)"""
    return c.post(f"/api/machines/{mid}/signals", headers=H["admin"], json={"signals": [
        {"recorded_at": w, "signal_name": s, "value_num": n, "value_text": t, "unit": u} for w, s, n, t, u in daftar]})

mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]

print("\n== 1. Manajemen mesin")
daftar = c.get("/api/machines", headers=H["viewer"]).json()
cek("daftar mesin memuat ringkasan kondisi dan kesegaran data", all("kondisi" in m and "kesegaran_data" in m and "peringatan_terbuka" in m for m in daftar), f"{len(daftar)} mesin")
r = c.patch(f"/api/machines/{cmm}", headers=H["supervisor"], json={"location": "Lab Metrologi", "plant": "Sunter 1", "area": "QTD", "line": "Lab", "machine_status": "perawatan", "serial_number": "SN-001",
                                                                "specification": {"akurasi_um": 1.9, "catatan": "contoh"}, "configuration": {"terlambat_menit": 45}})
cek("supervisor mengubah lokasi, status, spesifikasi, dan konfigurasi (200)", r.status_code == 200 and {"location", "plant", "machine_status", "specification", "configuration"} <= set(r.json()["berubah"]), str(r.json()))
d = c.get(f"/api/machines/{cmm}", headers=H["viewer"]).json()
cek("detail mesin memuat identitas, lokasi, spesifikasi dan konfigurasi berlaku", d["plant"] == "Sunter 1" and d["specification"]["akurasi_um"] == 1.9 and d["konfigurasi_berlaku"]["terlambat_menit"] == 45 and d["konfigurasi_berlaku"]["hilang_menit"] == 1440)
r = c.patch(f"/api/machines/{cmm}", headers=H["supervisor"], json={"location": "Lab Metrologi"})
cek("mengirim nilai yang sama tidak mencatat perubahan baru", r.status_code == 200 and r.json()["berubah"] == [])
h = c.get(f"/api/machines/{cmm}/history", headers=H["viewer"]).json()
cek("riwayat mesin mencatat perubahan lengkap dengan siapa dan nilai lama", h["total"] >= 5 and any(x["field"] == "machine_status" and x["new_value"] == "perawatan" and x["username"] == "supervisor" for x in h["items"]))
cek("status siklus hidup yang tidak dikenal ditolak (422)", c.patch(f"/api/machines/{cmm}", headers=H["admin"], json={"machine_status": "rusak-berat"}).status_code == 422)
cek("konfigurasi dengan kunci asing atau nilai negatif ditolak (422)", c.patch(f"/api/machines/{cmm}", headers=H["admin"], json={"configuration": {"ngawur": 1}}).status_code == 422
    and c.patch(f"/api/machines/{cmm}", headers=H["admin"], json={"configuration": {"hilang_menit": -5}}).status_code == 422)
cek("viewer tidak boleh mengubah mesin (403)", c.patch(f"/api/machines/{cmm}", headers=H["viewer"], json={"location": "x"}).status_code == 403)
cek("mesin yang tidak ada (404)", c.patch("/api/machines/9999", headers=H["admin"], json={"location": "x"}).status_code == 404 and c.get("/api/machines/9999/history", headers=H["viewer"]).status_code == 404)
r = c.post("/api/machines", headers=H["admin"], json={"machine_code": "Z1", "machine_name": "Mesin Uji", "machine_type": "CMM", "machine_status": "commissioning", "plant": "Sunter 2"})
z = r.json()["machine_id"]
cek("tambah mesin berstatus commissioning (201) dan riwayat 'dibuat' tercatat", r.status_code == 201 and c.get(f"/api/machines/{z}/history", headers=H["admin"]).json()["items"][-1]["field"] == "dibuat")
cek("log audit mencatat perubahan mesin", any(x["action"] == "ubah_mesin" for x in c.get("/api/admin/audit-log", headers=H["admin"], params={"modul": "machine"}).json()["items"]))
cek("kembalikan status mesin ke aktif", c.patch(f"/api/machines/{cmm}", headers=H["admin"], json={"machine_status": "aktif"}).status_code == 200)

print("\n== 2. Pemantauan tanpa data")
m0 = c.get(f"/api/machines/{cmm}/monitoring", headers=H["viewer"]).json()
cek("tanpa sinyal: kesegaran tidak_tersedia dan semua nilai tersedia=false", m0["kesegaran"]["status"] == "tidak_tersedia" and m0["status_mesin"]["tersedia"] is False and m0["posisi"] == [] and m0["temperatur"] == [])
cek("tanpa sinyal: label simulasi tetap ada", m0["label_simulasi"].startswith("SIMULASI"))
q0 = c.get(f"/api/machines/{cmm}/quality", headers=H["viewer"]).json()
cek("tanpa data kualitas: tersedia=false dan quality_rate N/A", q0["tersedia"] is False and q0["quality_rate"] == "N/A")
cek("tren tanpa data: tersedia=false", c.get(f"/api/machines/{cmm}/quality/trend", headers=H["viewer"]).json()["tersedia"] is False)
ov0 = c.get("/api/overview", headers=H["viewer"]).json()
cek("overview tanpa data: ketersediaan tersedia=false dengan alasan, kondisi mesin tidak_tersedia", ov0["ketersediaan_mesin"]["tersedia"] is False and ov0["ringkasan_mesin"]["tidak_tersedia"] == ov0["ringkasan_mesin"]["jumlah_mesin"])

print("\n== 3. Pemantauan dengan data (CMM1)")
sinyal = [(T(minutes=60), "execution", None, "ACTIVE", ""), (T(minutes=40), "execution", None, "STOPPED", ""), (T(minutes=30), "execution", None, "UNAVAILABLE", ""),
          (T(minutes=20), "execution", None, "ACTIVE", ""), (T(minutes=5), "execution", None, "ACTIVE", ""),
          (T(minutes=5), "controller_mode", None, "AUTOMATIC", ""), (T(minutes=5), "path_position", 12.5, None, "mm"),
          (T(minutes=5), "room_temp_c", 0.0, None, "C"), (T(minutes=5), "vibration_rms", 0.42, None, "satuan relatif"),
          (T(minutes=40), "error_text", None, "FATAL ERROR", ""), (T(minutes=20), "error_text", None, "", "")]
for w in (T(hours=50), T(hours=25), T(minutes=5)):
    sinyal += [(w, "characteristics_all", 100, None, "hitungan"), (w, "characteristics_good", 95, None, "hitungan"), (w, "characteristics_bad", 5, None, "hitungan")]
cek("kirim sinyal CMM1 (201)", kirim(cmm, sinyal).status_code == 201)
m = c.get(f"/api/machines/{cmm}/monitoring", headers=H["viewer"]).json()
cek("kesegaran: data 5 menit lalu = segar (batas terlambat mesin ini 45 menit)", m["kesegaran"]["status"] == "segar" and m["kesegaran"]["batas_terlambat_menit"] == 45, str(m["kesegaran"]["umur_menit"]))
cek("status mesin ACTIVE dan mode AUTOMATIC", m["status_mesin"]["nilai"] == "ACTIVE" and m["mode_operasi"]["nilai"] == "AUTOMATIC")
cek("posisi tampil, hanya field valid", len(m["posisi"]) == 1 and m["posisi"][0]["nilai"] == 12.5)
cek("temperatur bernilai 0 dianggap placeholder: tidak ditampilkan dan dicatat di 'diabaikan'", m["temperatur"] == [] and len(m["diabaikan"]) == 1)
cek("sensor tambahan tampil dengan penanda simulasi", any(x["sinyal"] == "vibration_rms" and x["simulasi"] is True for x in m["sensor_tambahan"]))
tl = c.get(f"/api/machines/{cmm}/monitoring/timeline", headers=H["viewer"]).json()
st = [e for e in tl["event"] if e["jenis"] == "perubahan_status"]
cek("garis waktu: 3 perubahan status, terbaru di atas, UNAVAILABLE diabaikan", len(st) == 3 and st[0]["nilai"] == "ACTIVE" and st[0]["dari"] == "STOPPED" and st[-1]["dari"] is None, str([e["nilai"] for e in st]))
cek("garis waktu memuat pesan error FATAL ERROR", any(e["jenis"] == "pesan_error" and e["nilai"] == "FATAL ERROR" for e in tl["event"]))
rh = c.get(f"/api/machines/{cmm}/monitoring/history", headers=H["viewer"], params={"sinyal": "execution", "limit": 2}).json()
cek("riwayat sinyal: total 5, ditampilkan 2, terbaru di atas", rh["total"] == 5 and rh["ditampilkan"] == 2 and rh["items"][0]["recorded_at"] >= rh["items"][1]["recorded_at"])
cek("riwayat sinyal tanpa parameter sinyal ditolak (422)", c.get(f"/api/machines/{cmm}/monitoring/history", headers=H["viewer"]).status_code == 422)
ds = c.get(f"/api/machines/{cmm}/data-source", headers=H["viewer"]).json()
cek("sumber data: sinyal dikelompokkan menurut asal", "mirip_xml" in ds["per_asal"] and "sensor_tambahan" in ds["per_asal"] and ds["kesegaran"]["status"] == "segar", ", ".join(ds["per_asal"]))

print("\n== 4. Kualitas pengukuran")
q = c.get(f"/api/machines/{cmm}/quality", headers=H["viewer"]).json()
cek("quality rate = dalam / total x 100 = 95.0", q["tersedia"] and q["quality_rate"] == 95.0 and q["total_karakteristik"] == 100 and q["luar_toleransi"] == 5)
cek("counter tidak berubah 50 jam: ditandai kemungkinan tidak diperbarui", q["kemungkinan_tidak_diperbarui"] is True and q["counter_tidak_berubah_selama_jam"] >= 49, str(q["counter_tidak_berubah_selama_jam"]))
cek("tren hanya 1 nilai berbeda: tersedia=false", c.get(f"/api/machines/{cmm}/quality/trend", headers=H["viewer"]).json()["tersedia"] is False)
kirim(z, [(T(hours=2), "characteristics_all", 0, None, "hitungan"), (T(hours=2), "characteristics_good", 0, None, "hitungan"), (T(hours=2), "characteristics_bad", 0, None, "hitungan")])
qz = c.get(f"/api/machines/{z}/quality", headers=H["viewer"]).json()
cek("total 0: quality_rate 'N/A', tidak membagi dengan nol", qz["quality_rate"] == "N/A" and qz["total_karakteristik"] == 0)
cek("mesin Z1 data 2 jam lalu: kesegaran terlambat (batas bawaan 30 menit, hilang 1440)", c.get(f"/api/machines/{z}/monitoring", headers=H["viewer"]).json()["kesegaran"]["status"] == "terlambat")
b = []
for i in range(6):
    w = T(days=3, hours=-i)
    b += [(w, "characteristics_all", 10 + i, None, "hitungan"), (w, "characteristics_good", 8 + i, None, "hitungan"), (w, "characteristics_bad", 2, None, "hitungan")]
b.append((T(days=3, hours=-6), "room_temp_c", 22.5, None, "C"))
kirim(con, b)
tr = c.get(f"/api/machines/{con}/quality/trend", headers=H["viewer"]).json()
cek("6 titik berbeda: tren tersedia dan urut dari lama ke baru", tr["tersedia"] and tr["jumlah_titik"] == 6 and tr["titik"][0]["waktu"] < tr["titik"][-1]["waktu"])
cek("data 3 hari lalu: kesegaran tidak_tersedia", c.get(f"/api/machines/{con}/monitoring", headers=H["viewer"]).json()["kesegaran"]["status"] == "tidak_tersedia")
cek("temperatur valid 22.5 tampil dengan penanda bukan sensor kontinu", c.get(f"/api/machines/{con}/monitoring", headers=H["viewer"]).json()["temperatur"][0]["bukan_data_sensor_kontinu"] is True)
rk = c.get(f"/api/machines/{con}/quality/history", headers=H["viewer"], params={"limit": 3}).json()
cek("riwayat kualitas: 3 baris, terbaru di atas", rk["ditampilkan"] == 3 and rk["items"][0]["waktu"] >= rk["items"][1]["waktu"])
cek("kualitas memerlukan izin quality.lihat: teknisi boleh (200)", c.get(f"/api/machines/{cmm}/quality", headers=H["teknisi"]).status_code == 200)
cek("tanpa token ditolak (401)", c.get(f"/api/machines/{cmm}/quality").status_code == 401)

print("\n== 5. Overview")
c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={})
a = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "preventif", "description": "Rutin A"}).json()["maintenance_id"]
b2 = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "preventif", "description": "Rutin B"}).json()["maintenance_id"]
tek = c.get("/api/technicians", headers=H["supervisor"]).json()[0]["user_id"]
c.post(f"/api/maintenance/{a}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": "2099-01-01T01:00:00Z"})
c.post(f"/api/maintenance/{b2}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": "2020-01-01T01:00:00Z"})
o = c.get("/api/overview", headers=H["viewer"]).json()
cek("ringkasan mesin: jumlah dan pembagian kondisi konsisten", sum(o["ringkasan_mesin"][k] for k in ("normal", "perhatian", "kritis", "tidak_tersedia")) == o["ringkasan_mesin"]["jumlah_mesin"] >= 3, str(o["ringkasan_mesin"]))
cek("mesin dengan prediksi tidak lagi 'tidak_tersedia' dan berlabel simulasi", next(x for x in o["kesehatan_mesin"] if x["machine_code"] == "CMM1")["kondisi"] != "tidak_tersedia" and next(x for x in o["kesehatan_mesin"] if x["machine_code"] == "CMM1")["simulasi"] is True)
av = o["ketersediaan_mesin"]
cek("ketersediaan CMM1 = 3 dari 4 interval valid tidak berhenti = 75.0%", av["tersedia"] and next(x for x in av["per_mesin"] if x["machine_code"] == "CMM1")["ketersediaan_persen"] == 75.0, str(av["per_mesin"]))
cek("ringkasan prediksi menghitung 1 prediksi", o["ringkasan_prediksi"]["jumlah_prediksi"] == 1)
cek("ringkasan pemeliharaan: 2 dijadwalkan", o["ringkasan_pemeliharaan"]["dijadwalkan"] == 2)
cek("jadwal terdekat memuat tahun 2099 dan lewat tenggat memuat tahun 2020", [x["scheduled_at"][:4] for x in o["pemeliharaan_mendatang"]] == ["2099"] and [x["scheduled_at"][:4] for x in o["pemeliharaan_lewat_tenggat"]] == ["2020"])
cek("aktivitas terbaru terisi dan tidak menampilkan login gagal", len(o["aktivitas_terbaru"]) > 0 and all(x["action"] != "login_gagal" for x in o["aktivitas_terbaru"]))
cek("overview memuat label simulasi", o["label_simulasi"].startswith("SIMULASI"))

print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
