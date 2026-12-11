"""Uji Tahap D: persetujuan pemeliharaan, work order, kalender, kinerja, rekomendasi, dan suku cadang lanjutan. Memakai database sementara.
Pemakaian dari folder magang_ahm:  python cek_perencanaan.py"""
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
def depan(**k):
    return (sekarang + timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%SZ")
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]
tek = c.get("/api/technicians", headers=H["supervisor"]).json()[0]["user_id"]
def ajukan(peran, mid, jenis="korektif", **extra):
    r = c.post("/api/maintenance", headers=H[peran], json={"machine_id": mid, "maintenance_type": jenis, "description": "Uraian masalah", **extra})
    return r
def notif(r):
    return c.get("/api/notifications", headers=H[r]).json()
def alur(pid):
    return [e["event_type"] for e in c.get(f"/api/maintenance/{pid}", headers=H["supervisor"]).json()["riwayat"]]

sp1 = c.post("/api/spare-parts", headers=H["supervisor"], json={"part_code": "BRG-01", "part_name": "Bearing udara", "stock_quantity": 3, "minimum_stock": 2, "storage_location": "Rak A1",
                                                              "specification": "diameter 20 mm", "compatibility": ["CMM"]}).json()["part_id"]
sp2 = c.post("/api/spare-parts", headers=H["supervisor"], json={"part_code": "RLS-01", "part_name": "Rel pemandu", "stock_quantity": 10, "minimum_stock": 1, "compatibility": ["Contour"]}).json()["part_id"]

print("\n== 1. Permintaan dan tinjauan")
r1 = ajukan("teknisi", cmm, priority="tinggi", due_at="2020-01-01T00:00:00Z")
R1 = r1.json()["maintenance_id"]
cek("permintaan teknisi: menunggu tinjauan, belum ada nomor WO", r1.status_code == 201 and r1.json()["review_status"] == "menunggu" and r1.json()["wo_number"] is None)
cek("prioritas tidak valid ditolak (422)", ajukan("teknisi", cmm, priority="darurat").status_code == 422)
cek("supervisor dan admin diberi notifikasi permintaan baru, planner tidak", any("menunggu tinjauan" in x["message"] for x in notif("supervisor")["items"]) and notif("admin")["belum_dibaca"] >= 1 and notif("planner")["belum_dibaca"] == 0)
r2 = ajukan("supervisor", cmm, "preventif", priority="rendah")
R2 = r2.json()["maintenance_id"]
cek("permintaan supervisor langsung disetujui dengan nomor WO", r2.json()["review_status"] == "disetujui" and r2.json()["wo_number"].startswith("WO-") and r2.json()["wo_number"].endswith(f"-{R2:04d}"), str(r2.json()["wo_number"]))
cek("planner tidak boleh meninjau (403)", c.post(f"/api/maintenance/{R1}/review", headers=H["planner"], json={"keputusan": "setujui"}).status_code == 403)
cek("revisi tanpa catatan ditolak (422)", c.post(f"/api/maintenance/{R1}/review", headers=H["supervisor"], json={"keputusan": "revisi"}).status_code == 422)
cek("keputusan tidak dikenal ditolak (422)", c.post(f"/api/maintenance/{R1}/review", headers=H["supervisor"], json={"keputusan": "mungkin"}).status_code == 422)
r = c.post(f"/api/maintenance/{R1}/review", headers=H["supervisor"], json={"keputusan": "revisi", "catatan": "Jelaskan sumbu mana yang bergetar"})
cek("supervisor meminta revisi (200), pengaju mendapat notifikasi", r.json()["review_status"] == "revisi" and any("direvisi" in x["message"] for x in notif("teknisi")["items"]))
cek("permintaan yang diminta revisi tidak bisa ditugaskan (409)", c.post(f"/api/maintenance/{R1}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": depan(days=2)}).status_code == 409)
cek("viewer tidak boleh mengubah permintaan (403)", c.patch(f"/api/maintenance/{R1}", headers=H["viewer"], json={"description": "xxx yyy"}).status_code == 403)
r = c.patch(f"/api/maintenance/{R1}", headers=H["teknisi"], json={"description": "Getaran naik di sumbu X", "priority": "mendesak"})
cek("pengaju memperbaiki permintaan revisi: otomatis diajukan ulang (menunggu)", r.status_code == 200 and r.json()["review_status"] == "menunggu")
cek("riwayat mencatat diminta_revisi, diubah, dan diajukan_ulang", {"diminta_revisi", "diubah", "diajukan_ulang"} <= set(alur(R1)), str(alur(R1)))
cek("supervisor menyetujui: nomor WO terbit, tinjauan kedua ditolak (409)", c.post(f"/api/maintenance/{R1}/review", headers=H["supervisor"], json={"keputusan": "setujui"}).json()["wo_number"].startswith("WO-")
    and c.post(f"/api/maintenance/{R1}/review", headers=H["supervisor"], json={"keputusan": "setujui"}).status_code == 409)
R3 = ajukan("teknisi", con, "inspeksi").json()["maintenance_id"]
cek("tolak tanpa catatan ditolak (422)", c.post(f"/api/maintenance/{R3}/review", headers=H["supervisor"], json={"keputusan": "tolak"}).status_code == 422)
r = c.post(f"/api/maintenance/{R3}/review", headers=H["supervisor"], json={"keputusan": "tolak", "catatan": "Sudah dicakup jadwal rutin"})
cek("tolak dengan catatan: tinjauan ditolak dan pekerjaan batal", r.json()["review_status"] == "ditolak" and r.json()["maintenance_status"] == "batal")
cek("pekerjaan batal tidak bisa diubah (409)", c.patch(f"/api/maintenance/{R3}", headers=H["planner"], json={"description": "coba ubah"}).status_code == 409)
cek("daftar bisa disaring menurut prioritas dan tinjauan", [x["maintenance_id"] for x in c.get("/api/maintenance", headers=H["supervisor"], params={"priority": "mendesak"}).json()] == [R1]
    and all(x["review_status"] == "ditolak" for x in c.get("/api/maintenance", headers=H["supervisor"], params={"review_status": "ditolak"}).json()))

print("\n== 2. Penugasan, work order, dan suku cadang")
cek("planner menugaskan permintaan yang sudah disetujui (200)", c.post(f"/api/maintenance/{R1}/assign", headers=H["planner"], json={"assigned_to": tek, "scheduled_at": depan(days=2)}).status_code == 200)
cek("teknisi mendapat notifikasi penugasan", any("ditugaskan" in x["message"] for x in notif("teknisi")["items"]))
cek("planner mengisi instruksi kerja dan tenggat (200)", c.patch(f"/api/maintenance/{R1}", headers=H["planner"], json={"instructions": "Cek bearing sumbu X dan Y", "due_at": "2020-01-01T00:00:00Z"}).status_code == 200)
cek("supervisor menugaskan R2 (rencana 3 hari lagi)", c.post(f"/api/maintenance/{R2}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": depan(days=3)}).status_code == 200)
q = c.post(f"/api/maintenance/{R1}/part-requests", headers=H["teknisi"], json={"part_id": sp1, "quantity": 2})
Q1 = q.json().get("request_id")
cek("teknisi yang ditugaskan meminta 2 bearing (201, status diminta)", q.status_code == 201 and q.json()["request_status"] == "diminta")
cek("viewer tidak boleh meminta (403), suku cadang tidak ada (404), jumlah 0 ditolak (422)", c.post(f"/api/maintenance/{R1}/part-requests", headers=H["viewer"], json={"part_id": sp1, "quantity": 1}).status_code == 403
    and c.post(f"/api/maintenance/{R1}/part-requests", headers=H["teknisi"], json={"part_id": 999, "quantity": 1}).status_code == 404
    and c.post(f"/api/maintenance/{R1}/part-requests", headers=H["teknisi"], json={"part_id": sp1, "quantity": 0}).status_code == 422)
cek("pekerjaan batal tidak bisa meminta suku cadang (409)", c.post(f"/api/maintenance/{R3}/part-requests", headers=H["planner"], json={"part_id": sp1, "quantity": 1}).status_code == 409)
cek("supervisor menerima notifikasi permintaan suku cadang", any("Permintaan suku cadang baru" in x["message"] for x in notif("supervisor")["items"]))
cek("memenuhi sebelum disetujui ditolak (409)", c.post(f"/api/part-requests/{Q1}/fulfill", headers=H["supervisor"]).status_code == 409)
cek("teknisi tidak boleh memutuskan (403), tolak tanpa catatan (422)", c.post(f"/api/part-requests/{Q1}/decision", headers=H["teknisi"], json={"keputusan": "setujui"}).status_code == 403
    and c.post(f"/api/part-requests/{Q1}/decision", headers=H["supervisor"], json={"keputusan": "tolak"}).status_code == 422)
cek("supervisor menyetujui (200)", c.post(f"/api/part-requests/{Q1}/decision", headers=H["supervisor"], json={"keputusan": "setujui"}).json()["request_status"] == "disetujui")
c.post("/api/notifications/read-all", headers=H["supervisor"])
f = c.post(f"/api/part-requests/{Q1}/fulfill", headers=H["supervisor"]).json()
cek("diserahkan: stok 3 jadi 1 dan ditandai stok rendah", f["request_status"] == "dipenuhi" and f["stok_sekarang"] == 1 and f["stok_rendah"] is True, str(f))
cek("supervisor diberi tahu stok melewati batas minimum", any("Stok rendah" in x["message"] for x in notif("supervisor")["items"]))
cek("memenuhi dua kali ditolak (409)", c.post(f"/api/part-requests/{Q1}/fulfill", headers=H["supervisor"]).status_code == 409)
Q2 = c.post(f"/api/maintenance/{R1}/part-requests", headers=H["teknisi"], json={"part_id": sp1, "quantity": 5}).json()["request_id"]
c.post(f"/api/part-requests/{Q2}/decision", headers=H["supervisor"], json={"keputusan": "setujui"})
cek("stok tidak cukup saat diserahkan ditolak (409), stok tetap 1", c.post(f"/api/part-requests/{Q2}/fulfill", headers=H["supervisor"]).status_code == 409 and c.get(f"/api/spare-parts/{sp1}", headers=H["viewer"]).json()["stock_quantity"] == 1)
Q3 = c.post(f"/api/maintenance/{R1}/part-requests", headers=H["planner"], json={"part_id": sp2, "quantity": 1}).json()["request_id"]
cek("permintaan ditolak dengan catatan lalu tidak bisa dipenuhi (409)", c.post(f"/api/part-requests/{Q3}/decision", headers=H["supervisor"], json={"keputusan": "tolak", "catatan": "Tidak dibutuhkan"}).json()["request_status"] == "ditolak"
    and c.post(f"/api/part-requests/{Q3}/fulfill", headers=H["supervisor"]).status_code == 409)
cek("daftar permintaan bisa disaring menurut status", len(c.get("/api/part-requests", headers=H["viewer"], params={"status": "ditolak"}).json()) == 1 and c.get("/api/part-requests", headers=H["viewer"], params={"maintenance_id": R1}).json()[0]["wo_number"].startswith("WO-"))

print("\n== 3. Pelaksanaan dan riwayat")
cek("teknisi memulai pekerjaan", c.post(f"/api/maintenance/{R1}/start", headers=H["teknisi"]).json()["maintenance_status"] == "dikerjakan")
cek("pekerjaan yang sudah berjalan tidak bisa diubah lagi (409)", c.patch(f"/api/maintenance/{R1}", headers=H["planner"], json={"description": "ubah lagi"}).status_code == 409)
cek("teknisi mencatat aktivitas (201), viewer tidak boleh (403)", c.post(f"/api/maintenance/{R1}/activities", headers=H["teknisi"], json={"aktivitas": "Membuka cover sumbu X"}).status_code == 201
    and c.post(f"/api/maintenance/{R1}/activities", headers=H["viewer"], json={"aktivitas": "coba catat"}).status_code == 403)
c.post(f"/api/maintenance/{R1}/inspections", headers=H["teknisi"], json={"inspection_result": "perlu_tindak_lanjut", "inspection_notes": "Bearing aus"})
cek("selesaikan pekerjaan", c.post(f"/api/maintenance/{R1}/complete", headers=H["teknisi"]).json()["maintenance_status"] == "selesai")
d = c.get(f"/api/maintenance/{R1}", headers=H["supervisor"]).json()
a = alur(R1)
cek("work order lengkap: WO, instruksi, pengaju, penugas, ditinjau oleh", d["wo_number"] and d["instructions"] == "Cek bearing sumbu X dan Y" and d["diajukan_oleh"] == "Teknisi Contoh" and d["ditugaskan_ke"] == "Teknisi Contoh" and d["ditinjau_oleh"] == "Supervisor Contoh")
cek("riwayat berurutan dari diajukan sampai selesai, memuat aktivitas dan inspeksi", a[0] == "diajukan" and a[-1] == "selesai" and {"disetujui", "ditugaskan", "dimulai", "aktivitas", "inspeksi", "minta_suku_cadang", "suku_cadang_diserahkan"} <= set(a), str(a))
cek("detail memuat suku cadang terpakai (BRG-01 x2) dan 3 permintaan suku cadang", len(d["suku_cadang_terpakai"]) == 1 and d["suku_cadang_terpakai"][0]["quantity"] == 2 and len(d["permintaan_suku_cadang"]) == 3)
rm = c.get(f"/api/machines/{cmm}/maintenance-history", headers=H["viewer"]).json()
cek("riwayat pemeliharaan mesin: pekerjaan selesai lengkap dengan pelaksana, inspeksi, dan suku cadang", rm["jumlah"] == 1 and rm["riwayat"][0]["pelaksana"] == "Teknisi Contoh" and rm["riwayat"][0]["inspeksi"][0]["inspection_result"] == "perlu_tindak_lanjut"
    and rm["riwayat"][0]["suku_cadang"][0]["part_code"] == "BRG-01")
cek("mesin tanpa pekerjaan selesai: riwayat kosong; mesin tidak ada (404)", c.get(f"/api/machines/{con}/maintenance-history", headers=H["viewer"]).json()["jumlah"] == 0 and c.get("/api/machines/9999/maintenance-history", headers=H["viewer"]).status_code == 404)

print("\n== 4. Dashboard, kalender, dan kinerja")
R4 = ajukan("supervisor", cmm, "korektif", priority="tinggi", due_at="2020-01-01T00:00:00Z").json()["maintenance_id"]
R5 = ajukan("teknisi", con, "preventif").json()["maintenance_id"]
R6 = ajukan("supervisor", con, "preventif").json()["maintenance_id"]
c.post(f"/api/maintenance/{R6}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": depan(days=40)})
ds = c.get("/api/maintenance/dashboard", headers=H["supervisor"]).json()
cek("dashboard: hitungan per status benar (selesai 1, dijadwalkan 2, diajukan 2, batal 1)", (ds["per_status"]["selesai"], ds["per_status"]["dijadwalkan"], ds["per_status"]["diajukan"], ds["per_status"]["batal"]) == (1, 2, 2, 1), str(ds["per_status"]))
cek("dashboard: 1 menunggu tinjauan, terbuka per prioritas, R4 terlambat dengan hari_terlambat", ds["menunggu_tinjauan"] == 1 and ds["terbuka_per_prioritas"]["tinggi"] == 1 and ds["jumlah_terlambat"] == 1 and ds["terlambat"][0]["maintenance_id"] == R4 and ds["terlambat"][0]["hari_terlambat"] > 1000)
cek("dashboard: 7 hari ke depan memuat R2 saja", [x["maintenance_id"] for x in ds["tujuh_hari_ke_depan"]] == [R2])
cek("dashboard untuk teknisi dan viewer (200); tanpa token ditolak (401)", c.get("/api/maintenance/dashboard", headers=H["teknisi"]).status_code == 200 and c.get("/api/maintenance/dashboard", headers=H["viewer"]).status_code == 200 and c.get("/api/maintenance/dashboard").status_code == 401)
k = c.get("/api/maintenance/calendar", headers=H["supervisor"]).json()
tgl = [p["maintenance_id"] for h in k["hari"] for p in h["pekerjaan"]]
cek("kalender 30 hari: memuat R2 (3 hari lagi), tidak memuat R6 (40 hari lagi) dan yang batal", R2 in tgl and R6 not in tgl and R3 not in tgl, str(tgl))
k2 = c.get("/api/maintenance/calendar", headers=H["supervisor"], params={"sampai": depan(days=45)[:10]}).json()
cek("kalender dengan rentang lebih panjang memuat R6 dan tiap hari berurut", R6 in [p["maintenance_id"] for h in k2["hari"] for p in h["pekerjaan"]] and [h["tanggal"] for h in k2["hari"]] == sorted(h["tanggal"] for h in k2["hari"]))
cek("kalender: rentang terbalik, terlalu panjang, atau format salah ditolak (422)", c.get("/api/maintenance/calendar", headers=H["supervisor"], params={"dari": "2026-12-01", "sampai": "2026-11-01"}).status_code == 422
    and c.get("/api/maintenance/calendar", headers=H["supervisor"], params={"dari": "2020-01-01", "sampai": "2022-01-01"}).status_code == 422 and c.get("/api/maintenance/calendar", headers=H["supervisor"], params={"dari": "kemarin"}).status_code == 422)
kn = c.get("/api/maintenance/performance", headers=H["supervisor"]).json()
cek("kinerja: completion rate 1 dari 5 aktif = 20.0%", kn["completion_rate"]["tersedia"] and kn["completion_rate"]["nilai"] == 20.0 and kn["batal"] == 1, str(kn["completion_rate"]))
cek("kinerja: overdue rate memperhitungkan R1 (selesai lewat tenggat) dan R4 (terbuka lewat tenggat)", kn["overdue_rate"]["tersedia"] and kn["overdue_rate"]["nilai"] > 0, str(kn["overdue_rate"]))
cek("kinerja: MTTR dan MTBF tersedia dengan definisi tertulis", kn["mttr"]["tersedia"] and kn["mtbf"]["tersedia"] and "mttr" in kn["definisi"] and "mtbf" in kn["definisi"], f"mttr={kn['mttr']}, mtbf={kn['mtbf']}")
cek("kinerja: downtime dan biaya ditandai belum tersedia", kn["downtime"]["tersedia"] is False and kn["biaya"]["tersedia"] is False)
kc = c.get("/api/maintenance/performance", headers=H["supervisor"], params={"machine_id": con}).json()
cek("kinerja per mesin hanya menghitung pekerjaan mesin itu (3 pekerjaan, 0 selesai, completion rate 0.0)", kc["jumlah_pekerjaan"] == 3 and kc["selesai"] == 0 and kc["completion_rate"]["nilai"] == 0.0)
cek("kinerja butuh izin report.lihat: teknisi ditolak (403), viewer boleh (200)", c.get("/api/maintenance/performance", headers=H["teknisi"]).status_code == 403 and c.get("/api/maintenance/performance", headers=H["viewer"]).status_code == 200)

print("\n== 5. Rekomendasi pemeliharaan")
import prediksi_model as pm
from backend import layanan_prediksi as lp
_d = pm.muat_fitur(lp.DATASET_DB, "CMM1"); _i = lp.model_mesin("CMM1")
_d = _d.dropna(subset=_i["features"][:3], how="all"); _sk = [h["skor"] for h in pm.prediksi(_i, _d)]
WS = _d.ws.iloc[max(range(len(_sk)), key=lambda x: _sk[x])]
c.post(f"/api/machines/{cmm}/predict", headers=H["teknisi"], json={"window_start": WS})
rc = c.get(f"/api/machines/{cmm}/maintenance-recommendation", headers=H["viewer"]).json()
cek("mesin berisiko TINGGI: usulan inspeksi prioritas tinggi, ada alert terbuka dan pekerjaan terbuka", rc["usulan"] == {"maintenance_type": "inspeksi", "priority": "tinggi"} and len(rc["alert_terbuka"]) >= 1 and len(rc["pekerjaan_terbuka"]) >= 1, str(rc["usulan"]))
cek("rekomendasi berlabel simulasi, perlu validasi teknisi, dan memperingatkan pekerjaan terbuka agar tidak dobel", rc["label_simulasi"].startswith("SIMULASI") and rc["perlu_validasi_teknisi"] is True and any("dobel" in x for x in rc["rekomendasi"]))
rn = c.get(f"/api/machines/{con}/maintenance-recommendation", headers=H["viewer"]).json()
cek("mesin tanpa prediksi: saran menjalankan prediksi, tanpa usulan", rn["usulan"] is None and any("Belum ada prediksi" in x for x in rn["rekomendasi"]))

print("\n== 6. Master dan ringkasan suku cadang")
dp = c.get(f"/api/spare-parts/{sp1}", headers=H["viewer"]).json()
cek("detail suku cadang: spesifikasi, lokasi, kompatibilitas, permintaan terbuka (5 dari Q2), transaksi terakhir", dp["specification"] == "diameter 20 mm" and dp["storage_location"] == "Rak A1" and dp["compatibility"] == ["CMM"] and dp["permintaan_terbuka"] == 5 and len(dp["transaksi_terakhir"]) >= 2)
cek("teknisi tidak boleh mengubah master suku cadang (403); tanpa field (422); tidak ada (404)", c.patch(f"/api/spare-parts/{sp1}", headers=H["teknisi"], json={"minimum_stock": 5}).status_code == 403
    and c.patch(f"/api/spare-parts/{sp1}", headers=H["supervisor"], json={}).status_code == 422 and c.patch("/api/spare-parts/9999", headers=H["supervisor"], json={"minimum_stock": 1}).status_code == 404)
r = c.patch(f"/api/spare-parts/{sp1}", headers=H["supervisor"], json={"minimum_stock": 5, "storage_location": "Rak B2", "compatibility": ["CMM", "Contour"]})
cek("supervisor mengubah lokasi, minimum stok, dan kompatibilitas (200)", r.status_code == 200 and set(r.json()["berubah"]) == {"minimum_stock", "storage_location", "compatibility"})
cek("saring menurut jenis mesin: CMM hanya BRG-01, Contour keduanya", [x["part_code"] for x in c.get("/api/spare-parts", headers=H["viewer"], params={"jenis_mesin": "CMM"}).json()] == ["BRG-01"]
    and [x["part_code"] for x in c.get("/api/spare-parts", headers=H["viewer"], params={"jenis_mesin": "Contour"}).json()] == ["BRG-01", "RLS-01"])
us = c.get("/api/parts-usage", headers=H["viewer"], params={"part_id": sp1}).json()
cek("riwayat pemakaian: BRG-01 dipakai 2 pada CMM1 untuk WO R1", us["total_jumlah_dipakai"] == 2 and us["items"][0]["machine_code"] == "CMM1" and us["items"][0]["wo_number"] == d["wo_number"] and us["items"][0]["petugas"] == "supervisor")
cek("riwayat pemakaian per mesin lain kosong", c.get("/api/parts-usage", headers=H["viewer"], params={"machine_id": con}).json()["total_transaksi"] == 0)
iv = c.get("/api/inventory/summary", headers=H["viewer"]).json()
cek("ringkasan persediaan: 2 jenis, 1 stok rendah, pemakaian 90 hari, kebutuhan pengadaan BRG-01 kurang 4", iv["jumlah_jenis"] == 2 and iv["jumlah_stok_rendah"] == 1 and iv["pemakaian_90_hari"][0]["part_code"] == "BRG-01"
    and iv["kebutuhan_pengadaan"][0]["kekurangan_dari_minimum"] == 4 and iv["kebutuhan_pengadaan"][0]["permintaan_belum_dipenuhi"] == 5, str(iv["kebutuhan_pengadaan"]))
cek("log audit mencatat tinjauan pemeliharaan dan penyerahan suku cadang", {"tinjau_pemeliharaan", "penuhi_permintaan_suku_cadang"} <= {x["action"] for x in c.get("/api/admin/audit-log", headers=H["admin"], params={"limit": 500}).json()["items"]})

print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
