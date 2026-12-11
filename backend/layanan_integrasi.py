"""Layanan Integrasi Data Mesin (jalur 2): impor aliran MTConnect, simpan sinyal, dan bangun fitur dari data live.

Alur: live_stream.db (stream_client) --impor_stream--> machine_signals (backend.db) <--POST /signals-- sensor tambahan (sensor_simulator.py)
      machine_signals + riwayat dataset.db --fitur_live--> fitur per jendela 4 jam (logika bangun_fitur.py yang SAMA) --> prediksi.
Catatan jujur: yang disiarkan Agent MTConnect hanya sinyal 'mirip_xml'. Sinyal 'sensor_tambahan' (getaran, jitter, suhu, dst.) dan 'turunan_xml'
(cycle_time_ratio, rumusnya belum ditetapkan) dikirim lewat jalur sensor terpisah. Di sini jalur itu disimulasikan oleh sensor_simulator.py.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

import pandas as pd

from .db import DATASET_DB, ROOT

LIVE_DB = os.environ.get("LIVE_DB", os.path.join(ROOT, "live_stream.db"))
FMT = "%Y-%m-%dT%H:%M:%SZ"
INTERVAL = timedelta(minutes=10)


def _norm_ts(s):
    s = s.replace("Z", "")
    d = datetime.strptime(s.split(".")[0], "%Y-%m-%dT%H:%M:%S")
    return d.strftime(FMT)


def _katalog(machine_type):
    con = sqlite3.connect(DATASET_DB)
    try:
        return {r[0]: dict(origin=r[1], kind=r[2], item=r[3], unit=r[4]) for r in con.execute(
            "SELECT signal_name, origin, value_kind, xml_data_item_id, unit FROM signal_catalog WHERE machine_type=?", (machine_type,))}
    finally:
        con.close()


def _info_mesin(kode):
    con = sqlite3.connect(DATASET_DB)
    try:
        r = con.execute("SELECT machine_type, json_extract(metadata,'$.xml_device') FROM machines WHERE machine_id=?", (kode,)).fetchone()
        if not r:
            raise LookupError(f"Mesin {kode} tidak ada di dataset.db")
        st = con.execute("SELECT last_timestamp_utc FROM generator_state WHERE machine_id=?", (kode,)).fetchone()
        if st:
            return r[0], r[1], st[0]
        # Mesin simulasi turunan (CMM2, CONTOUR2) tidak punya generator_state: batas riwayatnya adalah data terakhir miliknya sendiri.
        akhir = con.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals WHERE machine_id=?", (kode,)).fetchone()
        return r[0], r[1], (akhir[0] if akhir else None)
    finally:
        con.close()


# ---------------------------------------------------------------- simpan sinyal
def simpan_sinyal(db, machine_id, rows):
    """rows: iterable (recorded_at, signal_name, value_num, value_text, unit). Idempoten (kunci mesin+waktu+sinyal)."""
    data = []
    for t, s, vn, vt, u in rows:
        q = "hilang" if (vn is None and vt == "UNAVAILABLE") else "ok"
        data.append((machine_id, _norm_ts(t), s, vn, vt, u, q))
    db.executemany("INSERT OR REPLACE INTO machine_signals(machine_id, recorded_at, signal_name, value_num, value_text, unit, data_quality_status) VALUES (?,?,?,?,?,?,?)", data)
    db.commit()
    return len(data)


# ---------------------------------------------------------------- impor stream
TOLERANSI_MASA_DEPAN = timedelta(hours=1)


def impor_stream(db, m, live_db=None):
    """Salin pengamatan baru dari live_stream.db ke machine_signals. Lanjut dari stream_checkpoints; aliran baru (instance_id berubah) mulai dari awal."""
    live_db = live_db or LIVE_DB
    if not os.path.exists(live_db):
        raise LookupError(f"{live_db} tidak ditemukan. Jalankan mock_agent.py dan stream_client.py dulu.")
    tipe, xml_dev, _ = _info_mesin(m["machine_code"])
    kat = _katalog(tipe)
    item_sigs = {}
    for s, v in kat.items():
        if v["origin"] == "mirip_xml" and v["item"]:
            item_sigs.setdefault(v["item"], []).append(s)
    for i in item_sigs:
        item_sigs[i].sort()
    lv = sqlite3.connect(live_db)
    try:
        devs = [m["machine_code"]] + ([xml_dev] if xml_dev else [])
        mark = ",".join("?" * len(devs))
        inst = lv.execute(f"SELECT instance_id FROM live_observations WHERE device IN ({mark}) ORDER BY received_at DESC, sequence DESC LIMIT 1", devs).fetchone()
        if not inst:
            return dict(baru=0, sinyal=0, catatan="tidak ada pengamatan untuk mesin ini di live_stream.db")
        inst = inst[0]
        cp = db.execute("SELECT instance_id, next_sequence FROM stream_checkpoints WHERE machine_id=?", (m["machine_id"],)).fetchone()
        dari = cp["next_sequence"] if cp and cp["instance_id"] == inst else 0
        obs = lv.execute(f"SELECT sequence, timestamp_utc, data_item_id, value FROM live_observations WHERE device IN ({mark}) AND instance_id=? AND sequence>=? ORDER BY sequence",
                         (*devs, inst, dari)).fetchall()
    finally:
        lv.close()
    rows, maks, abaikan, masa_depan = [], dari - 1, 0, 0
    batas_masa_depan = (datetime.now(timezone.utc) + TOLERANSI_MASA_DEPAN).strftime("%Y-%m-%dT%H:%M:%SZ")
    for seq, ts, item, val in obs:
        maks = max(maks, seq)
        if ts > batas_masa_depan:      # cap waktu lebih dari 1 jam di depan jam server: bukan data nyata (mis. agent simulasi berjalan 600x), jangan masuk ke dashboard
            masa_depan += 1
            continue
        sigs = item_sigs.get(item)
        if not sigs:
            abaikan += 1
            continue
        if len(sigs) == 1:
            s = sigs[0]
            if kat[s]["kind"] == "number":
                try:
                    rows.append((ts, s, float(val), None, kat[s]["unit"]))
                except (TypeError, ValueError):
                    rows.append((ts, s, None, val if val else "UNAVAILABLE", kat[s]["unit"]))
            else:
                rows.append((ts, s, None, val if val is not None else "", kat[s]["unit"]))
        else:
            parts = (val or "").split()
            for k, s in enumerate(sigs):
                try:
                    rows.append((ts, s, float(parts[k]), None, kat[s]["unit"]))
                except (IndexError, ValueError):
                    rows.append((ts, s, None, "UNAVAILABLE", kat[s]["unit"]))
    n = simpan_sinyal(db, m["machine_id"], rows)
    if obs:
        db.execute("INSERT INTO stream_checkpoints(machine_id, instance_id, next_sequence, updated_at) VALUES (?,?,?,?) ON CONFLICT(machine_id) DO UPDATE SET "
                   "instance_id=excluded.instance_id, next_sequence=excluded.next_sequence, updated_at=excluded.updated_at",
                   (m["machine_id"], inst, maks + 1, datetime.now(timezone.utc).isoformat()))
        db.commit()
    return dict(baru=len(obs), sinyal=n, diabaikan=abaikan, masa_depan=masa_depan, instance_id=inst, next_sequence=maks + 1)


# ---------------------------------------------------------------- fitur live
def _salin_kecil(tmp, mesin):
    tmp.execute("ATTACH ? AS src", (DATASET_DB,))
    for t in ("evidence_levels", "cause_groups", "machines", "repair_events", "scenario_log", "generator_run", "generator_config", "signal_catalog",
              "data_item_definitions", "xml_observations"):
        sql = tmp.execute("SELECT sql FROM src.sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
        if not sql:
            continue
        tmp.execute(sql[0])
        tmp.execute(f"INSERT INTO main.{t} SELECT * FROM src.{t}")
    sql = tmp.execute("SELECT sql FROM src.sqlite_master WHERE type='table' AND name='synthetic_signals'").fetchone()[0]
    tmp.execute(sql)


def fitur_live(db, m, batas=None):
    """Hitung fitur jendela dari riwayat (dataset.db) + sinyal live (machine_signals) dengan bangun_fitur.py. -> DataFrame (kolom ws + fitur), jendela lengkap saja.
    batas: ganti batas riwayat/live (untuk pengujian); bawaan = generator_state.last_timestamp_utc."""
    kode = m["machine_code"]
    tipe, _, last_ts = _info_mesin(kode)
    cut = batas or last_ts
    kat = _katalog(tipe)
    live = db.execute("SELECT recorded_at, signal_name, value_num, value_text, unit FROM machine_signals WHERE machine_id=? AND recorded_at>? ORDER BY recorded_at", (m["machine_id"], cut)).fetchall()
    if not live:
        raise LookupError("Belum ada sinyal live setelah batas riwayat. Jalankan impor stream dan sensor_simulator.py dulu.")
    xml_ts = [r["recorded_at"] for r in live if kat.get(r["signal_name"], {}).get("origin") == "mirip_xml"]
    sen_ts = [r["recorded_at"] for r in live if kat.get(r["signal_name"], {}).get("origin") != "mirip_xml"]
    if not xml_ts:
        raise LookupError("Belum ada sinyal dari stream MTConnect (jalankan impor stream).")
    if not sen_ts:
        raise LookupError("Belum ada sinyal sensor tambahan (jalankan sensor_simulator.py).")
    t_max = min(max(xml_ts), max(sen_ts))
    by_ts = {}
    for r in live:
        if r["recorded_at"] <= t_max:
            by_ts.setdefault(r["recorded_at"], {})[r["signal_name"]] = (r["value_num"], r["value_text"], r["unit"])
    ds = sqlite3.connect(DATASET_DB)
    try:
        cal = ds.execute("SELECT MAX(end_time_utc) FROM scenario_log WHERE machine_id=? AND type='kalibrasi_terjadwal' AND end_time_utc<=?", (kode, cut)).fetchone()[0]
        awal = cal or "0000"
        hist = ds.execute("SELECT machine_id, timestamp_utc, signal_name, value_num, value_text, unit, scenario_id, data_source, timestamp_raw FROM synthetic_signals "
                          "WHERE machine_id=? AND timestamp_utc>=? AND timestamp_utc<=?", (kode, awal, cut)).fetchall()
        state = {}
        for s, v in kat.items():
            if v["origin"] == "mirip_xml" and v["kind"] == "text":
                r = ds.execute("SELECT value_text FROM synthetic_signals WHERE machine_id=? AND signal_name=? AND timestamp_utc<=? ORDER BY timestamp_utc DESC LIMIT 1", (kode, s, cut)).fetchone()
                state[s] = r[0] if r else ""
    finally:
        ds.close()
    out_live = []
    for t in sorted(by_ts):
        for s in state:                                  # Events hanya dikirim saat berubah: isi dengan nilai terakhir
            if s in by_ts[t]:
                state[s] = by_ts[t][s][1]
            else:
                by_ts[t][s] = (None, state[s], kat[s]["unit"])
        for s, (vn, vt, u) in by_ts[t].items():
            if vn is None and vt is None:
                continue
            src = "sensor_tambahan" if kat.get(s, {}).get("origin") == "sensor_tambahan" else "xml_like"
            out_live.append((kode, t, s, vn, vt, u, None, src, None))
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "fitur_live.db")
        tmp = sqlite3.connect(path)
        _salin_kecil(tmp, kode)
        tmp.executemany("INSERT OR REPLACE INTO synthetic_signals VALUES (?,?,?,?,?,?,?,?,?)", hist + out_live)
        tmp.commit(); tmp.close()
        r = subprocess.run([sys.executable, os.path.join(ROOT, "bangun_fitur.py"), "--db", path, "--mesin", kode], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("bangun_fitur.py gagal: " + (r.stdout + r.stderr)[-800:])
        tmp = sqlite3.connect(path)
        batas_akhir = (datetime.strptime(t_max, FMT) + INTERVAL).strftime(FMT)
        f = pd.read_sql_query("SELECT window_start_utc ws, feature_name, feature_value FROM synthetic_features WHERE machine_id=? AND window_end_utc>? AND window_end_utc<=?",
                              tmp, params=(kode, cut, batas_akhir))
        tmp.close()
    if f.empty:
        raise LookupError("Belum ada satu jendela 4 jam yang lengkap pada data live.")
    X = f.pivot_table(index="ws", columns="feature_name", values="feature_value").reset_index().sort_values("ws").reset_index(drop=True)
    return X