"""Uji perbaikan celah User Flow vs backend: pekerjaan ditahan (menunggu suku cadang) dan dilanjutkan otomatis, notifikasi penyelesaian, ganti kata sandi sendiri,
evaluasi alert otomatis, lampiran/foto, dan pengelolaan sumber data. Memakai database sementara. Pemakaian dari folder magang_ahm:  python cek_celah.py"""
import http.server
import json
import os
import socket
import sqlite3
import tempfile
import threading
import time

TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
os.environ["LIVE_STREAM_DB"] = os.path.join(TMP, "live.db")
os.environ["UPLOAD_DIR"] = os.path.join(TMP, "uploads")
os.environ["DATASET_DB"] = os.path.join(TMP, "dataset_uji.db")
os.environ["MODEL_PEMANTAU"] = "0"
os.environ["ALERT_OTOMATIS"] = "0"        # utas penjadwal dimatikan; siklusnya diuji langsung di bawah
d = sqlite3.connect(os.environ["DATASET_DB"])
d.execute("CREATE TABLE machines(machine_id TEXT, machine_type TEXT, unit_name TEXT, metadata TEXT)")
d.executemany("INSERT INTO machines VALUES (?,?,?,?)", [("CMM1", "CMM", "CMM uji", "{}"), ("CONTOUR1", "Contour", "Contour uji", "{}")])
d.commit(); d.close()

from fastapi.testclient import TestClient
from backend import layanan_alert as LA, seed
from backend.main import app

seed.main()
hasil = []


def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))


PW = {r: r + "123" for r in ("admin", "supervisor", "planner", "teknisi", "viewer")}
with TestClient(app) as c:
    login = lambda u, p: c.post("/api/auth/login", data={"username": u, "password": p})
    H = {r: {"Authorization": "Bearer " + login(r, PW[r]).json()["access_token"]} for r in PW}
    mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
    cmm = mesin["CMM1"]
    tek = c.get("/api/technicians", headers=H["supervisor"]).json()[0]["user_id"]
    notif = lambda r: [n["message"] for n in c.get("/api/notifications", headers=H[r], params={"limit": 200}).json()["items"]]
    detail = lambda pid: c.get(f"/api/maintenance/{pid}", headers=H["supervisor"]).json()

    # ============================================================ 1. pekerjaan ditahan
    pid = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "korektif", "description": "Bearing aus", "priority": "tinggi"}).json()["maintenance_id"]
    sid = c.post("/api/spare-parts", headers=H["supervisor"], json={"part_code": "BRG-X", "part_name": "Bearing X", "stock_quantity": 0, "minimum_stock": 1}).json()["part_id"]
    c.post(f"/api/maintenance/{pid}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": "2026-12-01T01:00:00Z"})
    rid = c.post(f"/api/maintenance/{pid}/part-requests", headers=H["teknisi"], json={"part_id": sid, "quantity": 2}).json()["request_id"]
    pid2 = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "preventif", "description": "Pekerjaan lain"}).json()["maintenance_id"]

    cek("viewer tidak boleh menahan (403)", c.post(f"/api/maintenance/{pid}/hold", headers=H["viewer"], json={"alasan": "menunggu bearing"}).status_code == 403)
    cek("alasan wajib (422)", c.post(f"/api/maintenance/{pid}/hold", headers=H["planner"], json={"alasan": "x"}).status_code == 422)
    cek("permintaan suku cadang milik pekerjaan lain ditolak (422)", c.post(f"/api/maintenance/{pid2}/hold", headers=H["planner"], json={"alasan": "menunggu bearing", "part_request_id": rid}).status_code == 422)
    cek("permintaan suku cadang tidak ada (404)", c.post(f"/api/maintenance/{pid}/hold", headers=H["planner"], json={"alasan": "menunggu bearing", "part_request_id": 999}).status_code == 404)
    r = c.post(f"/api/maintenance/{pid}/hold", headers=H["planner"], json={"alasan": "Menunggu bearing dari gudang pusat", "part_request_id": rid})
    cek("perencana menahan pekerjaan", r.status_code == 200 and r.json()["ditahan"] is True and r.json()["maintenance_status"] == "dijadwalkan", r.text[:80])
    dd = detail(pid)
    cek("detail: ditahan=true dan alasan tercatat; status tidak berubah", dd["ditahan"] is True and dd["hold_reason"].startswith("Menunggu bearing") and dd["maintenance_status"] == "dijadwalkan")
    cek("riwayat mencatat 'ditahan'", any(e["event_type"] == "ditahan" for e in dd["riwayat"]))
    cek("menahan dua kali ditolak (409)", c.post(f"/api/maintenance/{pid}/hold", headers=H["planner"], json={"alasan": "sekali lagi"}).status_code == 409)
    lst = lambda **q: [x["maintenance_id"] for x in c.get("/api/maintenance", headers=H["supervisor"], params=q).json()]
    cek("filter ditahan=true hanya memuat yang ditahan; ditahan=false sebaliknya", lst(ditahan="true") == [pid] and pid not in lst(ditahan="false") and pid2 in lst(ditahan="false"))
    cek("daftar memuat penanda ditahan", next(x for x in c.get("/api/maintenance", headers=H["supervisor"]).json() if x["maintenance_id"] == pid)["ditahan"] is True)
    cek("dashboard menghitung jumlah_ditahan", c.get("/api/maintenance/dashboard", headers=H["supervisor"]).json()["jumlah_ditahan"] == 1)
    cek("status per_status tidak berubah (laporan lama aman)", c.get("/api/maintenance/dashboard", headers=H["supervisor"]).json()["per_status"]["dijadwalkan"] >= 1)
    cek("teknisi yang ditugaskan diberi tahu", any("ditahan" in m and "bearing" in m.lower() for m in notif("teknisi")))
    cek("yang menahan tidak diberi tahu sendiri", not any("ditahan" in m for m in notif("planner")))
    x = c.post(f"/api/maintenance/{pid}/start", headers=H["teknisi"])
    cek("pekerjaan yang ditahan tidak bisa dimulai (409, menyebut alasan)", x.status_code == 409 and "ditahan" in x.json()["detail"], x.json()["detail"][:60])

    # stok masuk, setujui, serahkan -> pekerjaan dilanjutkan otomatis
    c.post(f"/api/spare-parts/{sid}/transactions", headers=H["supervisor"], json={"transaction_type": "masuk", "quantity": 5})
    cek("setujui permintaan suku cadang", c.post(f"/api/part-requests/{rid}/decision", headers=H["supervisor"], json={"keputusan": "setujui"}).status_code == 200)
    cek("sebelum diserahkan: masih ditahan", detail(pid)["ditahan"] is True)
    cek("serahkan suku cadang", c.post(f"/api/part-requests/{rid}/fulfill", headers=H["supervisor"]).status_code == 200)
    dd = detail(pid)
    cek("diserahkan -> pekerjaan dilanjutkan otomatis", dd["ditahan"] is False and dd["hold_reason"] is None and any(e["event_type"] == "dilanjutkan" for e in dd["riwayat"]))
    cek("teknisi diberi tahu pekerjaan dilanjutkan", any("dilanjutkan" in m for m in notif("teknisi")))

    # tahan tanpa permintaan -> lanjutkan manual; teknisi yang ditugaskan boleh menahan/melanjutkan pekerjaannya
    cek("teknisi yang ditugaskan boleh menahan pekerjaannya", c.post(f"/api/maintenance/{pid}/hold", headers=H["teknisi"], json={"alasan": "Menunggu akses ke ruangan"}).status_code == 200)
    cek("melanjutkan oleh viewer ditolak (403)", c.post(f"/api/maintenance/{pid}/resume", headers=H["viewer"]).status_code == 403)
    cek("melanjutkan yang tidak ditahan ditolak (409)", c.post(f"/api/maintenance/{pid2}/resume", headers=H["planner"]).status_code == 409)
    cek("teknisi melanjutkan pekerjaannya", c.post(f"/api/maintenance/{pid}/resume", headers=H["teknisi"]).json()["ditahan"] is False)
    cek("pekerjaan selesai/batal tidak bisa ditahan (409)", (lambda q: c.post(f"/api/maintenance/{q}/cancel", headers=H["supervisor"]).status_code == 200 and
                                                          c.post(f"/api/maintenance/{q}/hold", headers=H["planner"], json={"alasan": "tidak mungkin"}).status_code == 409)(pid2))

    # ============================================================ 2. notifikasi penyelesaian
    sebelum = len([m for m in notif("supervisor") if "selesai dikerjakan" in m])
    cek("mulai (setelah dilanjutkan)", c.post(f"/api/maintenance/{pid}/start", headers=H["teknisi"]).status_code == 200)
    c.post(f"/api/maintenance/{pid}/inspections", headers=H["teknisi"], json={"inspection_result": "normal", "inspection_notes": "Bearing diganti"})
    cek("selesai", c.post(f"/api/maintenance/{pid}/complete", headers=H["teknisi"]).json()["maintenance_status"] == "selesai")
    sesudah = [m for m in notif("supervisor") if "selesai dikerjakan" in m]
    cek("pengaju/supervisor diberi tahu pekerjaan selesai", len(sesudah) == sebelum + 1 and "teknisi" in sesudah[0], sesudah[0][:80])
    cek("yang menyelesaikan tidak diberi tahu sendiri", not any("selesai dikerjakan" in m for m in notif("teknisi")))

    # ============================================================ 3. ganti kata sandi sendiri
    ganti = lambda cur, new, h=H["viewer"]: c.post("/api/auth/change-password", headers=h, json={"current_password": cur, "new_password": new})
    cek("tanpa token ditolak (401)", c.post("/api/auth/change-password", json={"current_password": "a", "new_password": "bbbbbbbb"}).status_code == 401)
    cek("sandi lama salah: 400 (bukan 401, supaya klien tidak mengira sesi habis)", ganti("salah-sandi", "sandibaru123").status_code == 400)
    cek("sandi baru terlalu pendek (422)", ganti("viewer123", "pendek").status_code == 422)
    cek("sandi baru sama dengan lama (422)", ganti("viewer123", "viewer123").status_code == 422)
    cek("ganti kata sandi berhasil", ganti("viewer123", "sandibaru123").status_code == 200)
    cek("sandi lama tidak bisa dipakai lagi; sandi baru bisa", login("viewer", "viewer123").status_code == 401 and login("viewer", "sandibaru123").status_code == 200)
    log = json.dumps(c.get("/api/admin/audit-log", headers=H["admin"], params={"limit": 200}).json())
    cek("audit log mencatat ganti sandi (berhasil dan gagal) tanpa memuat kata sandi", "ganti_kata_sandi" in log and "ganti_kata_sandi_gagal" in log and "sandibaru123" not in log and "salah-sandi" not in log)

    # ============================================================ 4. evaluasi alert otomatis
    st = c.get("/api/alerts/evaluate/status", headers=H["supervisor"]).json()
    cek("status evaluasi: aktif bawaan, interval 5 menit", st["aktif"] is True and st["interval_menit"] == 5 and st["terakhir"] is None, str(st))
    cek("status evaluasi tanpa token ditolak (401)", c.get("/api/alerts/evaluate/status").status_code == 401)
    c.patch("/api/admin/settings", headers=H["admin"], json={"nilai": {"alert.evaluasi_otomatis": False}})
    LA._eval["terakhir"] = None
    cek("dimatikan di pengaturan: siklus tidak menjalankan apa pun", LA.siklus_evaluasi() is False and LA._eval["ringkasan"] is None)
    c.patch("/api/admin/settings", headers=H["admin"], json={"nilai": {"alert.evaluasi_otomatis": True, "alert.interval_evaluasi_menit": 5}})
    t0 = time.time()
    cek("menyala: siklus pertama berjalan dan mencatat ringkasan", LA.siklus_evaluasi(t0) is True and LA._eval["ringkasan"]["mesin_dievaluasi"] == 2, str(LA._eval["ringkasan"]))
    cek("sebelum interval lewat: tidak berjalan lagi", LA.siklus_evaluasi(t0 + 120) is False)
    cek("interval lewat: berjalan lagi", LA.siklus_evaluasi(t0 + 301) is True)
    audit = json.dumps(c.get("/api/admin/audit-log", headers=H["admin"], params={"limit": 200}).json())
    cek("hasil evaluasi otomatis tercatat di audit log sebagai 'sistem'", '"username": "sistem"' in audit and "evaluasi_alert" in audit)
    cek("evaluasi manual lewat endpoint tetap bekerja", c.post("/api/alerts/evaluate", headers=H["admin"], json={}).status_code == 200 and c.post("/api/alerts/evaluate", headers=H["admin"], json={"machine_id": 999}).status_code == 404)
    asli = LA.jalankan_evaluasi
    LA.jalankan_evaluasi = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("uji galat"))
    LA._eval["terakhir"] = None
    try:
        ok = LA.siklus_evaluasi(t0 + 1000)
    finally:
        LA.jalankan_evaluasi = asli
    cek("evaluasi yang galat tidak mematikan penjadwal; galat tercatat di status", ok is True and "uji galat" in c.get("/api/alerts/evaluate/status", headers=H["admin"]).json()["galat"])
    LA.mulai_evaluasi_otomatis(); hidup = LA._eval["hidup"]; LA.henti_evaluasi_otomatis()
    cek("utas penjadwal bisa dinyalakan dan dihentikan", hidup is True and LA._eval["hidup"] is False)

    # ============================================================ 5. lampiran
    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    PDF = b"%PDF-1.4\n" + b"x" * 64
    unggah = lambda pid_, nama, isi, h=H["teknisi"], **form: c.post(f"/api/maintenance/{pid_}/attachments", headers=h, files={"file": (nama, isi, "application/octet-stream")}, data=form)
    pid3 = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm, "maintenance_type": "inspeksi", "description": "Pemeriksaan rutin"}).json()["maintenance_id"]
    c.post(f"/api/maintenance/{pid3}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": "2026-12-02T01:00:00Z"})
    c.post(f"/api/maintenance/{pid3}/start", headers=H["teknisi"])
    ins = c.post(f"/api/maintenance/{pid3}/inspections", headers=H["teknisi"], json={"inspection_result": "perlu_tindak_lanjut", "inspection_notes": "Ada goresan"}).json()
    iid = ins.get("inspection_id")
    r = unggah(pid3, "foto goresan.png", PNG, inspection_id=str(iid))
    cek("unggah foto (PNG) ke inspeksi: 201", r.status_code == 201 and r.json()["content_type"] == "image/png", r.text[:80])
    aid = r.json()["attachment_id"]
    cek("viewer tidak boleh mengunggah (403)", unggah(pid3, "a.png", PNG, H["viewer"]).status_code == 403)
    cek("nama berkas berbahaya dibersihkan (../../)", unggah(pid3, "../../etc/passwd.png", PNG).json()["file_name"] == "passwd.png")
    cek("ekstensi png tetapi isi bukan PNG ditolak (415)", unggah(pid3, "palsu.png", b"ini bukan gambar").status_code == 415)
    cek("SVG ditolak (bisa memuat skrip) (415)", unggah(pid3, "x.svg", b"<svg onload=alert(1)></svg>").status_code == 415)
    cek("jenis tak dikenal ditolak (415)", unggah(pid3, "virus.exe", b"MZ" + b"\x00" * 10).status_code == 415)
    cek("berkas kosong ditolak (422)", unggah(pid3, "kosong.txt", b"").status_code == 422)
    cek("inspection_id milik pekerjaan lain ditolak (422)", unggah(pid3, "b.png", PNG, inspection_id="9999").status_code == 422)
    os.environ["UPLOAD_MAKS_MB"] = "0.0001"
    cek("terlalu besar ditolak (413)", unggah(pid3, "besar.txt", b"a" * 500).status_code == 413)
    os.environ["UPLOAD_MAKS_MB"] = "10"
    pdf = unggah(pid3, "laporan.pdf", PDF); cek("PDF diterima", pdf.status_code == 201)
    unduh = c.get(f"/api/attachments/{aid}", headers=H["supervisor"])
    cek("unduh gambar: isi sama, tampil inline, nosniff", unduh.content == PNG and unduh.headers["content-type"] == "image/png" and "inline" in unduh.headers["content-disposition"] and unduh.headers["x-content-type-options"] == "nosniff")
    cek("unduh PDF: sebagai unduhan (attachment)", "attachment" in c.get(f"/api/attachments/{pdf.json()['attachment_id']}", headers=H["supervisor"]).headers["content-disposition"])
    cek("unduh tanpa token ditolak (401)", c.get(f"/api/attachments/{aid}").status_code == 401)
    cek("lampiran tidak ada (404)", c.get("/api/attachments/99999", headers=H["supervisor"]).status_code == 404)
    cek("daftar lampiran dan detail pekerjaan memuatnya", len(c.get(f"/api/maintenance/{pid3}/attachments", headers=H["supervisor"]).json()) >= 3 and len(detail(pid3)["lampiran"]) >= 3)
    cek("yang bukan pengunggah/supervisor tidak boleh menghapus (403)", c.delete(f"/api/attachments/{aid}", headers=H["viewer"]).status_code == 403)
    cek("supervisor boleh menghapus; berkas fisik ikut hilang", c.delete(f"/api/attachments/{aid}", headers=H["supervisor"]).status_code == 200 and c.get(f"/api/attachments/{aid}", headers=H["supervisor"]).status_code == 404
        and len(os.listdir(os.environ["UPLOAD_DIR"])) == len(detail(pid3)["lampiran"]))
    n0 = len(detail(pid3)["lampiran"]); kode = [unggah(pid3, f"k{i}.txt", b"catatan").status_code for i in range(20 - n0 + 1)]
    cek("batas 20 lampiran per pekerjaan (yang ke-21 ditolak 409)", kode[:-1] == [201] * (20 - n0) and kode[-1] == 409, str(kode[-2:]))

    # ============================================================ 6. sumber data
    class Agent(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path == "/probe":
                b = b'<MTConnectDevices xmlns="x"><Devices><Device><DataItems><DataItem id="a"/><DataItem id="b"/><DataItem id="c"/></DataItems></Device></Devices></MTConnectDevices>'
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            else:
                self.send_response(404); self.end_headers()

    class Alihkan(Agent):          # agent yang mengalihkan ke alamat lain (uji: alihan tidak boleh diikuti)
        def do_GET(self):
            self.send_response(302); self.send_header("Location", "http://169.254.169.254/"); self.end_headers()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    class Srv(http.server.ThreadingHTTPServer):
        allow_reuse_address = True
    nyalakan = lambda h=Agent: (lambda sv: (threading.Thread(target=sv.serve_forever, daemon=True).start(), sv)[1])(Srv(("127.0.0.1", port), h))
    srv = nyalakan()
    buat = lambda **k: c.post("/api/data-sources", headers=H["admin"], json=k)
    r = buat(source_name="Agent CMM1", source_type="mtconnect_agent", machine_id=cmm, endpoint_url=f"http://127.0.0.1:{port}/")
    cek("tambah sumber data (agent)", r.status_code == 201 and r.json()["endpoint_url"] == f"http://127.0.0.1:{port}" and r.json()["machine_code"] == "CMM1", r.text[:80])
    sid1 = r.json()["source_id"]
    cek("nama sama (huruf besar/kecil beda) ditolak (409)", buat(source_name="agent cmm1", source_type="manual").status_code == 409)
    cek("jenis tidak dikenal ditolak (422)", buat(source_name="x1", source_type="ngawur").status_code == 422)
    cek("agent tanpa alamat ditolak (422)", buat(source_name="x2", source_type="mtconnect_agent").status_code == 422)
    cek("alamat bukan http/https ditolak (422)", buat(source_name="x3", source_type="mtconnect_agent", endpoint_url="ftp://host/x").status_code == 422)
    cek("mesin tidak ada ditolak (404)", buat(source_name="x4", source_type="manual", machine_id=999).status_code == 404)
    cek("supervisor tidak boleh mengelola sumber data (403)", c.post("/api/data-sources", headers=H["supervisor"], json={"source_name": "zz", "source_type": "manual"}).status_code == 403)
    u = c.post(f"/api/data-sources/{sid1}/test", headers=H["admin"]).json()
    cek("uji koneksi agent: terhubung, menghitung data item, bentuk MTConnect", u["ok"] is True and u["jumlah_data_item"] == 3 and u["bentuk_mtconnect"] is True, str(u))
    srv.shutdown(); srv.server_close()
    cek("uji koneksi saat agent mati: ok=false dengan keterangan (bukan 500)", (lambda x: x["ok"] is False and x["keterangan"])(c.post(f"/api/data-sources/{sid1}/test", headers=H["admin"]).json()))
    sid2 = buat(source_name="Agent metadata", source_type="mtconnect_agent", endpoint_url="http://169.254.169.254").json()["source_id"]
    cek("alamat link-local (metadata cloud) tidak boleh diuji (422)", c.post(f"/api/data-sources/{sid2}/test", headers=H["admin"]).status_code == 422)
    sid3 = buat(source_name="Redirect", source_type="mtconnect_agent", endpoint_url=f"http://127.0.0.1:{port}").json()["source_id"]
    srv = nyalakan(Alihkan)
    cek("alihan (redirect) tidak diikuti", (lambda x: x["ok"] is False and x.get("status_http") == 302)(c.post(f"/api/data-sources/{sid3}/test", headers=H["admin"]).json()))
    srv.shutdown(); srv.server_close()
    # gateway sensor: kesegaran dari live_stream.db
    sidg = buat(source_name="Gateway CMM1", source_type="sensor_gateway", machine_id=cmm).json()["source_id"]
    g = lambda: next(x for x in c.get("/api/data-sources", headers=H["admin"]).json()["items"] if x["source_id"] == sidg)["kesegaran"]
    cek("gateway tanpa data: tidak_tersedia", g()["status"] == "tidak_tersedia")
    c.post(f"/api/machines/{cmm}/live-signals", headers=H["admin"], json={"points": [{"t": int(time.time() * 1000), "values": {"vibration_rms": 0.3}}]})
    cek("gateway mengirim data: segar", g()["status"] == "segar", str(g()))
    cek("sumber tanpa mesin: kesegaran tidak_diketahui", next(x for x in c.get("/api/data-sources", headers=H["admin"]).json()["items"] if x["source_id"] == sid2)["kesegaran"]["status"] == "tidak_diketahui")
    cek("ubah sumber data (nonaktifkan, ganti catatan)", c.patch(f"/api/data-sources/{sid1}", headers=H["admin"], json={"is_enabled": False, "notes": "Dimatikan sementara"}).json()["is_enabled"] is False)
    cek("ubah tanpa isi ditolak (422)", c.patch(f"/api/data-sources/{sid1}", headers=H["admin"], json={}).status_code == 422)
    cek("ganti nama ke nama yang dipakai lain ditolak (409)", c.patch(f"/api/data-sources/{sid1}", headers=H["admin"], json={"source_name": "Gateway CMM1"}).status_code == 409)
    cek("hapus sumber data", c.delete(f"/api/data-sources/{sid1}", headers=H["admin"]).status_code == 200 and c.delete(f"/api/data-sources/{sid1}", headers=H["admin"]).status_code == 404)
    audit = json.dumps(c.get("/api/admin/audit-log", headers=H["admin"], params={"limit": 200}).json())
    cek("perubahan sumber data tercatat di audit log", all(k in audit for k in ("tambah_sumber_data", "ubah_sumber_data", "hapus_sumber_data", "uji_sumber_data")))

    # ============================================================ 7. overview: jumlah pekerjaan terlambat yang eksak
    cont = mesin["CONTOUR1"]
    ov = lambda **q: c.get("/api/overview", headers=H["admin"], params=q).json()
    awal = ov()["jumlah_lewat_tenggat"]
    for i in range(12):
        q = c.post("/api/maintenance", headers=H["supervisor"], json={"machine_id": cmm if i < 9 else cont, "maintenance_type": "preventif", "description": f"Terlambat {i}"}).json()["maintenance_id"]
        c.post(f"/api/maintenance/{q}/assign", headers=H["supervisor"], json={"assigned_to": tek, "scheduled_at": "2026-10-01T01:00:00Z"})
    o = ov()
    cek("overview: jumlah_lewat_tenggat eksak (lebih dari 10), daftar tetap 10 teratas", o["jumlah_lewat_tenggat"] == awal + 12 and len(o["pemeliharaan_lewat_tenggat"]) == 10, f"jumlah={o['jumlah_lewat_tenggat']}, daftar={len(o['pemeliharaan_lewat_tenggat'])}")
    cek("overview: jumlah_lewat_tenggat mengikuti filter mesin", ov(machine_id=cont)["jumlah_lewat_tenggat"] == 3 and ov(machine_id=cmm)["jumlah_lewat_tenggat"] == awal + 9, f"{ov(machine_id=cont)['jumlah_lewat_tenggat']} / {ov(machine_id=cmm)['jumlah_lewat_tenggat']}")
    cek("overview: daftar terlambat hanya memuat pekerjaan berstatus dijadwalkan atau dikerjakan", all(x["maintenance_status"] in ("dijadwalkan", "dikerjakan") for x in o["pemeliharaan_lewat_tenggat"]))

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)