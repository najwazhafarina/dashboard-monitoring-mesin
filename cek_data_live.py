"""Uji jalur data live (backend/layanan_live.py + gateway di sensor_simulator.py).
Yang diuji: perhitungan skor, penerimaan titik dari gateway (validasi, izin, idempoten), pembacaan skor/tren/peristiwa/kesegaran,
retensi, penyangga kirim ulang gateway, dan satu putaran ujung ke ujung lewat HTTP sungguhan. Memakai database sementara.
Yang TIDAK diuji di sini: pembangkitan kelanjutan dari generator_live.py (butuh dataset.db lengkap). Untuk itu jalankan:
  python sensor_simulator.py --mesin CMM1 --live
Pemakaian dari folder magang_ahm:  python cek_data_live.py"""
import json
import os
import random
import socket
import sqlite3
import tempfile
import threading
import time
import urllib.request

TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
os.environ["LIVE_STREAM_DB"] = os.path.join(TMP, "live.db")
os.environ["DATASET_DB"] = os.path.join(TMP, "dataset_uji.db")
os.environ["MODEL_PEMANTAU"] = "0"

# dataset.db pengganti: hanya mesin dan katalog sinyal. vibration_rms CMM sengaja dibuat berbeda dari nilai bawaan untuk menguji pemakaian katalog.
d = sqlite3.connect(os.environ["DATASET_DB"])
d.execute("CREATE TABLE machines(machine_id TEXT, machine_type TEXT, unit_name TEXT, metadata TEXT)")
d.executemany("INSERT INTO machines VALUES (?,?,?,?)", [("CMM1", "CMM", "CMM uji", "{}"), ("CONTOUR1", "Contour", "Contour uji", "{}")])
d.execute("CREATE TABLE signal_catalog(machine_type TEXT, signal_name TEXT, normal_mean REAL, normal_sd REAL, unit TEXT)")
d.execute("INSERT INTO signal_catalog VALUES ('CMM','vibration_rms',1.0,0.1,'mm/s')")
d.commit(); d.close()

from fastapi.testclient import TestClient
from backend import layanan_live as L, seed
from backend.main import app
import sensor_simulator as G

seed.main()
hasil = []


def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))


CMM_KES = {"vibration_rms": (0.30, 0.045, "x"), "pos_jitter_um": (0.90, 0.15, "um"), "probe_qual_error_um": (0.40, 0.04, "um")}
CMM_UJI = {"vibration_rms": (1.0, 0.1, "mm/s"), "pos_jitter_um": (0.90, 0.15, "um"), "probe_qual_error_um": (0.40, 0.04, "um")}   # setelah katalog uji menimpa getaran


def titik_z(rng, z, kes):
    """Satu titik dengan setiap sinyal kesehatan di rata-rata + z x sd (+ sedikit derau)."""
    return {n: mu + (z + rng.gauss(0, 0.3)) * sd for n, (mu, sd, _u) in kes.items()}


# ---------------------------------------------------------------- 1. perhitungan skor (murni)
rng = random.Random(1)
sehat = [(i * 1000, titik_z(rng, 0, CMM_KES)) for i in range(600)]
sk, per = L.hitung(sehat, CMM_KES)
cek("data normal: skor 0-100 dan tidak pernah di bawah batas sehat", all(0 <= x[1] <= 100 for x in sk) and min(x[1] for x in sk) >= L.BATAS_SEHAT, f"min={min(x[1] for x in sk):.1f}")
cek("data normal: tidak ada peristiwa", per == [], str(len(per)))

rng = random.Random(2)
seri = [(i * 1000, titik_z(rng, 0, CMM_KES)) for i in range(100)] + [(i * 1000, titik_z(rng, 5, CMM_KES)) for i in range(100, 180)] + [(i * 1000, titik_z(rng, 0, CMM_KES)) for i in range(180, 400)]
sk, per = L.hitung(seri, CMM_KES)
st = [x[3] for x in sk]
cek("gangguan berat: skor turun sampai kritis", "kritis" in st, f"min={min(x[1] for x in sk):.1f}")
cek("setelah gangguan lewat: kembali sehat", st[-1] == "sehat", f"akhir={sk[-1][1]:.1f}")
jenis = [p[1] for p in per]
cek("peristiwa: ada status_berubah dan sinyal_tinggi", "status_berubah" in jenis and "sinyal_tinggi" in jenis, str(sorted(set(jenis))))
cek("tidak bolak-balik di dekat batas (perubahan status terbatas)", jenis.count("status_berubah") <= 6, str(jenis.count("status_berubah")))
cek("hasil sama untuk masukan yang sama (bisa diulang)", L.hitung(seri, CMM_KES) == (sk, per))
sk2, _ = L.hitung([(0, {"room_temp_c": 23.0}), (1000, titik_z(random.Random(3), 0, CMM_KES))], CMM_KES)
cek("titik tanpa sinyal kesehatan tidak ikut dihitung", len(sk2) == 1)

# ---------------------------------------------------------------- 2. endpoint
now = lambda: int(time.time() * 1000)
with TestClient(app) as c:
    tok = lambda u, p: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": u, "password": p}).json()["access_token"]}
    H, HV = tok("admin", "admin123"), tok("viewer", "viewer123")
    mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H).json()}
    cmm, con = mesin["CMM1"], mesin["CONTOUR1"]
    kirim = lambda mid, pts, h=H: c.post(f"/api/machines/{mid}/live-signals", json={"points": pts}, headers=h)
    live = lambda mid, **q: c.get(f"/api/machines/{mid}/live", params=q, headers=H).json()

    cek("pembersih retensi menyala saat server start", L._jalan["hidup"] is True)
    cek("tanpa token ditolak (401)", c.post(f"/api/machines/{cmm}/live-signals", json={"points": [{"t": 1, "values": {"a": 1}}]}).status_code == 401)
    cek("viewer tidak boleh mengirim (403)", kirim(cmm, [{"t": now(), "values": {"vibration_rms": 1.0}}], HV).status_code == 403)
    cek("viewer boleh membaca", c.get(f"/api/machines/{cmm}/live", headers=HV).status_code == 200)
    cek("mesin tidak ada: 404", kirim(99999, [{"t": now(), "values": {"a": 1}}]).status_code == 404 and c.get("/api/machines/99999/live", headers=H).status_code == 404)
    for nama, pts in [("nama sinyal tidak valid", [{"t": now(), "values": {"a b": 1}}]), ("waktu tidak terbaca", [{"t": "bukan waktu", "values": {"a": 1}}]),
                      ("waktu lebih dari 1 jam di depan", [{"t": now() + 2 * 3600 * 1000, "values": {"a": 1}}]), ("values kosong", [{"t": now(), "values": {}}]),
                      ("points kosong", []), ("terlalu banyak titik", [{"t": now() + i, "values": {"a": 1}} for i in range(2001)])]:
        cek(f"ditolak 422: {nama}", kirim(cmm, pts).status_code == 422)

    r = live(cmm)
    cek("sebelum ada data: tersedia=false dengan alasan, bukan angka karangan", r["tersedia"] is False and r["kesegaran"] == "tidak_tersedia" and r["alasan"], r.get("alasan", "")[:50])
    kirim(con, [{"t": now(), "values": {"air_pressure_mpa": 0.4}}])
    r = live(con)
    cek("hanya ada sinyal pendamping (tanpa sinyal kesehatan): tersedia=false dengan alasan", r["tersedia"] is False and "sinyal kesehatan" in r["alasan"], r.get("alasan", "")[:60])

    # 400 titik sehat, satu per detik, berakhir sekarang
    rng = random.Random(10); t_akhir = now()
    pts = [{"t": t_akhir - (399 - i) * 1000, "values": {**titik_z(rng, 0, CMM_UJI), "room_temp_c": 23.1}} for i in range(400)]
    x = kirim(cmm, pts)
    cek("kirim 400 titik: 201 dan jumlah tersimpan benar", x.status_code == 201 and x.json()["disimpan"] == 400)
    cek("kirim ulang titik yang sama: idempoten (tidak menggandakan)", kirim(cmm, pts).json()["disimpan"] == 400 and len(live(cmm, detik=3600)["skor"]["titik"]) == 400)
    r = live(cmm, detik=300)
    cek("data segar, status sehat, skor wajar", r["tersedia"] and r["kesegaran"] == "segar" and r["skor"]["status"] == "sehat" and r["skor"]["nilai"] >= 85, f"skor={r['skor']['nilai']} umur={r['umur_detik']}s")
    ks = {s["nama"]: s for s in r["sinyal"]}
    cek("sinyal kesehatan dan sinyal pendamping dibedakan", ks["vibration_rms"]["kesehatan"] and ks["room_temp_c"]["kesehatan"] is False)
    cek("parameter detik membatasi jendela", 295 <= len(r["skor"]["titik"]) <= 301, str(len(r["skor"]["titik"])))
    cek("rata-rata normal diambil dari signal_catalog (bukan nilai bawaan)", ks["vibration_rms"]["rata_normal"] == 1.0 and ks["pos_jitter_um"]["rata_normal"] == 0.9)
    mid_ms = r["skor"]["titik"][len(r["skor"]["titik"]) // 2][0]
    r2 = live(cmm, sejak=mid_ms)
    cek("polling `sejak`: hanya titik yang lebih baru", all(p[0] > mid_ms for p in r2["skor"]["titik"]) and 0 < len(r2["skor"]["titik"]) < len(r["skor"]["titik"]))
    cek("tren 24 jam kosong bila belum ada data selama itu", r["skor"]["tren"] is None)
    cek("waktu berformat ISO UTC dan sekarang_ms = waktu titik terakhir", r["waktu"].endswith("Z") and r["sekarang_ms"] == t_akhir)

    # gangguan: semua sinyal kesehatan naik 6 sd selama 90 detik setelah data sehat
    gang = [{"t": t_akhir + (i + 1) * 1000, "values": {n: mu + 6 * sd for n, (mu, sd, _u) in CMM_UJI.items()}} for i in range(90)]
    cek("kirim data gangguan", kirim(cmm, gang).status_code == 201)
    r = live(cmm, detik=600)
    jn = {p["jenis"] for p in r["peristiwa"]}
    cek("gangguan terbaca: skor turun dari sehat", r["skor"]["status"] in ("waspada", "kritis"), f"{r['skor']['status']} {r['skor']['nilai']}")
    cek("peristiwa status_berubah dan sinyal_tinggi muncul, yang terbaru di depan", {"status_berubah", "sinyal_tinggi"} <= jn and r["peristiwa"][0]["waktu"] >= r["peristiwa"][-1]["waktu"], str(sorted(jn)))

    # kesegaran: gateway mati -> titik terakhir lama (data CONTOUR berakhir 60 detik lalu)
    kirim(con, [{"t": now() - 60_000 - (19 - i) * 1000, "values": {"vibration_rms": 0.3, "pos_jitter_x_um": 0.9}} for i in range(20)])
    r = live(con)
    cek("data lebih tua dari batas usang: kesegaran=terlambat, umur dilaporkan", r["tersedia"] and r["kesegaran"] == "terlambat" and r["umur_detik"] > 15, f"{r['kesegaran']} {r['umur_detik']}s")
    cek("data CONTOUR memakai profil sinyal Contour (jitter x ikut skor)", any(s["nama"] == "pos_jitter_x_um" and s["kesehatan"] for s in r["sinyal"]))

    # tren 24 jam: buang gangguan, kirim titik sehat sekitar 24 jam sebelumnya -> tren mendekati 0 untuk kondisi yang sama
    os.environ["LIVE_RETENSI_JAM"] = "48"
    rng = random.Random(12); lalu = t_akhir - 24 * 3600 * 1000
    cek("kirim titik 24 jam lalu (+-5 menit)", kirim(cmm, [{"t": lalu + (i - 150) * 2000, "values": titik_z(rng, 0, CMM_UJI)} for i in range(300)]).status_code == 201)
    k = sqlite3.connect(os.environ["LIVE_STREAM_DB"]); k.execute("DELETE FROM live_sensor WHERE machine_code='CMM1' AND ts_ms > ?", (t_akhir,)); k.commit(); k.close()
    r = live(cmm)
    cek("tren 24 jam terisi dan mendekati nol untuk kondisi yang sama", r["skor"]["tren"] is not None and abs(r["skor"]["tren"]["nilai"]) < 3, str(r["skor"]["tren"]))

    # retensi
    os.environ["LIVE_RETENSI_JAM"] = "24"
    kirim(cmm, [{"t": now() - 30 * 3600 * 1000, "values": {"vibration_rms": 1.0}}])
    jml = lambda: (lambda k: (k.execute("SELECT COUNT(*) FROM live_sensor").fetchone()[0], k.close())[0])(sqlite3.connect(os.environ["LIVE_STREAM_DB"]))
    sebelum = jml(); n = L.bersihkan(); sesudah = jml()
    cek("retensi: titik lebih tua dari batas dihapus, titik baru tetap", n >= 1 and sesudah == sebelum - n and sesudah > 0, f"hapus {n}, sisa {sesudah}")
    cek("backend.db tidak ikut menampung data live", not sqlite3.connect(os.environ["BACKEND_DB"]).execute("SELECT name FROM sqlite_master WHERE name='live_sensor'").fetchall())
    cek("jalur lama /signals tetap ada (impor historis)", c.post(f"/api/machines/{cmm}/signals", json={"signals": [{"recorded_at": "2026-10-29T00:00:00Z", "signal_name": "x", "value_num": 1.0}]}, headers=H).status_code == 201)

# ---------------------------------------------------------------- 3. gateway simulator (tanpa jaringan)
rows = [("CMM1", "2026-10-30T00:10:00Z", "b", 2.0, None, "u"), ("CMM1", "2026-10-30T00:00:00Z", "a", 1.0, None, "u"), ("CMM1", "2026-10-30T00:00:00Z", "b", 3.0, None, "u"),
        ("CMM1", "2026-10-30T00:00:00Z", "teks", None, "RUN", None)]
tp = G.titik_dari_baris(rows)
cek("titik_dari_baris: dikelompokkan per waktu, urut, teks dilewati", tp == [{"a": 1.0, "b": 3.0}, {"b": 2.0}], str(tp))


class Jam:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t
    def tidur(self, d): self.t += d


def jalan(kirim_fn, titik, **kw):
    j = Jam(); log = []
    total = G.jalankan_live(kirim_fn, titik, jam=j, tidur=j.tidur, log=log.append, **kw)
    return total, log


T = [{"v": i} for i in range(10)]
terkirim = []
total, _ = jalan(lambda p: terkirim.extend(p) or True, T, sekali=True)
cek("gateway: semua titik terkirim tepat sekali, urut", total == 10 and [p["values"]["v"] for p in terkirim] == list(range(10)))
cek("gateway: cap waktu mengikuti jam nyata, satu per interval", [p["t"] for p in terkirim] == [int((1000 + i) * 1000) for i in range(10)], str([p["t"] for p in terkirim][:3]))
terkirim.clear()
jalan(lambda p: terkirim.extend(p) or True, T, sekali=True, per_tick=2, interval=1.0)
cek("gateway: per_tick=2 membagi interval (titik tiap 0,5 detik)", terkirim[1]["t"] - terkirim[0]["t"] == 500)
terkirim.clear()
_, log = jalan(lambda p: terkirim.extend(p) or True, T[:3], maks_tick=7)
cek("gateway: diputar ulang setelah kelanjutan habis", [p["values"]["v"] for p in terkirim] == [0, 1, 2, 0, 1, 2, 0] and any("diputar ulang" in x for x in log))

panggil = {"n": 0}; diterima = []


def kadang_mati(p):
    panggil["n"] += 1
    if panggil["n"] <= 3:
        return False                      # backend mati selama 3 tick
    diterima.extend(p); return True
jalan(kadang_mati, T, sekali=True)
cek("gateway: backend mati sebentar -> titik ditahan lalu terkirim semua, urut, tanpa ganda", [p["values"]["v"] for p in diterima] == list(range(10)))
cek("gateway: cap waktu asli dipertahankan saat kirim ulang", [p["t"] for p in diterima] == [int((1000 + i) * 1000) for i in range(10)])
_, log = jalan(lambda p: False, T, maks_tick=8, maks_penyangga=5)
cek("gateway: penyangga dibatasi, yang tertua dibuang", any("tertua dibuang" in x for x in log))

# ---------------------------------------------------------------- 4. ujung ke ujung lewat HTTP sungguhan
import uvicorn
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
th = threading.Thread(target=srv.run, daemon=True); th.start()
URL = f"http://127.0.0.1:{port}"
for _ in range(100):
    try:
        urllib.request.urlopen(URL + "/openapi.json", timeout=1); break
    except Exception:
        time.sleep(0.1)
tk = json.loads(urllib.request.urlopen(urllib.request.Request(URL + "/api/auth/login", data=b"username=admin&password=admin123", headers={"Content-Type": "application/x-www-form-urlencoded"})).read())["access_token"]
req = lambda p: json.loads(urllib.request.urlopen(urllib.request.Request(URL + p, headers={"Authorization": "Bearer " + tk})).read())
mid = {m["machine_code"]: m["machine_id"] for m in req("/api/machines")}["CMM1"]
k = sqlite3.connect(os.environ["LIVE_STREAM_DB"]); k.execute("DELETE FROM live_sensor"); k.commit(); k.close()
rng = random.Random(20)
titik = [titik_z(rng, 0, CMM_UJI) for _ in range(6)]
total = G.jalankan_live(G.buat_pengirim(URL, "admin", "admin123", mid), titik, interval=0.05, sekali=True)
r = req(f"/api/machines/{mid}/live?detik=60")
cek("ujung ke ujung: gateway -> HTTP -> live_stream.db -> /live", total == 6 and r["tersedia"] and len(r["skor"]["titik"]) == 6 and r["kesegaran"] == "segar", f"terkirim={total}, titik={len(r['skor']['titik'])}")
cek("gateway dengan sandi salah: mengembalikan False, tidak crash", G.buat_pengirim(URL, "admin", "salah-sandi", mid)([{"t": now(), "values": {"a": 1}}]) is False)
srv.should_exit = True
cek("gateway saat backend tak terjangkau: mengembalikan False, tidak crash", G.buat_pengirim("http://127.0.0.1:1", "admin", "admin123", mid)([{"t": now(), "values": {"a": 1}}]) is False)

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)