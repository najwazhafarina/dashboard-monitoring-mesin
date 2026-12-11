"""Pengecek read-only: data live berhenti di bagian mana? Tidak mengubah apa pun.
Pemakaian dari folder utama:  python cek_status_live.py
Alur data:  agent (port 5000, ...) -> stream_client -> live_stream.db -> impor backend (tiap beberapa detik) -> machine_signals -> dashboard."""
import os, sqlite3, sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKEND_DB = os.environ.get("BACKEND_DB", os.path.join(ROOT, "backend.db"))
LIVE_DB = os.environ.get("LIVE_DB", os.path.join(ROOT, "live_stream.db"))
WIB = timedelta(hours=7)
SEKARANG = datetime.now(timezone.utc)


def dt(s):
    if not s:
        return None
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def wib(d):
    return "-" if d is None else (d + WIB).strftime("%d %b %Y %H:%M:%S WIB")


def umur(d):
    if d is None:
        return "-"
    m = int((SEKARANG - d).total_seconds() // 60)
    if m < 0:
        return f"{-m} menit di MASA DEPAN"
    return f"{m} menit lalu" if m < 180 else f"{m // 60} jam lalu" if m < 2880 else f"{m // 1440} hari lalu"


def buka(path):
    if not os.path.exists(path):
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)


masalah = []
print(f"Sekarang: {wib(SEKARANG)}\n")

# 1) live_stream.db: apakah agent -> stream_client menulis?
print("[1] Aliran dari agent (live_stream.db)")
ls = buka(LIVE_DB)
rows = []
if ls is None:
    print(f"    Berkas {LIVE_DB} belum ada.")
    masalah.append("stream_client belum pernah menulis. Cek log_live/agent_*.log dan log_live/stream_*.log, lalu pastikan jalankan_live.py masih berjalan.")
else:
    try:
        rows = ls.execute("SELECT device, instance_id, COUNT(*), MAX(sequence), MAX(timestamp_utc), MAX(received_at) FROM live_observations GROUP BY device, instance_id").fetchall()
    except sqlite3.OperationalError:
        rows = []
    if not rows:
        print("    Tabel live_observations kosong.")
        masalah.append("agent belum mengirim pengamatan. Cek log_live/agent_*.log (agent --live butuh sekitar setengah menit untuk siap) dan log_live/stream_*.log.")
    for dv, inst, n, seq, ts_data, ts_terima in rows:
        a, b = dt(ts_data), dt(ts_terima)
        print(f"    {dv:9s} {n:>8} pengamatan | data terbaru (cap waktu data): {wib(a)} ({umur(a)}) | terakhir diterima: {wib(b)} ({umur(b)})")
        if b and (SEKARANG - b) > timedelta(minutes=5):
            masalah.append(f"{dv}: tidak ada pengamatan baru yang diterima {umur(b)}. stream_client atau agent kemungkinan mati. Cek log_live/stream_{dv}.log.")
        elif a and (SEKARANG - a) > timedelta(hours=3):
            masalah.append(f"{dv}: pengamatan masih masuk, tetapi cap waktu datanya {umur(a)}. Bisa jadi sekarang di luar jam operasi (data simulasi hanya Senin-Sabtu pada jam operasi), atau agent memutar waktu yang tidak sejajar dengan hari ini.")
        elif a and a > SEKARANG + timedelta(hours=1):
            masalah.append(f"{dv}: cap waktu data ada di masa depan ({umur(a)}). Kecepatan agent 600x membuat jam data mendahului jam nyata. Pastikan \"mulai\": \"sekarang\" di live_agents.json (otomatis kecepatan 1x).")

# 2) impor backend: apakah live_stream.db tersalin ke machine_signals?
print("\n[2] Impor ke database backend (machine_signals)")
bk = buka(BACKEND_DB)
if bk is None:
    print(f"    Berkas {BACKEND_DB} belum ada.")
    masalah.append("backend.db tidak ditemukan. Jalankan dari folder utama dan nyalakan backend.")
else:
    ms = bk.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code").fetchall()
    for mid, kode in ms:
        r = bk.execute("SELECT MAX(recorded_at) FROM machine_signals WHERE machine_id=? AND signal_name='execution'", (mid,)).fetchone()[0]
        cp = bk.execute("SELECT next_sequence, updated_at FROM stream_checkpoints WHERE machine_id=?", (mid,)).fetchone()
        a = dt(r)
        info = f"status mesin terbaru: {wib(a)} ({umur(a)})"
        info += f" | impor terakhir menyalin: {wib(dt(cp[1]))} ({umur(dt(cp[1]))})" if cp else " | belum pernah mengimpor dari aliran"
        print(f"    {kode:9s} {info}")
        match = [x for x in rows if x[0] == kode]
        if match and (cp is None or (SEKARANG - dt(cp[1])) > timedelta(minutes=5)) and (SEKARANG - dt(match[0][5])) < timedelta(minutes=5):
            masalah.append(f"{kode}: pengamatan masuk ke live_stream.db, tetapi backend tidak menyalinnya. Pastikan backend jalan (jalankan_live.py --backend) dan LIVE_IMPOR_INTERVAL tidak 0.")

print("\nKesimpulan:")
if not masalah:
    print("    Aliran terlihat sehat. Kalau grafik masih belum sampai hari ini, muat ulang halaman dan cek apakah sekarang masih dalam jam operasi.")
else:
    for m in masalah:
        print("    -", m)
sys.exit(0 if not masalah else 1)