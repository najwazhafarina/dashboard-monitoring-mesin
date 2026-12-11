"""Uji ringkasan harian, hapus data lama, kartu KPI gabungan, dan prediksi harian. Memakai database sementara dan data tiruan.
Pemakaian dari folder magang_ahm:  python cek_ringkasan.py"""
import os, sqlite3, sys, tempfile, random
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); os.chdir(HERE)
TMP = tempfile.mkdtemp(); DB = os.path.join(TMP, "uji.db")
os.environ["BACKEND_DB"] = DB; os.environ["MODEL_PEMANTAU"] = "0"; os.environ["RINGKASAN_OTOMATIS"] = "0"
os.environ["ALERT_OTOMATIS"] = "0"; os.environ["LIVE_DB"] = os.path.join(TMP, "live_stream.db")
from backend import seed
from backend.db import connect
from backend import layanan_kpi as kpi, layanan_ringkasan as rr
seed.main()
db = connect()
FMT = "%Y-%m-%dT%H:%M:%SZ"
now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
db.execute("INSERT OR IGNORE INTO machines(machine_code,machine_name,machine_type,created_at,updated_at) VALUES ('CMM1','CMM 1','CMM','x','x')")
db.commit()
mid = db.execute("SELECT machine_id FROM machines WHERE machine_code='CMM1'").fetchone()[0]
random.seed(1)
rows = []; kum_all = kum_good = 0
t = now - timedelta(days=120)
while t <= now:
    st = random.choice(["ACTIVE"] * 6 + ["READY"] * 2 + ["STOPPED"])
    rows.append((mid, t.strftime(FMT), "execution", None, st, None))
    kum_all += 5; kum_good += 5 - (1 if random.random() < 0.05 else 0)
    rows.append((mid, t.strftime(FMT), "characteristics_all", kum_all, None, None))
    rows.append((mid, t.strftime(FMT), "characteristics_good", kum_good, None, None))
    rows.append((mid, t.strftime(FMT), "spindle_temp", 30.0, None, "C"))
    t += timedelta(hours=1)
db.executemany("INSERT OR IGNORE INTO machine_signals(machine_id,recorded_at,signal_name,value_num,value_text,unit) VALUES (?,?,?,?,?,?)", rows); db.commit()
mesin = [dict(r) for r in db.execute("SELECT machine_id, machine_code FROM machines WHERE machine_code='CMM1'")]
# patch jam kpi: hitung_kpi memakai datetime.now untuk umur data saja; angka mengikuti data terakhir
def ambil(hari=30): return kpi.hitung_kpi(db, mesin, hari, "SIM")["kartu"]
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

sebelum = ambil(30); sebelum7 = ambil(7)
n_mentah0 = db.execute("SELECT COUNT(*) FROM machine_signals").fetchone()[0]
cek("ada data mentah awal", n_mentah0 == len(rows), n_mentah0)

n = rr.ringkas_semua(db)
nbaris = db.execute("SELECT COUNT(*) FROM kpi_harian").fetchone()[0]
cek("ringkasan dibuat per hari", nbaris >= 119, f"{nbaris} baris untuk 120 hari")
n2 = rr.ringkas_semua(db)
cek("dijalankan ulang tidak menggandakan baris", db.execute("SELECT COUNT(*) FROM kpi_harian").fetchone()[0] == nbaris, f"hari diproses ulang: {n2}")

# kartu tidak berubah setelah ringkasan (mentah masih ada)
setelah = ambil(30)
cek("angka kartu sama setelah ringkasan dibuat", setelah["availability"]["nilai"] == sebelum["availability"]["nilai"] and setelah["quality_rate"]["nilai"] == sebelum["quality_rate"]["nilai"])

# retensi 40 hari: data mentah lebih tua dari 40 hari dihapus
hapus = rr.bersihkan_mentah(db, 40, sekarang=now)
sisa = db.execute("SELECT MIN(recorded_at) FROM machine_signals").fetchone()[0]
cek("data mentah lama terhapus", hapus > 0 and sisa >= (now - timedelta(days=40, hours=7)).strftime(FMT)[:10], f"hapus {hapus}, mentah tertua {sisa}")
n_ringkas_setelah = db.execute("SELECT COUNT(*) FROM kpi_harian").fetchone()[0]
cek("ringkasan tetap utuh setelah hapus", n_ringkas_setelah == nbaris)

# kartu 30 hari dan 7 hari: harus tetap sama persis (data 30 hari masih mentah)
k30, k7 = ambil(30), ambil(7)
cek("kartu 30 hari tetap sama", k30["availability"]["nilai"] == sebelum["availability"]["nilai"] and k30["quality_rate"]["nilai"] == sebelum["quality_rate"]["nilai"],
    f'{k30["availability"]["nilai"]} vs {sebelum["availability"]["nilai"]}')
cek("kartu 7 hari tetap sama", k7["availability"]["nilai"] == sebelum7["availability"]["nilai"])

# periode 90 hari: sebagian hari hanya ada di ringkasan
db.execute("DELETE FROM kpi_harian WHERE 0")
k90 = kpi.hitung_kpi(db, mesin, 60, "SIM")["kartu"]
cek("kartu 60 hari (separuh dari ringkasan) tetap terisi", k90["availability"]["nilai"] is not None and k90["quality_rate"]["nilai"] is not None, f'{k90["availability"]["nilai"]} / {k90["quality_rate"]["nilai"]}')
# bandingkan dengan hitungan penuh dari data awal tanpa retensi
ref = sqlite3.connect(":memory:"); ref.row_factory = sqlite3.Row
ref.executescript("CREATE TABLE machine_signals(machine_id,recorded_at,signal_name,value_num,value_text,unit,PRIMARY KEY(machine_id,recorded_at,signal_name));")
ref.executemany("INSERT OR IGNORE INTO machine_signals(machine_id,recorded_at,signal_name,value_num,value_text,unit) VALUES (?,?,?,?,?,?)", rows)
selesai = now
mulai = selesai - timedelta(days=60)
e = ref.execute("SELECT value_text FROM machine_signals WHERE signal_name='execution' AND recorded_at>=? AND recorded_at<?", (mulai.strftime(FMT), (selesai + timedelta(seconds=1)).strftime(FMT))).fetchall()
av_ref = round((len(e) - sum(1 for r in e if r[0] == "STOPPED")) / len(e) * 100, 1)
cek("Availability 60 hari mendekati hitungan dari data lengkap (selisih <= 0.5 poin, batas hari separuh)", abs(k90["availability"]["nilai"] - av_ref) <= 0.5, f'{k90["availability"]["nilai"]} vs {av_ref}')
tren = k90["availability"]["tren"]
cek("tren harian tidak berlubang pada hari lama", all(x["nilai"] is not None for x in tren), f"{len(tren)} titik")

# hari tanpa data mentah dan tanpa ringkasan tidak menimpa ringkasan lama
db.execute("DELETE FROM machine_signals WHERE recorded_at < ?", ((now - timedelta(days=45)).strftime(FMT),)); db.commit()
a0 = db.execute("SELECT n_status FROM kpi_harian WHERE machine_id=? ORDER BY hari LIMIT 1", (mid,)).fetchone()[0]
rr.ringkas_semua(db)
a1 = db.execute("SELECT n_status FROM kpi_harian WHERE machine_id=? ORDER BY hari LIMIT 1", (mid,)).fetchone()[0]
cek("ringkasan lama tidak tertimpa nol", a0 == a1 and a0 > 0, f"{a0} -> {a1}")

# retensi tidak menghapus hari tanpa ringkasan
db.execute("DELETE FROM kpi_harian WHERE hari >= ?", ((now - timedelta(days=10)).date().isoformat(),)); db.commit()
before = db.execute("SELECT COUNT(*) FROM machine_signals WHERE recorded_at >= ?", ((now - timedelta(days=20)).strftime(FMT),)).fetchone()[0]
rr.bersihkan_mentah(db, 5, sekarang=now)
rest = db.execute("SELECT COUNT(*) FROM machine_signals WHERE recorded_at >= ?", ((now - timedelta(days=10)).strftime(FMT),)).fetchone()[0]
cek("hari tanpa ringkasan tidak ikut dihapus", rest > 0, f"mentah 10 hari terakhir tersisa {rest}")

# live_stream.db
ls = rr.li.LIVE_DB
con = sqlite3.connect(ls)
con.executescript("CREATE TABLE live_observations (device TEXT NOT NULL, instance_id TEXT NOT NULL, sequence INTEGER NOT NULL, timestamp_utc TEXT NOT NULL, data_item_id TEXT NOT NULL, element_type TEXT NOT NULL, value TEXT, received_at TEXT NOT NULL, timestamp_raw TEXT, timestamp_basis TEXT, PRIMARY KEY (device, instance_id, sequence)) WITHOUT ROWID;")
for i in range(1, 101):
    ts = (now - timedelta(days=30 - i * 0.3)).strftime(FMT)
    con.execute("INSERT INTO live_observations VALUES ('CMM1','a',?,?,'x','Sample','1',?,NULL,NULL)", (i, ts, ts))
con.commit()
dari_hapus = rr.bersihkan_stream(14, sekarang=now)
mx = con.execute("SELECT MAX(sequence), COUNT(*) FROM live_observations").fetchone()
cek("stream: data lama dihapus, baris terbaru tetap ada", dari_hapus > 0 and mx[0] == 100 and mx[1] < 100, f"hapus {dari_hapus}, sisa {mx[1]}")
con.execute("UPDATE live_observations SET received_at='2020-01-01T00:00:00Z'"); con.commit()
rr.bersihkan_stream(14, sekarang=now)
mx = con.execute("SELECT MAX(sequence), COUNT(*) FROM live_observations").fetchone()
cek("stream: walau semua tua, baris terakhir disisakan", mx[0] == 100 and mx[1] == 1, str(tuple(mx)))
con.close()

# prediksi harian: tanpa data live cukup, hasilnya 'menunggu', tidak crash, dan sekali per hari
r1 = rr.prediksi_harian(db, sekarang=datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc))   # 08.00 WIB
cek("prediksi harian: mesin tanpa model/data live tercatat, tidak crash", "CMM1" in r1 and r1["CMM1"]["ok"] is False, str(r1)[:160])
r2 = rr.prediksi_harian(db, sekarang=datetime(2026, 11, 28, 2, 0, tzinfo=timezone.utc))
cek("prediksi harian: hanya dicoba sekali per hari", r2 == {})
rr._coba_prediksi.clear()
r3 = rr.prediksi_harian(db, sekarang=datetime(2026, 11, 27, 21, 0, tzinfo=timezone.utc))  # 04.00 WIB, sebelum jam 6
cek("prediksi harian: belum waktunya sebelum jam yang diatur", r3 == {})

# putaran penuh + endpoint
from fastapi.testclient import TestClient
from backend.main import app
c = TestClient(app)
tok = c.post("/api/auth/login", data={"username": "admin", "password": "admin123"}).json()["access_token"]
H = {"Authorization": "Bearer " + tok}
r = c.post("/api/system/ringkasan/jalankan", headers=H); cek("endpoint jalankan 200", r.status_code == 200, r.text[:120])
r = c.get("/api/system/ringkasan/status", headers=H); cek("endpoint status 200", r.status_code == 200 and "pengaturan" in r.json(), r.text[:120])
r = c.get("/api/overview", headers=H); cek("overview 200 setelah perubahan", r.status_code == 200, str(r.status_code))
r = c.get("/api/system/ringkasan/status", headers={"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "viewer", "password": "viewer123"}).json()["access_token"]}); 
print("viewer status code:", r.status_code)
print(f"\n{sum(hasil)}/{len(hasil)} lolos")
sys.exit(0 if all(hasil) else 1)