"""
Mock MTConnect Agent (permintaan #4 Pak Edwin). Memutar ulang sinyal 'mirip_xml' dari synthetic_signals
lewat HTTP dengan format MTConnectStreams seperti Agent asli, supaya klien streaming bisa dites tanpa mesin.

Pemakaian (dari folder magang_ahm, setelah jalankan_semua.py):
  python mock_agent.py --db dataset.db --mesin CMM1 --port 5000 --kecepatan 600
  python mock_agent.py --db dataset.db --mesin CMM1 --port 5000 --kecepatan 600 --live     # Live Mode: menyambung setelah data historis (perlu generator_live.py)
  python mock_agent.py --db dataset.db --mesin CMM1 --port 5000 --kecepatan 600 --live --ulang   # jalan terus: setelah data habis diputar ulang dengan waktu data TERUS MAJU
  lalu di terminal lain:  python stream_client.py --url http://localhost:5000

Endpoint (mirip Agent asli):
  /probe                              daftar data item mesin
  /current                            nilai terbaru tiap data item
  /sample?from=<seq>&count=<n>        pengamatan berurutan mulai nomor urut <seq> (maks count, default 100)
Header memuat instanceId, bufferSize, firstSequence, lastSequence, nextSequence.
'from' di luar buffer -> MTConnectError OUT_OF_RANGE (HTTP 404), sama seperti Agent asli.

Cara kerja:
  * Hanya sinyal origin 'mirip_xml' yang dilayani (sensor_tambahan datang dari jalur lain, bukan dari Agent).
  * Jam virtual: waktu data = --mulai + (detik nyata sejak start) x --kecepatan. kecepatan 600 = 10 menit data per detik nyata.
  * Seperti Agent asli: Samples (numerik) dicatat tiap pengamatan; Events (teks/hitungan) dicatat hanya saat nilainya BERUBAH
    (nilai awal tercatat sekali). Nomor urut naik satu per pengamatan.
  * Cap waktu Agent = timestamp_utc (UTC benar) secara bawaan. Dengan --offset-adaptor-jam -7 agent meniru adaptor CMM1 asli: jam WIB berlabel Z
    (UTC + 7 jam), supaya koreksi di stream_client.py (--offset-adaptor-jam -7) bisa diuji.
  * --ulang: setelah data habis, putaran berikutnya dimulai lagi dari awal tetapi cap waktu digeser sebesar satu periode (rentang data, dibulatkan ke atas ke kelipatan 7 hari supaya jam dan hari dalam seminggu tetap sejajar), jadi waktu data
    tidak pernah mundur, tidak ada cap waktu ganda, nomor urut terus naik, dan instanceId tetap (stream_client tidak melihat agent restart). Pola skenario yang sama akan muncul lagi.
  * Buffer melingkar bufferSize (default 131072, sama dengan CMM1.xml): urutan lama jatuh keluar buffer.
Catatan jujur: ini simulasi; urutan, ukuran buffer, dan aturan 'Events hanya saat berubah' mengikuti perilaku Agent MTConnect,
tetapi isi nilainya data dummy dari generator.
"""
import argparse
import bisect
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape, quoteattr

NS = "urn:mtconnect.org:MTConnectStreams:1.7"


def fmt(ts):
    return ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_ts(s):
    return datetime.strptime(s.replace("Z", ""), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def geser_ts(ts, delta):
    """Cap waktu teks 'YYYY-MM-DDTHH:MM:SSZ' digeser sebesar delta (timedelta), format sama."""
    return (parse_ts(ts) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


class Replay:
    def __init__(self, db, mesin, mulai, kecepatan, buffer_size, live=False, ulang=False):
        con = sqlite3.connect(db)
        row = con.execute("SELECT machine_type FROM machines WHERE machine_id=?", (mesin,)).fetchone()
        if not row:
            sys.exit(f"Mesin {mesin} tidak ada di tabel machines")
        self.mesin, self.tipe = mesin, row[0]
        self.ulang = ulang
        self.buffer_size = buffer_size
        self.kecepatan = kecepatan
        self.instance = int(time.time())
        # sinyal mirip_xml -> data_item_id; beberapa sinyal boleh berbagi satu id (Contour: x,y,z -> satu vektor 3D)
        sig2item = dict(con.execute("SELECT signal_name, xml_data_item_id FROM signal_catalog WHERE machine_type=? AND origin='mirip_xml'", (self.tipe,)))
        item_sigs = {}
        for s, i in sig2item.items():
            item_sigs.setdefault(i, []).append(s)
        for i in item_sigs:
            item_sigs[i].sort()          # path_position_x, _y, _z -> urutan x y z
        defs = {r[0]: r for r in con.execute(
            "SELECT data_item_id, element_type, category, sub_type, item_name, units FROM data_item_definitions WHERE machine_id=?", (mesin,))}
        self.items = {}
        for i in item_sigs:
            d = defs.get(i)
            self.items[i] = dict(element=d[1] if d else "Message", category=d[2] if d else "Events", sub=d[3] if d else None,
                                 name=d[4] if d else None, units=d[5] if d else None, sigs=item_sigs[i])
        marks = ",".join("?" * len(sig2item))
        if live:
            # Live Mode: sinyal yang MENYAMBUNG setelah data historis (generator_state.last_timestamp_utc), dari generator_live.py.
            # Bagian historisnya diverifikasi identik dengan database dulu, jadi kelanjutan tidak patah.
            import generator_live
            new, info = generator_live.LiveSource(db, mesin).verify_and_split()
            print(f"{mesin}: historis identik ({info['historis']} baris); kelanjutan live {info['baru']} baris dari {info['mulai']}")
            rows = sorted(((r[1], r[2], r[3], r[4]) for r in new if r[2] in sig2item), key=lambda r: r[0])
        else:
            rows = con.execute(f"SELECT timestamp_utc, signal_name, value_num, value_text FROM synthetic_signals "
                               f"WHERE machine_id=? AND signal_name IN ({marks}) ORDER BY timestamp_utc", (mesin, *sig2item)).fetchall()
        if not rows:
            sys.exit("Tidak ada sinyal mirip_xml untuk mesin ini. Jalankan generator_historis.py dulu.")
        self.t0 = parse_ts(rows[0][0])
        self.t_end = parse_ts(rows[-1][0])
        self.start_data = parse_ts(mulai) if mulai else self.t0
        self.start_real = time.time()
        by_ts = {}
        for ts, s, vn, vt in rows:
            by_ts.setdefault(ts, {})[s] = vt if vn is None else vn
        last = {}
        self.obs = []                       # tiap elemen: (ts_str, item_id, value)
        for ts in sorted(by_ts):
            vals = by_ts[ts]
            for i, meta in self.items.items():
                if not all(s in vals for s in meta["sigs"]):
                    continue
                v = [vals[s] for s in meta["sigs"]]
                if any(isinstance(x, str) for x in v):
                    val = next(x for x in v if isinstance(x, str))      # teks, termasuk UNAVAILABLE
                else:
                    val = " ".join(f"{x:.6g}" for x in v)
                if meta["category"] == "Samples" or last.get(i) != val:   # Events hanya saat berubah
                    self.obs.append((ts, i, val))
                last[i] = val
        self.ts_list = [o[0] for o in self.obs]
        self.n = len(self.obs)
        self.periode = self._hitung_periode(sorted(by_ts))
        print(f"{mesin}: {len(self.obs)} pengamatan, {len(self.items)} data item, data {rows[0][0]} .. {rows[-1][0]}" + (f"; diputar ulang tiap {self.periode}" if ulang else ""))

    SELARAS = timedelta(days=7)    # periode dibulatkan ke atas ke kelipatan ini, supaya jam dan hari-dalam-seminggu di putaran berikutnya tetap sejajar dengan aslinya (data punya pola harian dan mingguan). None = tanpa pembulatan.

    def _hitung_periode(self, daftar_ts):
        """Rentang data + satu langkah (selisih terkecil antar cap waktu; 10 menit bila hanya ada satu cap waktu), dibulatkan ke atas ke kelipatan SELARAS."""
        tt = [parse_ts(x) for x in daftar_ts]
        langkah = min((b - a for a, b in zip(tt, tt[1:]) if b > a), default=timedelta(minutes=10))
        p = (self.t_end - self.t0) + langkah
        if self.SELARAS:
            p = self.SELARAS * (-(-p // self.SELARAS))
        return p

    def vnow(self):
        t = self.start_data + timedelta(seconds=(time.time() - self.start_real) * self.kecepatan)
        return t if self.ulang else min(t, self.t_end)

    def seq_terakhir(self):
        """Nomor urut terakhir yang sudah 'terjadi' pada waktu data sekarang."""
        t = self.vnow()
        if not self.ulang:
            return bisect.bisect_right(self.ts_list, fmt(t)[:19] + "Z")
        if t < self.t0:
            return 0
        k = int((t - self.t0) / self.periode)
        return k * self.n + bisect.bisect_right(self.ts_list, fmt(t - k * self.periode)[:19] + "Z")

    def obs_at(self, seq):
        """Pengamatan bernomor urut seq (mulai 1): (cap waktu, data item, nilai). Pada putaran ke-k cap waktu digeser k periode."""
        k, i = divmod(seq - 1, self.n)
        ts, item, val = self.obs[i]
        return (geser_ts(ts, k * self.periode) if k else ts), item, val

    def header(self):
        last = self.seq_terakhir()
        first = max(1, last - self.buffer_size + 1) if last else 1
        return dict(first=first, last=last, next=last + 1)


def xml_header(r, h):
    return (f'<Header creationTime="{fmt(datetime.now(timezone.utc))}" sender="mock-agent" instanceId="{r.instance}" version="1.7.0.3" '
            f'bufferSize="{r.buffer_size}" nextSequence="{h["next"]}" firstSequence="{h["first"]}" lastSequence="{h["last"]}"/>')


def element(r, seq, ts, item, val):
    m = r.items[item]
    attrs = f'dataItemId="{item}"'
    if m["name"]:
        attrs += f' name={quoteattr(m["name"])}'
    attrs += f' sequence="{seq}"'
    if m["sub"]:
        attrs += f' subType="{m["sub"]}"'
    off = getattr(r, "offset_jam", 0)
    t_raw = parse_ts(ts) - timedelta(hours=off)          # offset -7: UTC + 7 jam, seperti adaptor CMM1 asli
    attrs += f' timestamp="{fmt(t_raw)}"'
    return m["category"], f'<{m["element"]} {attrs}>{escape(str(val))}</{m["element"]}>'


def streams_xml(r, h, entries):
    samples = [e[1] for e in entries if e[0] == "Samples"]
    events = [e[1] for e in entries if e[0] == "Events"]
    body = (f"<Samples>{''.join(samples)}</Samples>" if samples else "") + (f"<Events>{''.join(events)}</Events>" if events else "")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<MTConnectStreams xmlns="{NS}">{xml_header(r, h)}<Streams><DeviceStream name="{r.mesin}" uuid="{r.mesin}">'
            f'<ComponentStream component="Device" name="{r.mesin}" componentId="{r.mesin}">{body}</ComponentStream>'
            '</DeviceStream></Streams></MTConnectStreams>')


def error_xml(r, h, code, text):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<MTConnectError xmlns="urn:mtconnect.org:MTConnectError:1.7">{xml_header(r, h)}'
            f'<Errors><Error errorCode="{code}">{escape(text)}</Error></Errors></MTConnectError>')


def make_handler(r):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body):
            b = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            h = r.header()
            path = u.path.rstrip("/")
            if path == "/probe":
                items = "".join(
                    f'<DataItem id="{i}" category="{m["category"].upper()[:-1]}" type="{m["element"].upper()}"'
                    + (f' name={quoteattr(m["name"])}' if m["name"] else "") + (f' subType="{m["sub"]}"' if m["sub"] else "")
                    + (f' units="{m["units"]}"' if m["units"] else "") + "/>" for i, m in r.items.items())
                return self.send(200, '<?xml version="1.0" encoding="UTF-8"?>'
                                 f'<MTConnectDevices xmlns="urn:mtconnect.org:MTConnectDevices:1.7">{xml_header(r, h)}'
                                 f'<Devices><Device name="{r.mesin}" uuid="{r.mesin}"><DataItems>{items}</DataItems></Device></Devices></MTConnectDevices>')
            if path == "/current":
                latest = {}
                for k in range(h["last"], max(0, h["first"] - 1), -1):
                    ts, i, v = r.obs_at(k)
                    if i not in latest:
                        latest[i] = (k, ts, v)
                    if len(latest) == len(r.items):
                        break
                ent = [element(r, k, ts, i, v) for i, (k, ts, v) in sorted(latest.items(), key=lambda x: x[1][0])]
                return self.send(200, streams_xml(r, h, ent))
            if path == "/sample":
                try:
                    frm = int(q.get("from", h["first"]))
                    cnt = int(q.get("count", 100))
                except ValueError:
                    return self.send(400, error_xml(r, h, "INVALID_REQUEST", "from/count harus bilangan bulat"))
                if frm < h["first"] or frm > h["next"]:
                    return self.send(404, error_xml(r, h, "OUT_OF_RANGE", f"'from' harus antara {h['first']} dan {h['next']}"))
                end = min(h["last"], frm + cnt - 1)
                ent = [element(r, k, *r.obs_at(k)) for k in range(frm, end + 1)]
                return self.send(200, streams_xml(r, dict(h, next=end + 1), ent))
            self.send(404, error_xml(r, h, "UNSUPPORTED", "endpoint: /probe /current /sample"))
    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="dataset.db")
    ap.add_argument("--mesin", default="CMM1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--kecepatan", type=float, default=600.0, help="detik data per detik nyata (600 = 10 menit data per detik)")
    ap.add_argument("--mulai", default=None, help="waktu data awal, mis. 2026-09-01T00:00:00Z (default: awal data)")
    ap.add_argument("--buffer", type=int, default=131072)
    ap.add_argument("--live", action="store_true", help="Live Mode: layani data yang menyambung setelah data historis (bukan memutar ulang dari awal)")
    ap.add_argument("--ulang", action="store_true", help="jalan terus: setelah data habis, putar ulang dari awal dengan waktu data terus maju (bukan mundur)")
    ap.add_argument("--offset-adaptor-jam", type=int, default=0, help="tiru adaptor yang salah label zona waktu (CMM1 asli: -7). Bawaan 0 = UTC benar")
    a = ap.parse_args()
    r = Replay(a.db, a.mesin, a.mulai, a.kecepatan, a.buffer, a.live, a.ulang)
    r.offset_jam = a.offset_adaptor_jam
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(r))
    print(f"Mock Agent jalan di http://127.0.0.1:{a.port}  (/probe /current /sample)  Ctrl+C untuk berhenti")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()