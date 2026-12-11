"""Uji kartu KPI dashboard (/api/overview, blok `kpi`) dan pemuat data simulasi muat_demo.py. Memakai database sementara.
Angka di kartu dibandingkan dengan hitungan terpisah langsung dari tabel.
Pemakaian dari folder magang_ahm:  python cek_kpi.py"""
import os, sqlite3, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
DB = os.path.join(TMP, "uji.db")
os.environ["BACKEND_DB"] = DB
os.environ["MODEL_PEMANTAU"] = "0"
from fastapi.testclient import TestClient
from backend import seed
from backend.main import app

seed.main()
c = TestClient(app)
hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))
H = {r: {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": r, "password": r + "123"}).json()["access_token"]} for r in ("admin", "viewer")}
def sql(q, a=()):
    con = sqlite3.connect(DB); r = con.execute(q, a).fetchall(); con.commit(); con.close(); return r
def kpi(**p):
    r = c.get("/api/overview", headers=H["admin"], params=p); assert r.status_code == 200, r.text; return r.json()["kpi"]
mesin = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H["admin"]).json()}
cmm, con = mesin["CMM1"], mesin["CONTOUR1"]

print("\n== 1. Database kosong: tidak ada angka karangan")
k = kpi()
K = k["kartu"]
cek("enam kartu ada", set(K) == {"total_mesin", "normal", "perhatian", "kritis", "availability", "quality_rate"})
cek("Total Mesin tetap terisi (sama dengan jumlah mesin terdaftar)", K["total_mesin"]["nilai"] == len(mesin) and K["total_mesin"]["tersedia"])
cek("Normal/Perhatian/Kritis tidak tersedia dengan alasan", all(K[x]["tersedia"] is False and K[x]["nilai"] is None and "prediksi" in K[x]["alasan"] for x in ("normal", "perhatian", "kritis")))
cek("Availability tidak tersedia dengan alasan", K["availability"]["tersedia"] is False and "execution" in K["availability"]["alasan"])
cek("Quality Rate N/A dengan alasan", K["quality_rate"]["tersedia"] is False and K["quality_rate"]["alasan"].startswith("N/A"))
cek("tanpa data: kartu tidak punya perubahan dan tren", all(K[x]["perubahan"] is None and K[x]["tren"] is None for x in ("normal", "availability", "quality_rate")))
cek("label simulasi ada", "SIMULASI" in k["label_simulasi"])

print("\n== 2. Muat data simulasi (muat_demo.py)")
env = dict(os.environ)
r1 = subprocess.run([sys.executable, os.path.join(HERE, "muat_demo.py"), "--hari", "30", "--db", DB], capture_output=True, text=True, cwd=HERE, env=env)
cek("muat_demo.py selesai tanpa error", r1.returncode == 0, (r1.stdout + r1.stderr)[-200:])
n_sig, n_pred = sql("SELECT COUNT(*) FROM machine_signals")[0][0], sql("SELECT COUNT(*) FROM prediction_results")[0][0]
cek("sinyal dan prediksi masuk", n_sig > 10000 and n_pred > 100, (n_sig, n_pred))
r2 = subprocess.run([sys.executable, os.path.join(HERE, "muat_demo.py"), "--hari", "30", "--db", DB], capture_output=True, text=True, cwd=HERE, env=env)
cek("dijalankan ulang: tidak menggandakan data", sql("SELECT COUNT(*) FROM machine_signals")[0][0] == n_sig and sql("SELECT COUNT(*) FROM prediction_results")[0][0] == n_pred and r2.returncode == 0)
cek("tidak membuat peringatan dari prediksi masa lalu", sql("SELECT COUNT(*) FROM alerts")[0][0] == 0)

print("\n== 3. Semua kartu terisi dan cocok dengan hitungan terpisah")
k = kpi(hari=7)
K = k["kartu"]
cek("semua kartu tersedia", all(K[x]["tersedia"] for x in K))
selesai = datetime.fromisoformat(k["dasar_waktu"].replace("Z", "+00:00")); mulai = selesai - timedelta(days=7)
F = "%Y-%m-%dT%H:%M:%SZ"
ex = sql("SELECT value_text FROM machine_signals WHERE signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') AND recorded_at>=? AND recorded_at<=?", (mulai.strftime(F), selesai.strftime(F)))
av = round((len(ex) - sum(1 for x in ex if x[0] == "STOPPED")) / len(ex) * 100, 1)
cek("Availability = hitungan terpisah dari tabel sinyal", K["availability"]["nilai"] == av, (K["availability"]["nilai"], av))
q = sql("SELECT SUM(CASE WHEN signal_name='characteristics_all' THEN value_num END), SUM(CASE WHEN signal_name='characteristics_good' THEN value_num END) FROM machine_signals WHERE recorded_at>=? AND recorded_at<=?", (mulai.strftime(F), selesai.strftime(F)))[0]
cek("Quality Rate = jumlah baik / jumlah total", abs(K["quality_rate"]["nilai"] - round(q[1] / q[0] * 100, 2)) < 0.011, (K["quality_rate"]["nilai"], round(q[1] / q[0] * 100, 2)))
st = {"normal": 0, "perhatian": 0, "kritis": 0}
mp = {"sehat": "normal", "waspada": "perhatian", "kritis": "kritis"}
for mid in mesin.values():
    s = sql("SELECT health_status FROM prediction_results WHERE machine_id=? ORDER BY window_start DESC LIMIT 1", (mid,))[0][0]
    st[mp[s.lower()]] += 1
cek("Normal/Perhatian/Kritis = status prediksi terakhir tiap mesin", all(K[x]["nilai"] == st[x] for x in st), (st, {x: K[x]["nilai"] for x in st}))
cek("jumlah tiga kartu status + belum diprediksi = total mesin", K["normal"]["nilai"] + K["perhatian"]["nilai"] + K["kritis"]["nilai"] + K["total_mesin"]["tidak_tersedia"] == K["total_mesin"]["nilai"])
cek("tiap kartu (kecuali total) punya 7 titik tren harian berurutan", all(len(K[x]["tren"]) == 7 for x in ("normal", "perhatian", "kritis", "availability", "quality_rate")) and [t["tanggal"] for t in K["availability"]["tren"]] == sorted(t["tanggal"] for t in K["availability"]["tren"]))
cek("nilai tren Availability dan Quality Rate wajar (0-100)", all(t["nilai"] is None or 0 <= t["nilai"] <= 100 for x in ("availability", "quality_rate") for t in K[x]["tren"]))
pv = sql("SELECT value_text FROM machine_signals WHERE signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') AND recorded_at>=? AND recorded_at<?", ((mulai - timedelta(days=7)).strftime(F), mulai.strftime(F)))
av_prev = round((len(pv) - sum(1 for x in pv if x[0] == "STOPPED")) / len(pv) * 100, 1)
cek("perubahan Availability = periode ini dikurangi periode sebelumnya", K["availability"]["perubahan"] and abs(K["availability"]["perubahan"]["nilai"] - round(av - av_prev, 2)) < 0.011, (K["availability"]["perubahan"], round(av - av_prev, 2)))
cek("data dari dataset sudah lama: ditandai usang, bukan disembunyikan", k["kesegaran"]["usang"] is True and k["kesegaran"]["keterangan"])
k1 = kpi(hari=1)
cek("periode 1 hari: nilai dihitung dari 1 hari terakhir, tetapi deret tren tetap 7 hari", k1["periode"]["hari"] == 1 and k1["periode"]["hari_tren"] == 7 and len(k1["kartu"]["availability"]["tren"]) == 7 and k1["kartu"]["availability"]["tersedia"])
k30 = kpi(hari=30)["kartu"]
cek("periode 30 hari: 30 titik tren dan ada variasi status (bukan garis datar)", len(k30["normal"]["tren"]) >= 30 and len({t["nilai"] for t in k30["normal"]["tren"]} | {t["nilai"] for t in k30["kritis"]["tren"]} | {t["nilai"] for t in k30["perhatian"]["tren"]}) > 1,
    [(t["nilai"]) for t in k30["normal"]["tren"]])

print("\n== 4. Filter mesin dan parameter")
kc = kpi(machine_id=cmm)
cek("filter satu mesin: total 1 dan hanya CMM1", kc["kartu"]["total_mesin"]["nilai"] == 1 and kc["mesin"] == ["CMM1"])
e1 = sql("SELECT value_text FROM machine_signals WHERE machine_id=? AND signal_name='execution' AND value_text IN ('ACTIVE','READY','STOPPED') AND recorded_at>=? AND recorded_at<=?", (cmm, (selesai - timedelta(days=7)).strftime(F), selesai.strftime(F)))
cek("filter satu mesin: Availability dihitung dari mesin itu saja", kc["kartu"]["availability"]["nilai"] is not None and abs(kc["kartu"]["availability"]["nilai"] - round((len(e1) - sum(1 for x in e1 if x[0] == "STOPPED")) / len(e1) * 100, 1)) < 0.11)
cek("mesin tidak ada: 404", c.get("/api/overview", headers=H["admin"], params={"machine_id": 999}).status_code == 404)
cek("hari 0 dan 91 ditolak (422)", c.get("/api/overview?hari=0", headers=H["admin"]).status_code == 422 and c.get("/api/overview?hari=91", headers=H["admin"]).status_code == 422)
cek("viewer boleh melihat overview, tanpa login 401", c.get("/api/overview", headers=H["viewer"]).status_code == 200 and c.get("/api/overview").status_code == 401)
ov = c.get("/api/overview", headers=H["admin"], params={"machine_id": cmm}).json()
cek("blok lain overview ikut terfilter (jumlah mesin 1)", ov["ringkasan_mesin"]["jumlah_mesin"] == 1 and len(ov["kesehatan_mesin"]) == 1)

print("\n== 5. Kasus khusus")
# status: satu mesin waspada, satu kritis, pada waktu tertentu
sql("DELETE FROM prediction_results"); sql("DELETE FROM prediction_inputs")
now = datetime.now(timezone.utc).replace(microsecond=0)
def pred(mid, t, status):
    sql("INSERT INTO prediction_results(machine_id, window_start, predicted_at, prediction_score, risk_level, health_index, health_status, is_simulated, input_source) VALUES (?,?,?,?,?,?,?,1,'dataset')",
        (mid, t.strftime(F), t.strftime(F), .5, "SEDANG", 50, status))
pred(cmm, now - timedelta(days=9), "sehat"); pred(con, now - timedelta(days=9), "sehat"); pred(cmm, now - timedelta(days=5), "sehat"); pred(cmm, now - timedelta(days=1), "waspada")
pred(con, now - timedelta(days=6), "sehat"); pred(con, now - timedelta(hours=2), "kritis")
sql("DELETE FROM machine_signals")
K = kpi(hari=7)["kartu"]
cek("status campuran: Normal 0, Perhatian 1, Kritis 1", (K["normal"]["nilai"], K["perhatian"]["nilai"], K["kritis"]["nilai"]) == (0, 1, 1), (K["normal"]["nilai"], K["perhatian"]["nilai"], K["kritis"]["nilai"]))
cek("perubahan dibanding 7 hari lalu: Kritis +1, Perhatian +1, Normal -2 (dulu keduanya sehat)", K["kritis"]["perubahan"]["nilai"] == 1 and K["perhatian"]["perubahan"]["nilai"] == 1 and K["normal"]["perubahan"]["nilai"] == -2, K["normal"]["perubahan"])
cek("data segar (prediksi 2 jam lalu): tidak ditandai usang", kpi()["kesegaran"]["usang"] is False)
cek("tanpa sinyal tetap tidak ada angka palsu untuk Availability dan Quality Rate", K["availability"]["tersedia"] is False and K["quality_rate"]["tersedia"] is False)
# counter kumulatif: naik terus; per interval total naik 10, baik naik 9 -> 90%
t0 = now - timedelta(hours=10)
for i in range(30):
    t = (t0 + timedelta(minutes=10 * i)).strftime(F)
    sql("INSERT INTO machine_signals(machine_id, recorded_at, signal_name, value_num) VALUES (?,?,?,?)", (cmm, t, "characteristics_all", 1000 + 10 * i))
    sql("INSERT INTO machine_signals(machine_id, recorded_at, signal_name, value_num) VALUES (?,?,?,?)", (cmm, t, "characteristics_good", 900 + 9 * i))
qr = kpi(machine_id=cmm)["kartu"]["quality_rate"]
cek("counter kumulatif dikenali: Quality Rate 90% (bukan 90/100 dari angka mentah)", qr["tersedia"] and abs(qr["nilai"] - 90.0) < 0.01 and qr["total_karakteristik"] == 290, qr["nilai"])
# total nol
sql("DELETE FROM machine_signals WHERE signal_name LIKE 'characteristics%'")
for i in range(3):
    t = (t0 + timedelta(minutes=10 * i)).strftime(F)
    sql("INSERT INTO machine_signals(machine_id, recorded_at, signal_name, value_num) VALUES (?,?,?,0)", (cmm, t, "characteristics_all"))
    sql("INSERT INTO machine_signals(machine_id, recorded_at, signal_name, value_num) VALUES (?,?,?,0)", (cmm, t, "characteristics_good"))
cek("total karakteristik nol: N/A, tidak dibagi nol", kpi(machine_id=cmm)["kartu"]["quality_rate"]["tersedia"] is False)
# UNAVAILABLE tidak dihitung
for i, s in enumerate(["ACTIVE", "ACTIVE", "STOPPED", "UNAVAILABLE", "UNAVAILABLE"]):
    sql("INSERT INTO machine_signals(machine_id, recorded_at, signal_name, value_text) VALUES (?,?,?,?)", (cmm, (t0 + timedelta(minutes=10 * i)).strftime(F), "execution", s))
av = kpi(machine_id=cmm)["kartu"]["availability"]
cek("Availability: STOPPED 1 dari 3 interval terhitung = 66.7% (UNAVAILABLE diabaikan)", av["nilai"] == 66.7 and av["jumlah_interval"] == 3, av["nilai"])

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)
