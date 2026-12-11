"""
Klien streaming MTConnect: membaca /sample dari Agent (asli atau mock_agent.py) terus-menerus dan menyimpan ke SQLite.

Pemakaian:
  python stream_client.py --url http://localhost:5000 --db live_stream.db --durasi 30
  python stream_client.py --url http://<alamat-agent-asli>:5000 --dari-sekarang      # ke Agent sungguhan nanti

Tabel di --db (file TERPISAH dari dataset.db, supaya data training tidak tercampur data streaming):
  live_observations(device, instance_id, sequence, timestamp_utc, data_item_id, element_type, value, received_at, timestamp_raw, timestamp_basis)  PK (device, instance_id, sequence)
      timestamp_raw = cap waktu persis seperti dikirim agent; timestamp_utc = hasil koreksi; timestamp_basis = cara koreksinya
  live_gaps(device, instance_id, expected_from, resumed_at, lost, noted_at)   celah urutan (buffer Agent terlewat atau urutan loncat)
Perilaku yang ditangani:
  * lanjut dari nextSequence yang tersimpan (kalau klien dimatikan lalu dinyalakan lagi, tidak ada data ganda)
  * OUT_OF_RANGE (klien terlalu lambat, buffer Agent sudah menimpa urutan itu) -> catat celah di live_gaps, lompat ke firstSequence
  * instanceId berubah (Agent restart, urutan mulai lagi) -> dianggap aliran baru, nomor urut tidak dicampur
  * jaringan putus -> coba lagi dengan jeda yang makin lama (maks 30 detik)
  * zona waktu adaptor: agent CMM1 asli menyiarkan jam WIB berlabel Z (selisih 7 jam, lihat parse_xml.py). Untuk agent seperti itu jalankan dengan
    --offset-adaptor-jam -7 (aturan sama dengan parse_xml.py: UTC = cap waktu + offset). Bawaan 0 = cap waktu dianggap UTC benar.
    Nilai mentah selalu disimpan di timestamp_raw, jadi koreksi bisa dihitung ulang kalau aturannya ternyata berbeda.
"""
import argparse
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_observations (
    device TEXT NOT NULL, instance_id TEXT NOT NULL, sequence INTEGER NOT NULL,
    timestamp_utc TEXT NOT NULL, data_item_id TEXT NOT NULL, element_type TEXT NOT NULL, value TEXT,
    received_at TEXT NOT NULL,
    timestamp_raw TEXT, timestamp_basis TEXT,
    PRIMARY KEY (device, instance_id, sequence)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS live_gaps (
    device TEXT NOT NULL, instance_id TEXT NOT NULL, expected_from INTEGER NOT NULL, resumed_at INTEGER NOT NULL,
    lost INTEGER NOT NULL, noted_at TEXT NOT NULL
);
"""


def local(tag):
    return tag.rsplit("}", 1)[-1]


def fetch(url, timeout=10):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def parse(body):
    """-> (jenis_dokumen, header_dict, [(seq, ts, data_item_id, element_type, value)], device, error_code)"""
    root = ET.fromstring(body)
    kind = local(root.tag)
    hdr = next((e.attrib for e in root.iter() if local(e.tag) == "Header"), {})
    dev = next((e.attrib.get("name") for e in root.iter() if local(e.tag) == "DeviceStream"), None)
    err = next((e.attrib.get("errorCode") for e in root.iter() if local(e.tag) == "Error"), None)
    obs = []
    for e in root.iter():
        if "sequence" in e.attrib and "dataItemId" in e.attrib:
            obs.append((int(e.attrib["sequence"]), e.attrib.get("timestamp"), e.attrib["dataItemId"], local(e.tag), (e.text or "")))
    obs.sort()
    return kind, hdr, obs, dev, err


def normalisasi(ts, offset_jam):
    """(timestamp_utc, basis). Aturan sama dengan parse_xml.normalise_ts: UTC = cap waktu + offset jam."""
    if not ts:
        return ts, "kosong"
    if offset_jam == 0:
        return ts, "dianggap_utc"
    try:
        dt = datetime.strptime(ts.replace("Z", ""), "%Y-%m-%dT%H:%M:%S.%f") if "." in ts else datetime.strptime(ts.replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return ts, "tidak_valid"
    dt = dt + timedelta(hours=offset_jam)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z", f"dikoreksi_{offset_jam:+d}jam_adaptor"


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:5000")
    ap.add_argument("--db", default="live_stream.db")
    ap.add_argument("--durasi", type=float, default=0, help="berhenti setelah sekian detik (0 = terus sampai Ctrl+C)")
    ap.add_argument("--jeda", type=float, default=0.5, help="detik antar permintaan saat sudah menyusul data terbaru")
    ap.add_argument("--count", type=int, default=500)
    ap.add_argument("--offset-adaptor-jam", type=int, default=0, help="koreksi jam adaptor: UTC = cap waktu + offset (CMM1 asli: -7). Bawaan 0")
    ap.add_argument("--dari-sekarang", action="store_true", help="mulai dari nilai terbaru, bukan dari awal buffer")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    con = sqlite3.connect(a.db, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("PRAGMA journal_mode=WAL")      # satu klien per mesin menulis ke file yang sama, sementara backend membaca
    con.executescript(SCHEMA)
    kol = {r[1] for r in con.execute("PRAGMA table_info(live_observations)")}      # file lama (sebelum ada koreksi) dilengkapi kolomnya
    for c in ("timestamp_raw", "timestamp_basis"):
        if c not in kol:
            con.execute(f"ALTER TABLE live_observations ADD COLUMN {c} TEXT")
    con.commit()

    st, body = fetch(base + "/current")
    if st != 200:
        sys.exit(f"Agent tidak menjawab /current dengan benar (HTTP {st}): {body[:200]!r}")
    _, hdr, _, dev, _ = parse(body)
    inst = hdr["instanceId"]
    dev = dev or "?"
    row = con.execute("SELECT MAX(sequence) FROM live_observations WHERE device=? AND instance_id=?", (dev, inst)).fetchone()[0]
    if row is not None:
        nxt = row + 1
    elif a.dari_sekarang:
        nxt = int(hdr["lastSequence"])
    else:
        nxt = int(hdr["firstSequence"])
    print(f"Terhubung: device={dev} instanceId={inst} mulai dari urutan {nxt} (buffer {hdr['firstSequence']}..{hdr['lastSequence']})")

    t_end = time.time() + a.durasi if a.durasi else None
    backoff, total, n_gap = 1.0, 0, 0
    try:
        while t_end is None or time.time() < t_end:
            try:
                st, body = fetch(f"{base}/sample?from={nxt}&count={a.count}")
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                print(f"  jaringan putus ({e}); coba lagi {backoff:.0f} detik")
                time.sleep(backoff)
                backoff = min(30.0, backoff * 2)
                continue
            backoff = 1.0
            kind, h, obs, _, err = parse(body)
            if h.get("instanceId") and h["instanceId"] != inst:
                inst = h["instanceId"]
                nxt = int(h["firstSequence"])
                print(f"  instanceId berubah ke {inst} (Agent restart); aliran baru mulai dari urutan {nxt}")
                continue
            if err == "OUT_OF_RANGE":
                first = int(h["firstSequence"])
                con.execute("INSERT INTO live_gaps VALUES (?,?,?,?,?,?)", (dev, inst, nxt, first, max(0, first - nxt), now()))
                con.commit()
                n_gap += 1
                print(f"  OUT_OF_RANGE: urutan {nxt}..{first - 1} hilang (klien terlalu lambat); lompat ke {first}")
                nxt = first
                continue
            if kind != "MTConnectStreams":
                print(f"  jawaban tak terduga ({kind}, error={err}); coba lagi")
                time.sleep(a.jeda)
                continue
            if obs:
                if obs[0][0] != nxt:
                    con.execute("INSERT INTO live_gaps VALUES (?,?,?,?,?,?)", (dev, inst, nxt, obs[0][0], obs[0][0] - nxt, now()))
                    n_gap += 1
                t = now()
                rows = []
                for s, ts, i, el, v in obs:
                    ts_utc, basis = normalisasi(ts, a.offset_adaptor_jam)
                    rows.append((dev, inst, s, ts_utc, i, el, v, t, ts, basis))
                con.executemany("""INSERT OR IGNORE INTO live_observations (device, instance_id, sequence, timestamp_utc, data_item_id, element_type, value,
                                   received_at, timestamp_raw, timestamp_basis) VALUES (?,?,?,?,?,?,?,?,?,?)""", rows)
                con.commit()
                total += len(obs)
                nxt = obs[-1][0] + 1
            else:
                nxt = max(nxt, int(h.get("nextSequence", nxt)))
            if len(obs) < a.count:          # sudah menyusul data terbaru: tunggu sebentar
                time.sleep(a.jeda)
    except KeyboardInterrupt:
        pass
    print(f"Selesai: {total} pengamatan baru disimpan, {n_gap} celah tercatat, urutan berikutnya {nxt}. File: {a.db}")


if __name__ == "__main__":
    main()
