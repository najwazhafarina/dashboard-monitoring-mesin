"""
Tahap 2 alur: membaca file XML MTConnect (CMM1.xml, Contour.xml) menjadi tabel
DATA_ITEM_DEFINITIONS dan XML_OBSERVATIONS di dataset.db, lengkap dengan validasi.

Pemakaian:
  python parse_xml.py --db dataset.db --cmm CMM1.xml --contour Contour.xml

Aturan:
  - Aman dijalankan berulang: tabel milik tahap ini dibuat ulang penuh (satu transaksi, gagal = batal).
  - Tidak menyentuh tabel lain (machines, assumptions, repair_events, dst).
  - Nilai mentah tidak pernah diubah (value_raw, timestamp_raw). Koreksi hanya di timestamp_utc.

Aturan waktu (CMM1), terbukti dari data:
  Timestamp berpresisi milidetik (<= 3 digit pecahan) diberi oleh adaptor mesin dan tampak WIB berlabel Z.
  Dikoreksi -7 jam. Pemeriksaan silang: timestamp StartMeasurementTime/EndMeasurementTime setelah koreksi
  sama dengan nilai ProcessTime di dalamnya (UTC). Timestamp berpresisi mikrodetik diberi Agent dan sudah UTC.
  Contour: tidak ada selisih waktu, tidak dikoreksi.
"""
import argparse
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

# machine_id -> (file default, koreksi jam untuk timestamp adaptor)
MACHINE_CFG = {
    "CMM1": {"arg": "cmm", "adapter_offset_hours": -7},
    "CONTOUR1": {"arg": "contour", "adapter_offset_hours": 0},
}

SCHEMA = """
DROP TABLE IF EXISTS xml_observations;
DROP TABLE IF EXISTS data_item_definitions;
DROP TABLE IF EXISTS xml_parse_log;
CREATE TABLE data_item_definitions (
    definition_id INTEGER PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    data_item_id TEXT NOT NULL,
    units TEXT,
    coordinate_system TEXT,
    definition_status TEXT NOT NULL,
    element_type TEXT NOT NULL,
    category TEXT NOT NULL,
    sub_type TEXT,
    item_name TEXT,
    stream TEXT NOT NULL CHECK (stream IN ('device','agent')),
    value_kind TEXT NOT NULL,
    UNIQUE (machine_id, data_item_id)
);
CREATE TABLE xml_observations (
    observation_id INTEGER PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    definition_id INTEGER NOT NULL REFERENCES data_item_definitions(definition_id),
    timestamp_raw TEXT,
    timestamp_utc TEXT,
    data_item_id TEXT NOT NULL,
    value_raw TEXT,
    value_status TEXT NOT NULL CHECK (value_status IN ('ok','unavailable','empty','invalid_type','invalid_date','placeholder')),
    sequence INTEGER,
    timestamp_basis TEXT NOT NULL,
    source_file TEXT NOT NULL
);
CREATE INDEX ix_obs_machine_item ON xml_observations(machine_id, data_item_id);
CREATE TABLE xml_parse_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    parsed_at TEXT NOT NULL,
    machine_id TEXT NOT NULL,
    source_file TEXT NOT NULL,
    n_definitions INTEGER,
    n_observations INTEGER,
    n_unavailable INTEGER,
    n_empty INTEGER,
    n_invalid INTEGER,
    n_ts_corrected INTEGER,
    n_ts_violations INTEGER,
    status TEXT NOT NULL,
    notes TEXT
);
"""

# Dugaan satuan dari standar MTConnect (stream XML tidak memuat satuan; konfirmasi lewat /probe bila ada akses)
UNITS_GUESS = {"PathPosition": "MILLIMETER_3D", "PartCount": "COUNT", "PartTemperature": "CELSIUS"}
NUMERIC_TYPES = {"PathPosition", "PartCount", "PartTemperature", "ObservationUpdateRate", "AssetUpdateRate"}
DATETIME_ITEMS = {"StartMeasurementTime", "EndMeasurementTime", "ExpectedEndMeasurementTime"}
CONDITION_TAGS = {"Normal", "Warning", "Fault", "Unavailable"}
# jenis data item yang nilai 0-nya dianggap pengisi (bukan pengukuran). PartTemperature CMM1: 0 sejak 2025-10-26, tanpa pembaruan
PLACEHOLDER_IF_ZERO = {"PartTemperature"}
TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?Z$")


def local(tag):
    return tag.split("}")[-1]


def parse_ts(raw):
    """-> (datetime, jumlah_digit_pecahan) atau (None, 0)."""
    m = TS_RE.match((raw or "").strip())
    if not m:
        return None, 0
    y, mo, d, h, mi, s, frac = m.groups()
    frac = frac or ""
    try:
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s), int((frac + "000000")[:6]))
    except ValueError:
        return None, 0
    return dt, len(frac)


def fmt(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalise_ts(raw, adapter_offset_hours, device_stream=True):
    """Koreksi hanya untuk item di aliran device dengan presisi <= 3 digit. Aliran Agent selalu UTC,
    jadi timestamp Agent yang kebetulan berakhiran nol (kurang dari 3 digit tampak) tidak ikut digeser."""
    dt, digits = parse_ts(raw)
    if dt is None:
        return None, "tidak_valid"
    if adapter_offset_hours != 0 and digits <= 3 and device_stream:
        return fmt(dt + timedelta(hours=adapter_offset_hours)), f"dikoreksi_{adapter_offset_hours:+d}jam_adaptor"
    return fmt(dt), "dianggap_utc"


def value_status(element_type, data_item_id, text, tag):
    t = (text or "").strip()
    if tag in CONDITION_TAGS:
        return "ok"
    if t == "UNAVAILABLE":
        return "unavailable"
    if t == "":
        return "empty"
    if element_type in NUMERIC_TYPES:
        try:
            angka = [float(x) for x in t.split()]
        except ValueError:
            return "invalid_type"
        if element_type in PLACEHOLDER_IF_ZERO and all(x == 0 for x in angka):
            return "placeholder"     # tag ada tapi nilainya 0 dan tidak terbarui: bukan pengukuran (mis. PartTemperature CMM1)
        return "ok"
    if data_item_id in DATETIME_ITEMS or element_type == "ProcessTime":
        dt, _ = parse_ts(t)
        if dt is None or dt.year < 2000:          # termasuk nilai 1970
            return "invalid_date"
        return "ok"
    return "ok"


def value_kind(element_type, data_item_id, text, tag):
    if tag in CONDITION_TAGS:
        return "condition"
    if data_item_id in DATETIME_ITEMS or element_type == "ProcessTime":
        return "datetime"
    if element_type in NUMERIC_TYPES:
        n = len((text or "").split())
        return "vector3" if n == 3 else ("scalar" if n == 1 else "numeric")
    return "text"


def read_items(path):
    """Baca semua data item dari satu file XML."""
    root = ET.parse(path).getroot()
    creation = None
    items = []
    for e in root.iter():
        if local(e.tag) == "Header":
            creation = e.attrib.get("creationTime")
    for ds in root.iter():
        if local(ds.tag) != "DeviceStream":
            continue
        stream = "agent" if ds.attrib.get("name") == "Agent" else "device"
        for cs in ds:
            if local(cs.tag) != "ComponentStream":
                continue
            for cat in cs:
                category = local(cat.tag)
                for it in cat:
                    if "dataItemId" not in it.attrib:
                        continue
                    tag = local(it.tag)
                    items.append(dict(
                        stream=stream, category=category, tag=tag, data_item_id=it.attrib["dataItemId"],
                        sub_type=it.attrib.get("subType") or it.attrib.get("type"), item_name=it.attrib.get("name"),
                        timestamp=it.attrib.get("timestamp"), sequence=it.attrib.get("sequence"),
                        text=(it.text or "")))
    return creation, items


def definition_row(machine_id, it):
    et = "Condition" if it["tag"] in CONDITION_TAGS else it["tag"]
    units = UNITS_GUESS.get(it["tag"]) if it["stream"] == "device" else None
    coord = "WORK (dugaan dari id WORKOFFSET)" if it["tag"] == "PathPosition" else None
    status = "dugaan_dari_standar" if (units or coord) else "terbaca_dari_xml"
    kind = value_kind(it["tag"], it["data_item_id"], it["text"], it["tag"])
    if it["tag"] == "PathPosition" and kind == "scalar":
        status = "format_tidak_sesuai_standar"      # standar: 3 angka (X Y Z), file ini: 1 angka
    return (machine_id, it["data_item_id"], units, coord, status, et, it["category"], it["sub_type"],
            it["item_name"], it["stream"], kind)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="dataset.db")
    ap.add_argument("--cmm", default="CMM1.xml")
    ap.add_argument("--contour", default="Contour.xml")
    a = ap.parse_args()

    con = sqlite3.connect(a.db)
    known = {r[0] for r in con.execute("SELECT machine_id FROM machines")} if con.execute(
        "SELECT name FROM sqlite_master WHERE name='machines'").fetchone() else set()
    if not known:
        sys.exit("Tabel machines belum ada. Jalankan bangun_fondasi.py dulu.")

    parsed = {}
    for mid, cfg in MACHINE_CFG.items():
        if mid not in known:
            sys.exit(f"{mid} tidak ada di tabel machines.")
        path = getattr(a, cfg["arg"])
        try:
            parsed[mid] = (path,) + read_items(path)
        except (OSError, ET.ParseError) as ex:
            sys.exit(f"Gagal membaca {path}: {ex}")

    report = []
    try:
        with con:
            con.executescript(SCHEMA)
            for mid, (path, creation, items) in parsed.items():
                cfg = MACHINE_CFG[mid]
                items.sort(key=lambda i: (i["stream"], i["data_item_id"]))
                defs = {}
                for it in items:
                    key = it["data_item_id"]
                    if key in defs:
                        continue
                    cur = con.execute("""INSERT INTO data_item_definitions (machine_id, data_item_id, units, coordinate_system,
                        definition_status, element_type, category, sub_type, item_name, stream, value_kind)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)""", definition_row(mid, it))
                    defs[key] = cur.lastrowid
                n_un = n_em = n_inv = n_corr = n_viol = n_ph = 0
                creation_dt, _ = parse_ts(creation)
                ts_by_item = {}
                for it in items:
                    ts_utc, basis = normalise_ts(it["timestamp"], cfg["adapter_offset_hours"], it["stream"] == "device")
                    et = "Condition" if it["tag"] in CONDITION_TAGS else it["tag"]
                    raw_value = it["tag"] if it["tag"] in CONDITION_TAGS else it["text"].strip()
                    st = value_status(it["tag"], it["data_item_id"], it["text"], it["tag"])
                    n_un += st == "unavailable"; n_em += st == "empty"; n_ph += st == "placeholder"; n_inv += st in ("invalid_type", "invalid_date")
                    n_corr += basis.startswith("dikoreksi")
                    if ts_utc is not None and creation_dt is not None and parse_ts(ts_utc)[0] > creation_dt:
                        n_viol += 1                       # waktu pengamatan tidak boleh melebihi waktu pembuatan file
                    con.execute("""INSERT INTO xml_observations (machine_id, definition_id, timestamp_raw, timestamp_utc,
                        data_item_id, value_raw, value_status, sequence, timestamp_basis, source_file)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""",
                                (mid, defs[it["data_item_id"]], it["timestamp"], ts_utc, it["data_item_id"], raw_value, st,
                                 int(it["sequence"]) if it["sequence"] else None, basis, path))
                    ts_by_item[it["data_item_id"]] = (ts_utc, raw_value)
                # pemeriksaan silang waktu: timestamp (terkoreksi) vs nilai ProcessTime di dalamnya
                cross = []
                for k in ("StartMeasurementTime", "EndMeasurementTime"):
                    if k in ts_by_item and ts_by_item[k][0]:
                        t1, _ = parse_ts(ts_by_item[k][0]); t2, _ = parse_ts(ts_by_item[k][1])
                        if t1 and t2:
                            cross.append(f"{k}: selisih {abs((t1 - t2).total_seconds()):.1f} detik")
                status = "ok" if n_viol == 0 and n_inv == 0 else "perlu_dicek"
                notes = "; ".join(cross + ([f"{n_ph} data item berstatus placeholder (nilai 0 tidak terbarui, tidak dipakai sebagai fitur)"] if n_ph else []))
                con.execute("""INSERT INTO xml_parse_log (parsed_at, machine_id, source_file, n_definitions, n_observations,
                    n_unavailable, n_empty, n_invalid, n_ts_corrected, n_ts_violations, status, notes)
                    VALUES (datetime('now'),?,?,?,?,?,?,?,?,?,?,?)""",
                            (mid, path, len(defs), len(items), n_un, n_em, n_inv, n_corr, n_viol, status, notes))
                report.append((mid, len(defs), len(items), n_un, n_em, n_inv, n_corr, n_viol, status, notes))
    finally:
        con.close()
    print("mesin | definisi | pengamatan | UNAVAILABLE | kosong | tidak valid | ts dikoreksi | ts melanggar | status")
    for r in report:
        print(" | ".join(str(x) for x in r[:9]), "|", r[9])


if __name__ == "__main__":
    main()
