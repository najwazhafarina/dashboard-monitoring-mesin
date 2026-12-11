"""Uji dua tambahan untuk grafik Health Pulse: (1) /live mengirim skor mentah (skor.titik_mentah) di samping skor yang dihaluskan,
(2) mesin simulasi turunan (CMM2, CONTOUR2) bisa mulai dari titik berbeda supaya kurvanya tidak kembar dengan mesin asal.
Memakai database sementara. Pemakaian dari folder magang_ahm:  python cek_denyut.py"""
import json
import os
import random
import sqlite3
import tempfile
import time

TMP = tempfile.mkdtemp()
os.environ["BACKEND_DB"] = os.path.join(TMP, "uji.db")
os.environ["LIVE_STREAM_DB"] = os.path.join(TMP, "live.db")
os.environ["DATASET_DB"] = os.path.join(TMP, "dataset_uji.db")
os.environ["MODEL_PEMANTAU"] = "0"

d = sqlite3.connect(os.environ["DATASET_DB"])
d.execute("CREATE TABLE machines(machine_id TEXT, machine_type TEXT, unit_name TEXT, metadata TEXT)")
d.executemany("INSERT INTO machines VALUES (?,?,?,?)", [("CMM1", "CMM", "CMM uji", "{}"), ("CONTOUR1", "Contour", "Contour uji", "{}")])
d.execute("CREATE TABLE signal_catalog(machine_type TEXT, signal_name TEXT, normal_mean REAL, normal_sd REAL, unit TEXT)")
d.execute("INSERT INTO signal_catalog VALUES ('CMM','vibration_rms',1.0,0.1,'mm/s')")
d.commit(); d.close()

from fastapi.testclient import TestClient
from backend import layanan_live as L, seed
from backend.main import app
import jalankan_live as JL
import sensor_simulator as G

seed.main()
hasil = []


def cek(nama, ok, info=""):
    hasil.append(bool(ok)); print(("LOLOS  " if ok else "GAGAL  ") + nama + (f"  [{info}]" if info else ""))


# ---------------------------------------------------------------- 1. skor mentah di /live
now = lambda: int(time.time() * 1000)
with TestClient(app) as c:
    H = {"Authorization": "Bearer " + c.post("/api/auth/login", data={"username": "admin", "password": "admin123"}).json()["access_token"]}
    mid = {m["machine_code"]: m["machine_id"] for m in c.get("/api/machines", headers=H).json()}["CMM1"]
    rng = random.Random(5)
    t_akhir = now()
    pts = [{"t": t_akhir - (299 - i) * 1000, "values": {"vibration_rms": 1.0 + rng.gauss(0.4, 0.5) * 0.1}} for i in range(300)]
    c.post(f"/api/machines/{mid}/live-signals", json={"points": pts}, headers=H)
    r = c.get(f"/api/machines/{mid}/live", params={"detik": 300}, headers=H).json()
    sk = r["skor"]
    cek("respons /live memuat skor.titik_mentah", "titik_mentah" in sk and len(sk["titik_mentah"]) > 0)
    cek("skor.titik_mentah sejajar dengan skor.titik (jumlah dan waktu sama)", len(sk["titik_mentah"]) == len(sk["titik"]) and [x[0] for x in sk["titik_mentah"]] == [x[0] for x in sk["titik"]], f"{len(sk['titik'])} titik")
    cek("semua nilai mentah berada di 0 sampai 100", all(0 <= x[1] <= 100 for x in sk["titik_mentah"]))
    sd = lambda xs: (sum((x - sum(xs) / len(xs)) ** 2 for x in xs) / len(xs)) ** 0.5
    cek("skor mentah lebih bergerak daripada skor yang dihaluskan (simpangan baku lebih besar)", sd([x[1] for x in sk["titik_mentah"]]) > sd([x[1] for x in sk["titik"]]), f"mentah={sd([x[1] for x in sk['titik_mentah']]):.2f} halus={sd([x[1] for x in sk['titik']]):.2f}")
    cek("skor.titik lama tidak berubah bentuknya: [waktu, nilai]", all(len(x) == 2 for x in sk["titik"]))
    cek("angka besar (skor.nilai) tetap skor yang dihaluskan", sk["nilai"] == round(sk["titik"][-1][1], 1), str(sk["nilai"]))
    r2 = c.get(f"/api/machines/{mid}/live", params={"detik": 300, "sejak": r["sekarang_ms"] - 5000}, headers=H).json()["skor"]
    cek("polling sejak: titik mentah ikut dibatasi sama seperti titik halus", len(r2["titik_mentah"]) == len(r2["titik"]) and len(r2["titik"]) <= 6, str(len(r2["titik"])))

# ---------------------------------------------------------------- 2. titik awal berbeda untuk mesin turunan
t = list(range(100))
cek("putar_awal: pecahan 0 tidak mengubah apa pun", G.putar_awal(t, 0) == t)
p = G.putar_awal(t, 0.35)
cek("putar_awal: mulai dari 35% dan menyambung dari awal", p[0] == 35 and p[-1] == 34 and p[65] == 0, f"{p[:3]}...{p[-2:]}")
cek("putar_awal: tidak ada titik yang hilang atau ganda", sorted(p) == t)
cek("putar_awal: daftar kosong aman", G.putar_awal([], 0.5) == [])
cek("putar_awal: pecahan mendekati 1 tetap dalam batas", sorted(G.putar_awal(t, 0.999)) == t)

k = JL.muat_konfigurasi(os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_agents.json"), env={})
cek("konfigurasi: empat mesin, port semua berbeda", sorted(k["mesin"]) == ["CMM1", "CMM2", "CONTOUR1", "CONTOUR2"] and len({m["port"] for m in k["mesin"].values()}) == 4)
pr = JL.susun_proses(k, py="PY", env={})
sensor = {p.nama: p.perintah for p in pr if p.nama.startswith("sensor_")}
cek("12 proses untuk 4 mesin", len(pr) == 12, str(len(pr)))
cek("mesin asal (CMM1, CONTOUR1) tanpa --mulai-pecahan", all("--mulai-pecahan" not in sensor[n] for n in ("sensor_CMM1", "sensor_CONTOUR1")))
cek("CMM2 dan CONTOUR2 dapat --mulai-pecahan berbeda", sensor["sensor_CMM2"][sensor["sensor_CMM2"].index("--mulai-pecahan") + 1] == "0.35" and sensor["sensor_CONTOUR2"][sensor["sensor_CONTOUR2"].index("--mulai-pecahan") + 1] == "0.65")

import subprocess, sys
for nilai in ("1.0", "-0.1"):
    z = subprocess.run([sys.executable, "sensor_simulator.py", "--mesin", "CMM2", "--live", "--mulai-pecahan", nilai], capture_output=True, text=True, timeout=60)
    cek(f"--mulai-pecahan {nilai} ditolak dengan pesan jelas", z.returncode == 2 and "mulai-pecahan" in z.stderr, z.stderr.strip().splitlines()[-1][:70] if z.stderr else "")

print(f"\nHasil: {sum(hasil)}/{len(hasil)} lolos")
raise SystemExit(0 if all(hasil) else 1)