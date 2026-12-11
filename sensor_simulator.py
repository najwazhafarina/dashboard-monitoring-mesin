"""
Simulator gateway sensor tambahan (getaran, jitter, suhu ruang, kelembapan, tekanan udara, titik embun, probe, jarak stylus, cycle_time_ratio).
Agent MTConnect hanya menyiarkan sinyal 'mirip_xml'; sinyal di atas tidak ada di XML mesin (kata Pak Edwin: pakai data dummy), jadi dikirim lewat jalur
terpisah ke backend: POST /api/machines/{id}/signals. Nilainya dari generator_live.py (kelanjutan setelah data historis, identik dengan yang dilihat mock agent).
Pemakaian (backend harus sedang jalan):
  python sensor_simulator.py --mesin CMM1 --sampai-stream live_stream.db      # kirim sampai waktu data terakhir yang sudah masuk stream
  python sensor_simulator.py --mesin CMM1 --sampai 2026-10-29T16:00:00Z       # atau tentukan batas waktu sendiri
Aman diulang (backend menyimpan dengan kunci mesin+waktu+sinyal).

Mode LIVE (untuk skor kesehatan live di dashboard):
  python sensor_simulator.py --mesin CMM1 --live                 # satu titik per detik, jalan terus sampai Ctrl+C
  python sensor_simulator.py --mesin CONTOUR1 --live --interval 0.5 --per-tick 1
Nilainya kelanjutan generator_live (nyambung dengan dataset, beresolusi 10 menit), diputar dipercepat: satu titik data = satu langkah.
Cap waktu yang dikirim adalah waktu kirim (jam nyata), supaya dashboard melihatnya sebagai data yang sedang masuk. Setelah kelanjutan habis, diputar ulang dari awal.
Dikirim ke POST /api/machines/{id}/live-signals, endpoint yang sama yang nanti dipakai gateway sensor sungguhan. Backend tidak tahu datanya simulasi.
Bila backend mati sebentar, titik ditahan di penyangga dan dikirim ulang saat tersambung lagi (store-and-forward, seperti gateway asli).
Jalankan satu proses per mesin.
"""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import generator_live

HERE = os.path.dirname(os.path.abspath(__file__))


def http(url, data=None, token=None, form=False):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode(); headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode(); headers["Content-Type"] = "application/json"
    else:
        body = None
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code} dari {url}: {e.read().decode()[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"Tidak bisa terhubung ke {url} ({e.reason}). Jalankan backend dulu: python -m uvicorn backend.main:app")


def titik_dari_baris(rows):
    """Baris (mesin, waktu, sinyal, nilai, teks, satuan, ...) -> daftar {sinyal: nilai} per cap waktu data, urut waktu. Sinyal bernilai teks dilewati."""
    per = {}
    for r in rows:
        if r[3] is not None:
            per.setdefault(r[1], {})[r[2]] = float(r[3])
    return [per[t] for t in sorted(per)]


def putar_awal(titik, pecahan):
    """Memutar urutan titik supaya pemutaran dimulai dari `pecahan` (0 sampai kurang dari 1) panjang daftar, lalu menyambung dari awal.
    Dipakai agar mesin simulasi turunan (CMM2, CONTOUR2), yang kelanjutannya sama dengan mesin asalnya, tidak menampilkan kurva kembar."""
    if not titik or not pecahan:
        return titik
    awal = int(len(titik) * pecahan) % len(titik)
    return titik[awal:] + titik[:awal]


def jalankan_live(kirim, titik, interval=1.0, per_tick=1, sekali=False, maks_tick=None, jam=time.time, tidur=time.sleep, log=print, maks_penyangga=5000):
    """Mengirim titik satu per satu mengikuti jam nyata. `kirim(daftar_titik) -> bool` (True = diterima). Berhenti bila `sekali` dan titik habis, atau setelah `maks_tick`.
    Titik yang gagal terkirim ditahan di penyangga (paling banyak `maks_penyangga`, yang tertua dibuang) dan dicoba lagi pada tick berikutnya."""
    if not titik:
        raise ValueError("Tidak ada titik untuk dikirim")
    i, tick, putaran, penyangga, total = 0, 0, 0, [], 0
    mulai = jam()
    while maks_tick is None or tick < maks_tick:
        t0 = jam()
        for k in range(per_tick):
            if i >= len(titik):
                if sekali:
                    break
                i, putaran = 0, putaran + 1
                log(f"Kelanjutan habis, diputar ulang dari awal (putaran ke-{putaran + 1}).")
            penyangga.append({"t": int((t0 + k * interval / per_tick) * 1000), "values": titik[i]})
            i += 1
        if len(penyangga) > maks_penyangga:
            hilang = len(penyangga) - maks_penyangga
            penyangga = penyangga[hilang:]
            log(f"Penyangga penuh, {hilang} titik tertua dibuang.")
        sukses = True
        while penyangga and sukses:
            potong = penyangga[:2000]
            sukses = kirim(potong)
            if sukses:
                penyangga = penyangga[len(potong):]
                total += len(potong)
        if not sukses:
            log(f"Backend belum menerima; {len(penyangga)} titik ditahan dan dicoba lagi.")
        tick += 1
        if sekali and i >= len(titik) and not penyangga:
            break
        tidur(max(0.0, mulai + tick * interval - jam()))
    return total


def buat_pengirim(url, user, password, machine_id):
    """Pengirim HTTP untuk jalankan_live: login otomatis, masuk ulang bila token ditolak, dan tidak melempar galat jaringan (mengembalikan False)."""
    st = {"token": None}

    def login():
        body = urllib.parse.urlencode({"username": user, "password": password}).encode()
        req = urllib.request.Request(url + "/api/auth/login", data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=10) as r:
            st["token"] = json.loads(r.read())["access_token"]

    def kirim(points, ulang=True):
        try:
            if not st["token"]:
                login()
            req = urllib.request.Request(f"{url}/api/machines/{machine_id}/live-signals", data=json.dumps({"points": points}).encode(),
                                         headers={"Content-Type": "application/json", "Authorization": "Bearer " + st["token"]})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status == 201
        except urllib.error.HTTPError as e:
            if e.code == 401 and ulang:
                st["token"] = None
                return kirim(points, ulang=False)
            print(f"HTTP {e.code} dari backend: {e.read().decode()[:200]}")
            return e.code in (400, 422)     # data ditolak = dibuang (kalau ditahan terus, titik berikutnya ikut tertahan); galat izin/mesin = coba lagi
        except (urllib.error.URLError, OSError, KeyError, ValueError):
            return False
    return kirim


def main_live(a):
    tok = http(a.url + "/api/auth/login", {"username": a.user, "password": a.password}, form=True)["access_token"]
    mesin = {m["machine_code"]: m["machine_id"] for m in http(a.url + "/api/machines", token=tok)}
    if a.mesin not in mesin:
        sys.exit(f"Mesin {a.mesin} tidak ada di backend (ada: {sorted(mesin)})")
    con = sqlite3.connect(a.db)
    asal = dict(con.execute("SELECT s.signal_name, s.origin FROM signal_catalog s JOIN machines m ON m.machine_type=s.machine_type WHERE m.machine_id=?", (a.mesin,)))
    con.close()
    print(f"{a.mesin}: membangkitkan kelanjutan dari generator_live (sekitar setengah menit) ...")
    new, info = generator_live.LiveSource(a.db, a.mesin).verify_and_split()
    titik = titik_dari_baris([r for r in new if asal.get(r[2]) != "mirip_xml"])
    if a.mulai_pecahan:
        titik = putar_awal(titik, a.mulai_pecahan)
        print(f"Pemutaran dimulai dari {a.mulai_pecahan:.0%} kelanjutan (urutan diputar, tidak ada titik yang dibuang).")
    print(f"{len(titik)} titik sensor siap ({info['mulai']} sampai {info['akhir']}). Mengirim 1 titik per {a.interval / a.per_tick:g} detik ke {a.url}. Ctrl+C untuk berhenti.")
    try:
        total = jalankan_live(buat_pengirim(a.url, a.user, a.password, mesin[a.mesin]), titik, a.interval, a.per_tick, a.sekali)
    except KeyboardInterrupt:
        total = None
    print("Berhenti." if total is None else f"Selesai: {total} titik terkirim.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mesin", default="CMM1")
    ap.add_argument("--db", default=os.path.join(HERE, "dataset.db"))
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--user", default="admin"); ap.add_argument("--password", default="admin123")
    ap.add_argument("--sampai", default=None, help="kirim sinyal sampai waktu ini (UTC)")
    ap.add_argument("--sampai-stream", default=None, help="atau pakai waktu data terakhir di live_stream.db sebagai batas")
    ap.add_argument("--batch", type=int, default=5000)
    ap.add_argument("--live", action="store_true", help="mode live: kirim terus satu titik per --interval detik ke /live-signals")
    ap.add_argument("--interval", type=float, default=1.0, help="mode live: jarak antar pengiriman, detik")
    ap.add_argument("--per-tick", type=int, default=1, help="mode live: jumlah titik tiap pengiriman")
    ap.add_argument("--sekali", action="store_true", help="mode live: berhenti setelah kelanjutan habis (bawaan: diputar ulang terus)")
    ap.add_argument("--mulai-pecahan", type=float, default=0.0, help="mode live: mulai dari titik pada pecahan ini (0 sampai kurang dari 1) dari kelanjutan, supaya mesin turunan tidak sama kurvanya dengan mesin asal")
    a = ap.parse_args()
    if not 0.0 <= a.mulai_pecahan < 1.0:
        ap.error("--mulai-pecahan harus 0 sampai kurang dari 1")
    if a.live:
        return main_live(a)
    batas = a.sampai
    if a.sampai_stream:
        con = sqlite3.connect(a.sampai_stream)
        r = con.execute("SELECT MAX(timestamp_utc) FROM live_observations WHERE device=?", (a.mesin,)).fetchone()
        con.close()
        if not r or not r[0]:
            sys.exit(f"Tidak ada pengamatan untuk {a.mesin} di {a.sampai_stream}")
        batas = r[0].split(".")[0].rstrip("Z") + "Z"
    if not batas:
        sys.exit("Isi --sampai atau --sampai-stream")
    tok = http(a.url + "/api/auth/login", {"username": a.user, "password": a.password}, form=True)["access_token"]
    mesin = {m["machine_code"]: m["machine_id"] for m in http(a.url + "/api/machines", token=tok)}
    if a.mesin not in mesin:
        sys.exit(f"Mesin {a.mesin} tidak ada di backend (ada: {sorted(mesin)})")
    con = sqlite3.connect(a.db)
    asal = dict(con.execute("SELECT s.signal_name, s.origin FROM signal_catalog s JOIN machines m ON m.machine_type=s.machine_type WHERE m.machine_id=?", (a.mesin,)))
    con.close()
    print(f"{a.mesin}: membangkitkan kelanjutan dari generator_live (sekitar setengah menit) ...")
    new, info = generator_live.LiveSource(a.db, a.mesin).verify_and_split()
    rows = [r for r in new if asal.get(r[2]) != "mirip_xml" and r[1] <= batas]
    print(f"Mengirim {len(rows)} sinyal sensor ({info['mulai']} sampai {batas}) ke {a.url}")
    kirim = 0
    for i in range(0, len(rows), a.batch):
        chunk = [dict(recorded_at=r[1], signal_name=r[2], value_num=r[3], value_text=r[4], unit=r[5]) for r in rows[i:i + a.batch]]
        kirim += http(f"{a.url}/api/machines/{mesin[a.mesin]}/signals", {"signals": chunk}, token=tok)["disimpan"]
    print(f"Selesai: {kirim} sinyal tersimpan.")


if __name__ == "__main__":
    main()