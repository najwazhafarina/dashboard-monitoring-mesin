"""
Uji integrasi data live (jalur 2). Pemakaian dari folder magang_ahm: python cek_integrasi.py  (sekitar 2-3 menit; memakai database sementara)
 1. Fitur dari jalur live SAMA dengan fitur dari pipeline penuh (riwayat dipotong 8 Okt 2026, sisanya diperlakukan sebagai sinyal live; Events hanya saat berubah).
 2. Mock agent (--live) + stream_client -> live_stream.db -> impor ke backend: nilai sama dengan generator_live, impor ulang tidak menggandakan.
 3. Sinyal sensor lewat endpoint POST /signals, lalu prediksi dari data live lewat API.
"""
import os, sys, time, socket, sqlite3, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
tmp = tempfile.mkdtemp(); os.environ["BACKEND_DB"] = os.path.join(tmp, "uji.db"); LIVE = os.path.join(tmp, "live_uji.db"); os.environ["LIVE_DB"] = LIVE
import pandas as pd
from fastapi.testclient import TestClient
from backend import seed, db as bdb, layanan_integrasi as li
from backend.main import app
import generator_live

hasil = []
def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))

seed.main()
con = bdb.connect()
c = TestClient(app)
H = {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "admin", "password": "admin123"}).json()["access_token"]}

print("\n== 1. Kesetaraan fitur jalur live dengan pipeline penuh ==")
for kode in ("CMM1", "CONTOUR1"):
    cut = "2026-10-08T00:00:00Z"
    m = con.execute("SELECT * FROM machines WHERE machine_code=?", (kode,)).fetchone()
    ds = sqlite3.connect(bdb.DATASET_DB); kat = li._katalog(li._info_mesin(kode)[0])
    rows = ds.execute("SELECT timestamp_utc, signal_name, value_num, value_text, unit FROM synthetic_signals WHERE machine_id=? AND timestamp_utc>? ORDER BY timestamp_utc", (kode, cut)).fetchall()
    prev, kirim = {}, []
    for t, s, vn, vt, u in rows:
        if kat[s]["origin"] == "mirip_xml" and kat[s]["kind"] == "text":
            if prev.get(s) == vt: continue
            prev[s] = vt
        kirim.append((t, s, vn, vt, u))
    li.simpan_sinyal(con, m["machine_id"], kirim)
    X = li.fitur_live(con, m, batas=cut)
    ref = pd.read_sql_query("SELECT window_start_utc ws, feature_name, feature_value v FROM synthetic_features WHERE machine_id=?", ds, params=(kode,))
    ref = ref[ref.ws.isin(X.ws) & (ref.feature_name != "days_since_calibration")]
    got = X.melt(id_vars="ws", var_name="feature_name", value_name="g").dropna()
    mm = ref.merge(got, on=["ws", "feature_name"], how="outer", indicator=True)
    both = mm[mm._merge == "both"]; d = (both.v - both.g).abs()
    cek(f"{kode}: {len(X)} jendela, {len(both)} nilai fitur identik dengan pipeline penuh", len(both) > 3000 and d.max() < 1e-6 and (mm._merge != "both").sum() == 0, f"selisih maks {d.max():.1e}")
    ds.close()
    con.execute("DELETE FROM machine_signals WHERE machine_id=?", (m["machine_id"],)); con.commit()

print("\n== 2. Mock agent (--live) -> stream_client -> impor ke backend ==")
def port_buka(p):
    s = socket.socket(); s.settimeout(0.5)
    try: s.connect(("127.0.0.1", p)); return True
    except OSError: return False
    finally: s.close()
PORT = 5077
agent = subprocess.Popen([sys.executable, "mock_agent.py", "--mesin", "CMM1", "--live", "--port", str(PORT), "--kecepatan", "7200"], cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(240):
        if port_buka(PORT): break
        time.sleep(1)
    cek("mock agent siap", port_buka(PORT))
    subprocess.run([sys.executable, "stream_client.py", "--url", f"http://127.0.0.1:{PORT}", "--db", LIVE, "--durasi", "20"], cwd=HERE, stdout=subprocess.DEVNULL)
finally:
    agent.terminate()
lv = sqlite3.connect(LIVE); n_obs, t_akhir = lv.execute("SELECT COUNT(*), MAX(timestamp_utc) FROM live_observations").fetchone(); lv.close()
cek("stream_client menyimpan pengamatan", n_obs > 100, f"{n_obs} pengamatan sampai {t_akhir}")
m1 = con.execute("SELECT * FROM machines WHERE machine_code='CMM1'").fetchone()
r = c.post(f"/api/machines/{m1['machine_id']}/import-stream", headers=H).json()
cek("impor pertama memasukkan sinyal", r["sinyal"] > 100, str(r))
r2 = c.post(f"/api/machines/{m1['machine_id']}/import-stream", headers=H).json()
cek("impor kedua tidak menggandakan (checkpoint)", r2["baru"] == 0 and r2["sinyal"] == 0, str(r2))
st = c.get(f"/api/machines/{m1['machine_id']}/stream-status", headers=H).json()
cek("stream-status memuat checkpoint", st["checkpoint"] and st["checkpoint"]["next_sequence"] == r["next_sequence"])
new, info = generator_live.LiveSource(bdb.DATASET_DB, "CMM1").verify_and_split()
ref = {(r[1], r[2]): (r[3], r[4]) for r in new}
got = con.execute("SELECT recorded_at, signal_name, value_num, value_text FROM machine_signals WHERE machine_id=?", (m1["machine_id"],)).fetchall()
salah = [g for g in got if (g["recorded_at"], g["signal_name"]) in ref and not (
    (g["value_num"] is not None and ref[(g["recorded_at"], g["signal_name"])][0] is not None and abs(g["value_num"] - ref[(g["recorded_at"], g["signal_name"])][0]) < 1e-3)
    or (g["value_text"] is not None and g["value_text"] == ref[(g["recorded_at"], g["signal_name"])][1]))]
cek("nilai hasil impor sama dengan generator_live", len(got) > 0 and not salah, f"{len(got)} nilai dicek, {len(salah)} beda")

print("\n== 3. Sensor tambahan + prediksi dari data live ==")
asal = dict(sqlite3.connect(bdb.DATASET_DB).execute("SELECT signal_name, origin FROM signal_catalog WHERE machine_type='CMM'").fetchall())
batas = t_akhir.split(".")[0].rstrip("Z") + "Z"
sen = [r for r in new if asal.get(r[2]) != "mirip_xml" and r[1] <= batas]
rr = c.post(f"/api/machines/{m1['machine_id']}/signals", headers=H, json={"signals": [dict(recorded_at=r[1], signal_name=r[2], value_num=r[3], value_text=r[4], unit=r[5]) for r in sen]})
cek("POST /signals menerima sinyal sensor", rr.status_code == 201 and rr.json()["disimpan"] == len(sen), f"{len(sen)} sinyal")
cek("POST /signals menolak sinyal tanpa nilai (422)", c.post(f"/api/machines/{m1['machine_id']}/signals", headers=H, json={"signals": [dict(recorded_at="2026-10-29T00:00:00Z", signal_name="x")]}).status_code == 422)
tek = {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "teknisi", "password": "teknisi123"}).json()["access_token"]}
cek("teknisi tidak boleh kirim sinyal (403)", c.post(f"/api/machines/{m1['machine_id']}/signals", headers=tek, json={"signals": [dict(recorded_at="2026-10-29T00:00:00Z", signal_name="x", value_num=1)]}).status_code == 403)
lat = c.get(f"/api/machines/{m1['machine_id']}/signals/latest", headers=tek).json()
cek("signals/latest memuat sinyal stream dan sensor", {"vibration_rms", "characteristics_all", "execution"} <= {x["signal_name"] for x in lat}, f"{len(lat)} sinyal")
t0 = time.time()
p = c.post(f"/api/machines/{m1['machine_id']}/predict", headers=tek, json={"sumber": "live"})
j = p.json()
cek("prediksi dari data live (201)", p.status_code == 201 and 0 <= j.get("prediction_score", -1) <= 1, p.text[:200] if p.status_code != 201 else f"jendela {j['window_start']}, skor {j['prediction_score']:.3f}, risiko {j['risk_level']}, {time.time()-t0:.0f} dtk")
cek("jendela prediksi ada di periode live (setelah 2026-10-28)", p.status_code == 201 and j["window_start"] > "2026-10-28T15:50:00Z")
cek("sumber tidak valid ditolak (422)", c.post(f"/api/machines/{m1['machine_id']}/predict", headers=tek, json={"sumber": "ngawur"}).status_code == 422)
print(f"\n{sum(hasil)} dari {len(hasil)} pemeriksaan lolos")
