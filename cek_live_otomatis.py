"""Uji: impor otomatis data agent, mode --ulang mock_agent, skrip jalankan_live.py, keamanan production, dan satu tabel live disiapkan sekali.
Memakai database sementara dan agent tiruan kecil (bukan generator_live), jadi tidak butuh dataset.db lengkap.
Yang diuji ujung ke ujung: mock_agent (HTTP asli) -> stream_client.py (proses asli) -> live_stream.db -> impor otomatis di backend -> machine_signals -> /live.
Pemakaian dari folder magang_ahm:  python cek_live_otomatis.py   (sekitar 30 detik)"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
hasil = []


def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))


def port_bebas():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def jalankan(args, env_tambahan=None, timeout=60):
    env = {k: v for k, v in os.environ.items() if k not in ("BACKEND_ENV", "BACKEND_SECRET", "SEED_ADMIN_PASSWORD", "SEED_ADMIN_USERNAME", "SEED_ADMIN_EMAIL")}
    env.update(env_tambahan or {})
    return subprocess.run([sys.executable, *args], cwd=HERE, env=env, capture_output=True, text=True, timeout=timeout)


# =========================================================== 1. keamanan production
print("== 1. Keamanan production")
KUAT = "k" * 40
r = jalankan(["-c", "import backend.security"], {"BACKEND_ENV": "production"})
cek("production tanpa BACKEND_SECRET: ditolak menyala", r.returncode != 0 and "BACKEND_SECRET" in r.stderr)
r = jalankan(["-c", "import backend.security"], {"BACKEND_ENV": "production", "BACKEND_SECRET": "pendek"})
cek("production dengan kunci pendek: ditolak", r.returncode != 0)
r = jalankan(["-c", "import backend.security"], {"BACKEND_ENV": "production", "BACKEND_SECRET": "kunci-pengembangan-ganti-di-produksi-0123456789"})
cek("production dengan kunci bawaan pengembangan: ditolak", r.returncode != 0)
r = jalankan(["-c", "import backend.security"], {"BACKEND_ENV": "production", "BACKEND_SECRET": KUAT})
cek("production dengan kunci 40 karakter: boleh menyala", r.returncode == 0, r.stderr[-120:])
r = jalankan(["-c", "import backend.security"])
cek("mode biasa (tanpa BACKEND_ENV) tidak berubah: tetap menyala dengan kunci bawaan", r.returncode == 0)

dataset_kosong = os.path.join(TMP, "ds_kosong.db"); sqlite3.connect(dataset_kosong).close()


def jumlah_user(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0], [x[0] for x in c.execute("SELECT username FROM users")]
    finally:
        c.close()


db_dev = os.path.join(TMP, "dev.db")
r = jalankan(["-m", "backend.seed"], {"BACKEND_DB": db_dev, "DATASET_DB": dataset_kosong})
cek("seed mode biasa: akun contoh dibuat", r.returncode == 0 and jumlah_user(db_dev)[0] == 5, r.stderr[-150:])
db_prod = os.path.join(TMP, "prod.db")
r = jalankan(["-m", "backend.seed"], {"BACKEND_DB": db_prod, "DATASET_DB": dataset_kosong, "BACKEND_ENV": "production", "BACKEND_SECRET": KUAT})
cek("seed production tanpa SEED_ADMIN_PASSWORD: tidak ada akun, dan memberi petunjuk", r.returncode == 0 and jumlah_user(db_prod)[0] == 0 and "SEED_ADMIN_PASSWORD" in r.stdout, r.stderr[-150:])
r = jalankan(["-m", "backend.seed"], {"BACKEND_DB": db_prod, "DATASET_DB": dataset_kosong, "BACKEND_ENV": "production", "BACKEND_SECRET": KUAT, "SEED_ADMIN_PASSWORD": "pendek"})
cek("seed production dengan sandi admin pendek: ditolak", r.returncode != 0)
r = jalankan(["-m", "backend.seed"], {"BACKEND_DB": db_prod, "DATASET_DB": dataset_kosong, "BACKEND_ENV": "production", "BACKEND_SECRET": KUAT, "SEED_ADMIN_PASSWORD": "sandi-admin-yang-kuat-123", "SEED_ADMIN_USERNAME": "kepala"})
n, nama = jumlah_user(db_prod)
cek("seed production dengan SEED_ADMIN_PASSWORD: hanya administrator itu yang dibuat (tanpa akun contoh)", r.returncode == 0 and n == 1 and nama == ["kepala"], f"{n} {nama} {r.stderr[-100:]}")
r2 = jalankan(["-m", "backend.seed"], {"BACKEND_DB": db_prod, "DATASET_DB": dataset_kosong, "BACKEND_ENV": "production", "BACKEND_SECRET": KUAT, "SEED_ADMIN_PASSWORD": "sandi-admin-yang-kuat-123", "SEED_ADMIN_USERNAME": "kepala"})
cek("seed production diulang: aman (tidak ganda)", r2.returncode == 0 and jumlah_user(db_prod)[0] == 1)

# =========================================================== 2. mock_agent --ulang (logika waktu dan nomor urut)
print("\n== 2. mock_agent --ulang")
import mock_agent as MA
import stream_client as SC


def agen_uji(ulang, t_awal, langkah_data=5, kec=600.0, port=None, selaras=None):
    """Replay tanpa database: 5 cap waktu berjarak 10 menit, item 'cnt' (Samples) dan 'mode' (Events, hanya di awal)."""
    r = object.__new__(MA.Replay)
    r.mesin, r.tipe, r.ulang, r.buffer_size, r.kecepatan, r.instance, r.offset_jam = "CMM1", "CMM", ulang, 131072, kec, 4242, 0
    r.SELARAS = selaras     # uji memakai None agar putaran pendek; pembulatan 7 hari diuji tersendiri
    r.items = {"cnt": dict(element="Characteristics", category="Samples", sub=None, name="cnt", units=None, sigs=["characteristics_all"]),
               "mode": dict(element="ControllerMode", category="Events", sub=None, name="mode", units=None, sigs=["controller_mode"])}
    base = datetime(2026, 10, 29, 0, 0, 0, tzinfo=timezone.utc)
    stamps = [(base + timedelta(minutes=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(langkah_data)]
    r.obs = [(stamps[0], "mode", "AUTOMATIC")] + [(s, "cnt", str(10 + i)) for i, s in enumerate(stamps)]
    r.obs.sort(key=lambda o: o[0])
    r.ts_list = [o[0] for o in r.obs]
    r.n = len(r.obs)
    r.t0, r.t_end = MA.parse_ts(stamps[0]), MA.parse_ts(stamps[-1])
    r.periode = r._hitung_periode(stamps)
    r.start_data, r.start_real = r.t0, t_awal
    return r


r = agen_uji(True, 0)
cek("periode = rentang data + satu langkah (50 menit untuk 5 titik berjarak 10 menit)", r.periode == timedelta(minutes=50), str(r.periode))
semua = [r.obs_at(s) for s in range(1, 3 * r.n + 1)]
ts_naik = all(a[0] <= b[0] for a, b in zip(semua, semua[1:]))
cek("--ulang: cap waktu tidak pernah mundur melintasi 3 putaran", ts_naik)
cnt = [(ts, v) for ts, i, v in semua if i == "cnt"]
cek("--ulang: tidak ada cap waktu ganda untuk satu data item", len({ts for ts, _ in cnt}) == len(cnt), f"{len(cnt)} titik")
cek("--ulang: putaran ke-2 mulai tepat satu langkah setelah titik terakhir putaran ke-1", MA.parse_ts(r.obs_at(r.n + 1)[0]) - r.t_end == timedelta(minutes=10),
    str(MA.parse_ts(r.obs_at(r.n + 1)[0]) - r.t_end))
r.vnow = lambda: r.t_end                                    # tepat di akhir putaran 1
cek("--ulang: di akhir putaran 1, nomor urut terakhir = jumlah pengamatan", r.seq_terakhir() == r.n)
r.vnow = lambda: r.t_end + timedelta(minutes=10)            # satu langkah kemudian: awal putaran 2
cek("--ulang: satu langkah setelah akhir, putaran 2 sudah berjalan (nomor urut terus naik)", r.seq_terakhir() > r.n, str(r.seq_terakhir()))
r.vnow = lambda: r.t_end + 3 * r.periode
cek("--ulang: header konsisten (first<=last, next=last+1) setelah beberapa putaran", (lambda h: h["first"] <= h["last"] and h["next"] == h["last"] + 1 and h["last"] > 3 * r.n)(r.header()))
rs = agen_uji(True, 0, selaras=MA.Replay.SELARAS)
cek("periode dibulatkan ke kelipatan 7 hari (data 40 menit -> 7 hari)", rs.periode == timedelta(days=7), str(rs.periode))
awal2 = MA.parse_ts(rs.obs_at(rs.n + 1)[0]); awal1 = MA.parse_ts(rs.obs_at(1)[0])
cek("putaran ke-2 jatuh di jam dan hari-dalam-seminggu yang sama dengan putaran ke-1", awal2 - awal1 == timedelta(days=7) and awal2.weekday() == awal1.weekday() and awal2.time() == awal1.time(), f"{awal1} -> {awal2}")
r0 = agen_uji(False, 0)
r0.vnow = lambda: r0.t_end + timedelta(days=30)
cek("tanpa --ulang: perilaku lama tidak berubah (berhenti di pengamatan terakhir)", r0.seq_terakhir() == r0.n)

# =========================================================== 3. ujung ke ujung: mock_agent (HTTP) -> stream_client -> live_stream.db -> impor otomatis -> machine_signals
print("\n== 3. Ujung ke ujung dengan impor otomatis")
LIVE = os.path.join(TMP, "live_stream.db")
os.environ.update(BACKEND_DB=os.path.join(TMP, "uji.db"), LIVE_DB=LIVE, DATASET_DB=os.path.join(TMP, "dataset_uji.db"), MODEL_PEMANTAU="0", ALERT_OTOMATIS="0", LIVE_IMPOR_INTERVAL="0.5")
os.environ.pop("LIVE_STREAM_DB", None)
d = sqlite3.connect(os.environ["DATASET_DB"])
d.execute("CREATE TABLE machines(machine_id TEXT, machine_type TEXT, unit_name TEXT, metadata TEXT)")
d.executemany("INSERT INTO machines VALUES (?,?,?,?)", [("CMM1", "CMM", "CMM uji", "{}"), ("CONTOUR1", "Contour", "Contour uji", "{}")])
d.execute("CREATE TABLE generator_state(machine_id TEXT, last_timestamp_utc TEXT)")
d.execute("CREATE TABLE signal_catalog(machine_type TEXT, signal_name TEXT, origin TEXT, value_kind TEXT, xml_data_item_id TEXT, unit TEXT, normal_mean REAL, normal_sd REAL)")
d.executemany("INSERT INTO signal_catalog VALUES (?,?,?,?,?,?,?,?)", [("CMM", "characteristics_all", "mirip_xml", "number", "cnt", "", None, None),
                                                                  ("CMM", "controller_mode", "mirip_xml", "text", "mode", "", None, None)])
d.commit(); d.close()

from fastapi.testclient import TestClient
from backend import layanan_live as L, layanan_integrasi as LI, seed
from backend.db import connect
from backend.main import app

cek("satu file untuk semua data live: layanan_live memakai LIVE_DB yang sama dengan impor_stream dan stream_client", L._path_db() == LI.LIVE_DB == LIVE)
seed.main()
c = TestClient(app)
tok = c.post("/api/auth/login", data={"username": "admin", "password": "admin123"}).json()["access_token"]
H = {"Authorization": "Bearer " + tok}
mid = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H).json()}

# agent tiruan lewat handler HTTP asli mock_agent; kecepatan 600 = satu pengamatan per detik, jadi 5 titik habis dalam 5 detik lalu putar ulang
agen = agen_uji(True, time.time(), kec=600.0)
agen.start_real = time.time()
port = port_bebas()
srv = ThreadingHTTPServer(("127.0.0.1", port), MA.make_handler(agen))
threading.Thread(target=srv.serve_forever, daemon=True).start()

L.mulai_live()                                                # impor otomatis menyala (LIVE_IMPOR_INTERVAL=0.5)
cek("sebelum agent mengalirkan data: /live menyatakan tersedia=false dan menampilkan keadaan impor (bukan data palsu)",
    (lambda j: j["tersedia"] is False and "impor_otomatis" in j)(c.get(f"/api/machines/{mid['CMM1']}/live", headers=H).json()))

time.sleep(1.3)
g0 = (L.info_impor("CMM1")["terakhir"] or {})
cek("backend menyala sebelum stream_client: galat jelas (bukan 'no such table'), dan tidak mematikan pemicu", g0.get("ok") is False and "stream_client" in g0.get("galat", ""), str(g0)[:170])

proc = subprocess.Popen([sys.executable, "stream_client.py", "--url", f"http://127.0.0.1:{port}", "--db", LIVE, "--durasi", "14", "--jeda", "0.2"],
                        cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
masuk_sebelum_selesai = False
t_akhir = time.time() + 12
bd = connect()
while time.time() < t_akhir:
    n = bd.execute("SELECT COUNT(DISTINCT recorded_at) FROM machine_signals WHERE machine_id=? AND signal_name='characteristics_all'", (mid["CMM1"],)).fetchone()[0]
    if n >= 7:                                                 # lebih dari satu putaran (5 titik) sudah masuk selagi stream_client masih jalan
        masuk_sebelum_selesai = True
        break
    time.sleep(0.5)
cek("data agent masuk ke machine_signals OTOMATIS (tanpa memanggil /import-stream), dan terus bertambah melewati pergantian putaran", masuk_sebelum_selesai, f"{n} cap waktu")
keluar, _ = proc.communicate(timeout=30)
time.sleep(1.2)                                                # beri satu putaran impor lagi untuk sisa data
rows = bd.execute("SELECT recorded_at, value_num FROM machine_signals WHERE machine_id=? AND signal_name='characteristics_all' ORDER BY recorded_at", (mid["CMM1"],)).fetchall()
waktu = [r[0] for r in rows]
cek("machine_signals: cap waktu tersimpan unik dan naik terus (tidak mundur saat data diputar ulang)", len(waktu) == len(set(waktu)) and waktu == sorted(waktu) and len(waktu) >= 7, f"{len(waktu)} titik, {waktu[0]}..{waktu[-1]}")
cek("putaran ke-2 memakai cap waktu SETELAH putaran ke-1 (bukan menimpa)", len(waktu) > 5 and waktu[5] > waktu[4], f"{waktu[4] if len(waktu) > 4 else '-'} -> {waktu[5] if len(waktu) > 5 else '-'}")
modus = bd.execute("SELECT COUNT(*) FROM machine_signals WHERE machine_id=? AND signal_name='controller_mode' AND value_text='AUTOMATIC'", (mid["CMM1"],)).fetchone()[0]
cek("data item teks (Events) ikut masuk", modus >= 1, str(modus))
cp = bd.execute("SELECT next_sequence, updated_at FROM stream_checkpoints WHERE machine_id=?", (mid["CMM1"],)).fetchone()
cek("checkpoint maju sesuai nomor urut terakhir yang dibaca", cp is not None and cp["next_sequence"] > 6, str(dict(cp)) if cp else "tidak ada")
j = c.get(f"/api/machines/{mid['CMM1']}/live", headers=H).json()
ia = j.get("impor_otomatis") or {}
cek("/live menampilkan keadaan impor otomatis (ok=true, ada data baru)", (ia.get("terakhir") or {}).get("ok") is True and ia.get("interval_detik") == 0.5, json.dumps(ia)[:160])
wal = sqlite3.connect(LIVE).execute("PRAGMA journal_mode").fetchone()[0]
cek("live_stream.db memakai mode WAL (stream_client dan backend menulis/membaca bersamaan)", wal.lower() == "wal", wal)
cek("stream_client tidak melihat agent restart saat putaran berganti (instanceId tetap)", "instanceId berubah" not in keluar and "OUT_OF_RANGE" not in keluar, keluar[-200:])

# galat tidak mematikan pemicu
LI_LIVE_ASLI = LI.LIVE_DB
LI.LIVE_DB = os.path.join(TMP, "tidak_ada.db")
try:
    L.impor_sekali(bd)
    ok_galat = True
    g = L.info_impor("CMM1")["terakhir"]
except Exception as e:
    ok_galat, g = False, str(e)
finally:
    LI.LIVE_DB = LI_LIVE_ASLI
cek("live_stream.db hilang: impor_sekali mencatat galat dan tidak melempar", ok_galat and g and g["ok"] is False and "tidak ditemukan" in g["galat"], str(g)[:140])
L.impor_sekali(bd)
cek("setelah file ada lagi: impor pulih sendiri", L.info_impor("CMM1")["terakhir"]["ok"] is True)
cek("mesin tanpa pengamatan di stream (CONTOUR1) tidak menjadi galat", L.info_impor("CONTOUR1")["terakhir"]["ok"] is True, str(L.info_impor("CONTOUR1")["terakhir"])[:120])
L.henti_live()
time.sleep(1.0)
aktif = [t.name for t in threading.enumerate() if t.name in ("live-impor", "live-retensi")]
cek("henti_live menghentikan utas impor dan retensi", not aktif, str(aktif))
srv.shutdown()

# =========================================================== 4. tabel live disiapkan sekali
print("\n== 4. Penyiapan tabel live")
panggilan = []
asli = L.siapkan_tabel
L.siapkan_tabel = lambda: (panggilan.append(1), asli())[1]
L._siap.clear()
for _ in range(6):
    L._pastikan_tabel()
cek("6 kali _pastikan_tabel: siapkan_tabel hanya dijalankan sekali", len(panggilan) == 1, str(len(panggilan)))
os.remove(LIVE)
for ext in ("-wal", "-shm"):
    if os.path.exists(LIVE + ext):
        os.remove(LIVE + ext)
L._pastikan_tabel()
cek("file live hilang: tabel dibuat ulang otomatis", len(panggilan) == 2 and os.path.exists(LIVE), str(len(panggilan)))
L.siapkan_tabel = asli

# =========================================================== 5. jalankan_live.py
print("\n== 5. jalankan_live.py")
import jalankan_live as JL

k = JL.muat_konfigurasi(os.path.join(TMP, "tidak_ada.json"), env={})      # berkas tidak ada: yang diuji adalah konfigurasi bawaan, bukan isi live_agents.json milik pengguna
cek("konfigurasi bawaan: dua mesin, port berbeda, kecepatan 600", sorted(k["mesin"]) == ["CMM1", "CONTOUR1"] and k["kecepatan"] == 600 and k["mesin"]["CMM1"]["port"] != k["mesin"]["CONTOUR1"]["port"])
k2 = JL.muat_konfigurasi(os.path.join(HERE, "live_agents.json"), env={"LIVE_KECEPATAN": "60", "LIVE_BACKEND_URL": "http://10.0.0.5:9000"})
cek("variabel lingkungan menimpa berkas konfigurasi", k2["kecepatan"] == 60 and k2["backend_url"] == "http://10.0.0.5:9000")
tmp_cfg = os.path.join(TMP, "bentrok.json")
json.dump({"mesin": {"A": {"port": 5000}, "B": {"port": 5000}}}, open(tmp_cfg, "w"))
try:
    JL.muat_konfigurasi(tmp_cfg, env={}); bentrok = False
except SystemExit:
    bentrok = True
cek("dua mesin dengan port sama ditolak dengan pesan jelas", bentrok)
pr = JL.susun_proses(k, py="PY", env={})
nama = [p.nama for p in pr]
cek("susun_proses: tiap mesin dapat agent, stream_client, dan sensor_simulator", nama == ["agent_CMM1", "stream_CMM1", "sensor_CMM1", "agent_CONTOUR1", "stream_CONTOUR1", "sensor_CONTOUR1"], str(nama))
ag = next(p for p in pr if p.nama == "agent_CMM1").perintah
cek("agent dinyalakan dengan --live --ulang dan kecepatan dari konfigurasi", "--live" in ag and "--ulang" in ag and ag[ag.index("--kecepatan") + 1] == "600" and ag[ag.index("--port") + 1] == "5000", " ".join(ag))
kx = json.loads(json.dumps(k)); kx["mesin"]["CMM1"]["url"] = "http://192.168.1.20:5000"
prx = JL.susun_proses(kx, py="PY", env={})
cek("url Agent asli diisi: mock_agent tidak dinyalakan, stream_client membaca dari url itu", "agent_CMM1" not in [p.nama for p in prx] and "http://192.168.1.20:5000" in next(p for p in prx if p.nama == "stream_CMM1").perintah)
cek("--mesin memilih sebagian mesin saja", [p.nama for p in JL.susun_proses(k, py="PY", mesin_dipilih=["CONTOUR1"], env={})] == ["agent_CONTOUR1", "stream_CONTOUR1", "sensor_CONTOUR1"])
pb = JL.susun_proses(k, py="PY", dengan_backend=True, env={})
cek("--backend: backend menyala pertama dengan LIVE_IMPOR_INTERVAL=5 dan satu proses (tanpa --workers)", pb[0].nama == "backend" and pb[0].env == {"LIVE_IMPOR_INTERVAL": "5"} and "--workers" not in pb[0].perintah and "--reload" not in pb[0].perintah)
cek("akun sensor simulator dari LIVE_USER dan LIVE_PASSWORD", (lambda p: p[p.index("--user") + 1] == "uji" and p[p.index("--password") + 1] == "rahasia")(
    next(x for x in JL.susun_proses(k, py="PY", env={"LIVE_USER": "uji", "LIVE_PASSWORD": "rahasia"}) if x.nama == "sensor_CMM1").perintah))


class PalsuPopen:
    def __init__(self):
        self.kode = None

    def poll(self):
        return self.kode


jam = [100.0]
log = []
siap_agent = [False]
prs = [JL.Proses("agent", ["a"]), JL.Proses("stream", ["s"], siap=lambda: siap_agent[0])]
dibuat = []


def mulai_palsu(p):
    o = PalsuPopen(); dibuat.append((p.nama, jam[0])); return o


n1 = JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
cek("putaran 1: agent menyala, stream menunggu agent siap", n1 == ["agent"], str(n1))
siap_agent[0] = True; jam[0] += 1
n2 = JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
cek("agent siap: stream menyala", n2 == ["stream"], str(n2))
prs[0].p.kode = 1; jam[0] += 1                               # agent mati
n3 = JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
cek("agent mati: tidak langsung dinyalakan (ada jeda)", n3 == [] and any("berhenti" in x for x in log), str(log[-1]))
jam[0] += JL.JEDA_MIN + 0.1
n4 = JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
cek("setelah jeda: agent dinyalakan ulang otomatis", n4 == ["agent"], str(n4))
prs[0].p.kode = 1; jam[0] += 0.5
JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
jam[0] += JL.JEDA_MIN + 0.1
cek("mati lagi sebelum stabil: jeda naik dua kali lipat (belum dinyalakan setelah jeda pertama)", JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append) == [])
jam[0] += JL.JEDA_MIN * 2
cek("setelah jeda yang lebih panjang: dinyalakan lagi", JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append) == ["agent"])
jam[0] += JL.STABIL_DETIK + 1
JL.putaran(prs, jam[0], mulai=mulai_palsu, log=log.append)
cek("hidup stabil cukup lama: hitungan gagal beruntun diulang dari nol", prs[0].gagal == 0, str(prs[0].gagal))
cek("server_hidup: alamat yang tidak ada mengembalikan False tanpa melempar", JL.server_hidup("http://127.0.0.1:1/x", timeout=0.5) is False)
from http.server import BaseHTTPRequestHandler


class Jawab404(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404); self.end_headers()

    def log_message(self, *a):
        pass


p404 = port_bebas()
s404 = ThreadingHTTPServer(("127.0.0.1", p404), Jawab404)
threading.Thread(target=s404.serve_forever, daemon=True).start()
cek("server_hidup: server yang menjawab (walau 404) dianggap hidup", JL.server_hidup(f"http://127.0.0.1:{p404}/openapi.json", timeout=2) is True)
s404.shutdown()

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)