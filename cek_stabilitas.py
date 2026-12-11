"""Uji stabilitas model (backend/layanan_stabilitas.py): PSI dari data live, penahanan penilaian, status alur model.
Memakai database sementara; data live dibaca dari live_stream.db (salinan sementara), waktu 'sekarang' diatur ke titik terakhir data.
Pemakaian dari folder magang_ahm:  python cek_stabilitas.py"""
import json, os, shutil, sqlite3, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
os.environ["MODEL_DIR"] = os.path.join(TMP, "models")
os.environ["MODEL_PEMANTAU"] = "0"
os.makedirs(os.environ["MODEL_DIR"])
for k in ("CMM1", "CONTOUR1", "CMM2", "CONTOUR2"):
    shutil.copy(os.path.join(HERE, "models", f"final_{k}.joblib"), os.environ["MODEL_DIR"])
LIVE = os.path.join(TMP, "live.db")
src = sqlite3.connect(os.path.join(HERE, "live_stream.db")); dst = sqlite3.connect(LIVE)
dst.execute("CREATE TABLE live_sensor (machine_code TEXT NOT NULL, ts_ms INTEGER NOT NULL, vals TEXT NOT NULL, PRIMARY KEY (machine_code, ts_ms)) WITHOUT ROWID")
for kode in ("CMM1", "CONTOUR2"):
    dst.executemany("INSERT INTO live_sensor VALUES (?,?,?)", src.execute("SELECT machine_code, ts_ms, vals FROM live_sensor WHERE machine_code=? ORDER BY ts_ms DESC LIMIT 5000", (kode,)).fetchall())
dst.commit(); src.close(); dst.close()
os.environ["LIVE_STREAM_DB"] = LIVE
from fastapi.testclient import TestClient
from backend import seed, layanan_stabilitas as st
from backend.main import app
seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))
H = {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "admin", "password": "admin123"}).json()["access_token"]}
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H).json()}
akhir = max(sqlite3.connect(LIVE).execute("SELECT MAX(ts_ms) FROM live_sensor").fetchone()[0], 0)
st._sekarang_ms = lambda: akhir + 2000
def ambil(kode, **q):
    return c.get(f"/api/machines/{mesin[kode]}/model-stability", headers=H, params=q)

r = ambil("CMM1", detik=60); d = r.json()
cek("endpoint menjawab 200", r.status_code == 200)
cek("ada angka PSI dan status", d["psi"] is not None and d["status"] in ("stabil", "waspada", "perlu_latih_ulang"), f"psi={d['psi']} status={d['status']}")
cek("deret per detik terisi", len(d["seri"]) >= 50, f"{len(d['seri'])} titik")
cek("sinyal terurut dari yang paling bergeser", d["sinyal"] == sorted(d["sinyal"], key=lambda x: -x["psi"]) and len(d["sinyal"]) >= 6)
cek("batas ikut pengaturan", d["batas"]["lewat"] == 0.25 and d["batas"]["waspada"] == 0.10)
cek("model aktif dan algoritma terbaca", d["model"] and d["model"]["algoritma"] == "random_forest", str(d["model"] and d["model"]["algoritma"]))
cek("alur model awal 'aktif' atau 'perlu_latih_ulang'", d["alur"]["tahap"] in ("aktif", "perlu_latih_ulang"), d["alur"]["tahap"])
cek("ada jadwal pemeriksaan (kunci tersedia)", "pemeriksaan_berikutnya" in d["alur"])
# polling ringan: hanya titik yang lebih baru
t_last = d["seri"][-1]["t"]
r2 = ambil("CMM1", detik=60, sejak=t_last - 3000).json()
cek("polling 'sejak' hanya memuat titik baru", 1 <= len(r2["seri"]) <= 4 and all(x["t"] > t_last - 3000 for x in r2["seri"]), f"{len(r2['seri'])} titik")
# penahanan
st._sekarang_ms = lambda: akhir + 120_000
cek("data terlambat -> ditahan, angka kosong", ambil("CMM1").json()["alasan_tahan"] == "data_terlambat" and ambil("CMM1").json()["psi"] is None)
st._sekarang_ms = lambda: akhir + 2000
import datetime as dt
minggu = int(dt.datetime(2026, 12, 13, 12, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
st._sekarang_ms = lambda: minggu
x = ambil("CMM1").json()
cek("hari Minggu -> luar jam operasi, ditahan", x["alasan_tahan"] == "luar_jam_operasi" and x["status"] == "ditahan" and x["psi"] is None, str(x["alasan_tahan"]))
st._sekarang_ms = lambda: akhir + 2000
cek("mesin tanpa data live -> tanpa_data", ambil("CMM2").json()["alasan_tahan"] == "tanpa_data")
cek("mesin tidak ada -> 404", c.get("/api/machines/99999/model-stability", headers=H).status_code == 404)
# data rusak
con = sqlite3.connect(LIVE)
rows = con.execute("SELECT ts_ms, vals FROM live_sensor WHERE machine_code='CMM1' ORDER BY ts_ms DESC LIMIT 4000").fetchall()
for ms, v in rows[::4]:
    j = json.loads(v); j["vibration_rms"] = 999.0
    con.execute("UPDATE live_sensor SET vals=? WHERE machine_code='CMM1' AND ts_ms=?", (json.dumps(j), ms))
con.commit(); con.close(); st._cache.clear()
y = ambil("CMM1").json()
cek("sensor rusak (25% titik) -> data_diragukan, tidak dinilai", y["alasan_tahan"] == "data_diragukan" and y["psi"] is None and y["porsi_rusak"] > 0.2, f"rusak={y.get('porsi_rusak')}")
# status alur dari registry dan pekerjaan
db = sqlite3.connect(os.environ["BACKEND_DB"])
db.execute("INSERT INTO model_retrain_jobs(machine_code, status, trigger, requested_by, started_at) VALUES ('CMM1','berjalan','uji','admin','2026-12-09T01:00:00+00:00')"); db.commit()
cek("ada pekerjaan berjalan -> sedang_dilatih", ambil("CMM1").json()["alur"]["tahap"] == "sedang_dilatih")
db.execute("UPDATE model_retrain_jobs SET status='selesai'"); db.commit()
db.execute("INSERT INTO model_registry(machine_code, jenis, version, file, status, trained_at, created_at) VALUES ('CMM1','risiko','kandidat-uji','x','kandidat','2026-12-09T01:00:00+00:00','2026-12-09T01:00:00+00:00')"); db.commit()
cek("ada kandidat -> kandidat_diuji", ambil("CMM1").json()["alur"]["tahap"] == "kandidat_diuji")
# izin
h2 = {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "viewer", "password": "viewer123"}).json()["access_token"]}
cek("izin prediction.lihat diperiksa (tanpa token ditolak)", c.get(f"/api/machines/{mesin['CMM1']}/model-stability").status_code in (401, 403))
print(f"\n{sum(hasil)} dari {len(hasil)} lolos"); raise SystemExit(0 if all(hasil) else 1)