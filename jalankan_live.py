"""Menyalakan seluruh aliran data live dengan SATU perintah, dan menyalakan ulang proses yang mati.

Per mesin:   mock_agent.py (--live --ulang)  ->  stream_client.py  ->  live_stream.db   (diimpor ke machine_signals oleh backend)
             sensor_simulator.py --live       ->  POST /live-signals (skor kondisi live)
Dari folder magang_ahm:
  python jalankan_live.py                    # backend harus sudah jalan (python -m uvicorn backend.main:app) dengan LIVE_IMPOR_INTERVAL=5
  python jalankan_live.py --backend          # sekalian menyalakan backend (satu proses, LIVE_IMPOR_INTERVAL=5 bila belum diisi)
  python jalankan_live.py --mesin CMM1       # hanya satu mesin
Pengaturan ada di live_agents.json (port tiap mesin, kecepatan, alamat backend). Untuk memakai Agent MTConnect ASLI: isi "url" mesin itu, mis. "http://192.168.1.20:5000".
Jika "url" diisi, mock_agent tidak dinyalakan untuk mesin itu; stream_client langsung membaca dari alamat tersebut. Tidak ada kode lain yang berubah.
Variabel lingkungan (menimpa berkas): LIVE_KECEPATAN, LIVE_BACKEND_URL, LIVE_USER, LIVE_PASSWORD (bawaan admin/admin123: akun contoh, ganti di production), LIVE_AGENTS_FILE.
Log tiap proses ada di folder log_live/. Ctrl+C menghentikan semuanya.
"""
import argparse
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BAWAAN = {"kecepatan": 600, "backend_url": "http://127.0.0.1:8000",
          "mesin": {"CMM1": {"port": 5000, "url": None, "offset_adaptor_jam": 0}, "CONTOUR1": {"port": 5001, "url": None, "offset_adaptor_jam": 0}}}
JEDA_MIN, JEDA_MAKS = 2.0, 30.0       # detik antar percobaan nyala ulang (naik dua kali lipat, maksimal 30)
STABIL_DETIK = 60.0                    # proses yang hidup sekian lama dianggap sehat: hitungan gagal beruntun diulang


def muat_konfigurasi(path=None, env=None):
    env = os.environ if env is None else env
    path = path or env.get("LIVE_AGENTS_FILE") or os.path.join(HERE, "live_agents.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            k = json.load(f)
    else:
        k = json.loads(json.dumps(BAWAAN))
    k.setdefault("kecepatan", BAWAAN["kecepatan"])
    k.setdefault("backend_url", BAWAAN["backend_url"])
    k.setdefault("mesin", {})
    if env.get("LIVE_KECEPATAN"):
        k["kecepatan"] = float(env["LIVE_KECEPATAN"])
    if env.get("LIVE_BACKEND_URL"):
        k["backend_url"] = env["LIVE_BACKEND_URL"]
    if not k["mesin"]:
        raise SystemExit("Tidak ada mesin di konfigurasi.")
    ports = [m.get("port") for m in k["mesin"].values() if not m.get("url")]
    if len(ports) != len(set(ports)) or any(not isinstance(p, int) for p in ports):
        raise SystemExit("Tiap mesin yang memakai mock_agent harus punya port sendiri (bilangan bulat) di konfigurasi.")
    return k


def url_agent(m):
    return (m.get("url") or f"http://127.0.0.1:{m['port']}").rstrip("/")


def server_hidup(url, timeout=2.0):
    """True bila ada server yang menjawab (jawaban galat HTTP pun berarti server hidup)."""
    try:
        urllib.request.urlopen(url, timeout=timeout)
        return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


class Proses:
    def __init__(self, nama, perintah, env=None, siap=None):
        self.nama, self.perintah, self.env, self.siap = nama, perintah, env, siap
        self.p, self.mulai_pada, self.coba_lagi_pada, self.gagal = None, 0.0, 0.0, 0

    def hidup(self):
        return self.p is not None and self.p.poll() is None


def susun_proses(k, py=sys.executable, mesin_dipilih=None, dengan_backend=False, env=None):
    env = os.environ if env is None else env
    user, sandi = env.get("LIVE_USER", "admin"), env.get("LIVE_PASSWORD", "admin123")
    daftar = []
    if dengan_backend:
        host_port = k["backend_url"].split("//", 1)[-1]
        host, _, port = host_port.partition(":")
        daftar.append(Proses("backend", [py, "-m", "uvicorn", "backend.main:app", "--host", host or "127.0.0.1", "--port", port or "8000"],
                             env={"LIVE_IMPOR_INTERVAL": env.get("LIVE_IMPOR_INTERVAL", "5")}))
    for kode, m in k["mesin"].items():
        if mesin_dipilih and kode not in mesin_dipilih:
            continue
        agent = url_agent(m)
        off = str(m.get("offset_adaptor_jam", 0))
        mulai = m.get("mulai", k.get("mulai"))      # "sekarang" = jam data agent mulai dari waktu nyata (UTC) dan berjalan 1x, jadi cap waktu KPI = hari ini
        if mulai == "sekarang":
            mulai, kec = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "1"
        else:
            kec = str(k["kecepatan"])
        if not m.get("url"):
            daftar.append(Proses(f"agent_{kode}", [py, "mock_agent.py", "--db", "dataset.db", "--mesin", kode, "--port", str(m["port"]), "--kecepatan", kec,
                                                   "--live", "--ulang", "--offset-adaptor-jam", off, *(["--mulai", mulai] if mulai else [])]))
        daftar.append(Proses(f"stream_{kode}", [py, "stream_client.py", "--url", agent, "--db", env.get("LIVE_DB", "live_stream.db"), "--offset-adaptor-jam", off],
                             siap=lambda a=agent: server_hidup(a + "/probe")))       # menunggu agent siap (mock_agent --live butuh sekitar setengah menit)
        awal = ["--mulai-pecahan", str(m["mulai_pecahan"])] if m.get("mulai_pecahan") else []     # mesin turunan mulai dari titik berbeda
        daftar.append(Proses(f"sensor_{kode}", [py, "sensor_simulator.py", "--mesin", kode, "--live", "--url", k["backend_url"], "--user", user, "--password", sandi, *awal],
                             siap=lambda u=k["backend_url"]: server_hidup(u + "/openapi.json")))
    return daftar


def putaran(daftar, sekarang, mulai=None, log=print, log_dir=None):
    """Satu putaran pengawasan: proses yang mati dijadwalkan nyala ulang dengan jeda yang naik bertahap; proses yang belum siap ditunggu.
    `mulai(proses) -> objek proses` bisa diganti untuk uji. Mengembalikan daftar nama proses yang dinyalakan pada putaran ini."""
    mulai = mulai or (lambda pr: _nyalakan(pr, log_dir))
    nyala = []
    for pr in daftar:
        if pr.hidup():
            if pr.gagal and sekarang - pr.mulai_pada >= STABIL_DETIK:
                pr.gagal = 0
            continue
        if pr.p is not None:                       # baru saja mati
            pr.gagal += 1
            jeda = min(JEDA_MAKS, JEDA_MIN * 2 ** (pr.gagal - 1))
            log(f"[{pr.nama}] berhenti (kode {pr.p.poll()}); dinyalakan ulang dalam {jeda:g} detik")
            pr.coba_lagi_pada, pr.p = sekarang + jeda, None
        if sekarang < pr.coba_lagi_pada:
            continue
        if pr.siap is not None and not pr.siap():
            continue
        pr.p = mulai(pr)
        pr.mulai_pada = sekarang
        nyala.append(pr.nama)
        log(f"[{pr.nama}] menyala")
    return nyala


def _nyalakan(pr, log_dir):
    os.makedirs(log_dir or os.path.join(HERE, "log_live"), exist_ok=True)
    f = open(os.path.join(log_dir or os.path.join(HERE, "log_live"), pr.nama + ".log"), "ab")
    env = {**os.environ, **(pr.env or {}), "PYTHONUNBUFFERED": "1"}      # supaya baris log langsung tertulis (tanpa ini log tertunda dan terlihat kosong padahal proses sehat)
    return subprocess.Popen(pr.perintah, cwd=HERE, stdout=f, stderr=subprocess.STDOUT, env=env)


def henti_semua(daftar):
    for pr in daftar:
        if pr.hidup():
            pr.p.terminate()
    t = time.time() + 8
    while time.time() < t and any(pr.hidup() for pr in daftar):
        time.sleep(0.2)
    for pr in daftar:
        if pr.hidup():
            pr.p.kill()


def cari_proses_lama(k, mesin_dipilih=None, dengan_backend=False):
    """Daftar proses sisa run sebelumnya: agent mesin atau backend yang sudah menjawab di alamatnya padahal kita belum menyalakan apa pun."""
    ada = []
    if dengan_backend and server_hidup(k["backend_url"].rstrip("/") + "/docs", timeout=1.0):
        ada.append(f"backend di {k['backend_url']}")
    for kode, m in k["mesin"].items():
        if mesin_dipilih and kode not in mesin_dipilih:
            continue
        if not m.get("url") and server_hidup(url_agent(m) + "/probe", timeout=1.0):
            ada.append(f"agent {kode} di port {m['port']}")
    return ada


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", action="store_true", help="sekalian menyalakan backend (satu proses) dengan LIVE_IMPOR_INTERVAL=5")
    ap.add_argument("--mesin", nargs="+", help="hanya mesin ini (bawaan: semua di live_agents.json)")
    ap.add_argument("--config", default=None, help="berkas konfigurasi (bawaan: live_agents.json)")
    a = ap.parse_args()
    k = muat_konfigurasi(a.config)
    daftar = susun_proses(k, mesin_dipilih=a.mesin, dengan_backend=a.backend)
    if not daftar:
        sys.exit("Tidak ada proses yang dinyalakan (nama mesin tidak cocok dengan konfigurasi?).")
    sisa = cari_proses_lama(k, a.mesin, a.backend)
    if sisa:
        print("Proses lama masih hidup (sisa dari menjalankan sebelumnya):")
        for x in sisa:
            print("  -", x)
        sys.exit("Matikan dulu semuanya (Windows: taskkill /F /IM python.exe), lalu jalankan lagi. Kalau tidak, data lama (misalnya agent 600x) ikut tercampur.")
    print(f"Menyalakan {len(daftar)} proses (kecepatan data {k['kecepatan']:g}x, backend {k['backend_url']}). Log: log_live/. Ctrl+C untuk berhenti.")
    if not a.backend:
        print("Catatan: backend harus sudah jalan, dengan LIVE_IMPOR_INTERVAL=5 supaya data agent masuk otomatis ke machine_signals.")
    try:
        while True:
            putaran(daftar, time.time())
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("Menghentikan semua proses ...")
    finally:
        henti_semua(daftar)


if __name__ == "__main__":
    main()