"""Mengisi backend.db dengan data simulasi dari dataset.db supaya semua kartu KPI dashboard punya isi:
  1. status mesin (execution) dan data kualitas (characteristics_*)  -> kartu Availability dan Quality Rate
  2. prediksi tiap jendela waktu                                      -> kartu Normal, Perhatian, Kritis (dan RUL)
Yang dimuat adalah N hari terakhir di dataset (bawaan 30 hari). Aman dijalankan berulang: data yang sudah ada dilewati.
Pemakaian dari folder magang_ahm:
    python muat_demo.py                (30 hari terakhir)
    python muat_demo.py --hari 60
    python muat_demo.py --geser-ke-sekarang   (riwayat berakhir hari ini, lalu disambung data live)
Dengan --geser-ke-sekarang, cap waktu seluruh data digeser (kelipatan hari penuh) supaya data terakhir jatuh di hari ini. Riwayat lalu menyambung
dengan data live (jalankan_live.py) tanpa celah. Pergeseran disimpan di geser_demo.json, jadi dijalankan ulang tetap konsisten (tidak menggandakan data).
Peringatan (alert) TIDAK dibuat dari prediksi masa lalu ini, supaya daftar alert tidak penuh data lama.
Semua data ini SIMULASI."""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("--hari", type=int, default=30, help="berapa hari terakhir dari dataset yang dimuat (bawaan 30)")
ap.add_argument("--geser-ke-sekarang", action="store_true", help="geser cap waktu data simulasi agar berakhir hari ini (menyambung ke data live)")
ap.add_argument("--db", default=None, help="backend.db tujuan (bawaan: backend.db di folder ini)")
a = ap.parse_args()
if a.db:
    os.environ["BACKEND_DB"] = os.path.abspath(a.db)

from backend.db import DATASET_DB, connect, init_db  # noqa: E402
from backend import layanan_prediksi as lp  # noqa: E402
import prediksi_model as pm  # noqa: E402

FMT = "%Y-%m-%dT%H:%M:%SZ"
GESER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geser_demo.json")
GESER = timedelta(0)


def geser(ts, arah=1):
    """Geser cap waktu dataset ke waktu tampilan (arah=1) atau sebaliknya (arah=-1)."""
    return ts if not GESER else (datetime.strptime(ts, FMT) + arah * GESER).strftime(FMT)


def tentukan_geser(akhir):
    """Selisih hari penuh dari akhir dataset ke hari ini. Disimpan di berkas, supaya dijalankan ulang memakai pergeseran yang sama."""
    if os.path.exists(GESER_FILE):
        with open(GESER_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("akhir_dataset") == akhir:
            return timedelta(days=d["hari"])
    hari = max((datetime.utcnow() - datetime.strptime(akhir, FMT)).days, 0)
    with open(GESER_FILE, "w", encoding="utf-8") as f:
        json.dump({"akhir_dataset": akhir, "hari": hari}, f)
    return timedelta(days=hari)


SINYAL = ("execution", "characteristics_all", "characteristics_good", "characteristics_bad")


def muat_sinyal(db, mesin, awal):
    src = sqlite3.connect(DATASET_DB)
    rows = src.execute("SELECT timestamp_utc, signal_name, value_num, value_text, unit FROM synthetic_signals WHERE machine_id=? AND timestamp_utc>=? AND signal_name IN (%s)" % ",".join("?" * len(SINYAL)),
                       (mesin["machine_code"], awal, *SINYAL)).fetchall()
    src.close()
    n0 = db.execute("SELECT COUNT(*) FROM machine_signals WHERE machine_id=?", (mesin["machine_id"],)).fetchone()[0]
    db.executemany("INSERT OR IGNORE INTO machine_signals(machine_id, recorded_at, signal_name, value_num, value_text, unit) VALUES (?,?,?,?,?,?)",
                   [(mesin["machine_id"], geser(t), s, n, x, u) for t, s, n, x, u in rows])
    db.commit()
    return db.execute("SELECT COUNT(*) FROM machine_signals WHERE machine_id=?", (mesin["machine_id"],)).fetchone()[0] - n0


def muat_prediksi(db, mesin, awal):
    kode = mesin["machine_code"]
    info = lp.model_mesin(kode)
    d = pm.muat_fitur(DATASET_DB, kode)
    d = d.dropna(subset=info["features"][:3], how="all")
    d = d[d.ws >= awal].reset_index(drop=True)
    ada = {geser(r[0], -1) for r in db.execute("SELECT window_start FROM prediction_results WHERE machine_id=? AND input_source='dataset'", (mesin["machine_id"],))}
    d = d[~d.ws.isin(ada)].reset_index(drop=True)
    if d.empty:
        return 0
    hasil = pm.prediksi(info, d, top=5)
    simulasi = 1 if info.get("generator_version") else 0
    for i, h in enumerate(hasil):
        df1 = d.iloc[[i]].reset_index(drop=True)
        r = lp.hitung_rul(kode, df1, h["tingkat"])
        # predicted_at = akhir jendela (4 jam), supaya urutan waktu riwayat benar
        pa = geser((datetime.strptime(h["ws"], FMT) + timedelta(hours=4)).strftime(FMT))
        pid = db.execute("INSERT INTO prediction_results(machine_id, window_start, predicted_at, prediction_score, risk_level, health_index, health_status, model_name, model_version, is_simulated, input_source, "
                         "rul_days, rul_low, rul_high, rul_status, rul_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (mesin["machine_id"], geser(h["ws"]), pa, h["skor"], h["tingkat"], h["indeks"], h["status"], info["model_name"], info["version"], simulasi, "dataset",
                          r["days"], r["low"], r["high"], r["status"], r["version"])).lastrowid
        db.execute("INSERT INTO prediction_inputs(prediction_id, features) VALUES (?,?)",
                   (pid, json.dumps({f: (None if v != v else float(v)) for f, v in zip(info["features"], df1.reindex(columns=info["features"]).iloc[0].values.astype(float))})))
        for f, c, v in h["fitur_teratas"]:
            db.execute("INSERT INTO prediction_features(prediction_id, feature_name, feature_value, contribution_value) VALUES (?,?,?,?)", (pid, f, None if v != v else float(v), float(c)))
    db.commit()
    return len(hasil)


def main():
    init_db()
    db = connect()
    mesin = db.execute("SELECT machine_id, machine_code FROM machines ORDER BY machine_code").fetchall()
    if not mesin:
        sys.exit("Tabel machines kosong. Jalankan dulu:  python -m backend.seed")
    src = sqlite3.connect(DATASET_DB)
    akhir = src.execute("SELECT MAX(timestamp_utc) FROM synthetic_signals").fetchone()[0]
    src.close()
    awal = (datetime.strptime(akhir, FMT) - timedelta(days=a.hari)).strftime(FMT)
    global GESER
    if a.geser_ke_sekarang:
        GESER = tentukan_geser(akhir)
    print(f"Memuat data simulasi {awal} sampai {akhir} ({a.hari} hari terakhir di dataset)")
    if GESER:
        print(f"Cap waktu digeser +{GESER.days} hari: data berakhir sekitar {geser(akhir)}")
    for m in mesin:
        ns = muat_sinyal(db, m, awal)
        npred = muat_prediksi(db, m, awal)
        print(f"  {m['machine_code']}: +{ns} sinyal baru, +{npred} prediksi baru")
    r = db.execute("SELECT risk_level, COUNT(*) FROM prediction_results GROUP BY risk_level").fetchall()
    print("Prediksi per tingkat risiko:", dict(r))
    print("Selesai. Buka dashboard, atau cek:  GET /api/overview")
    db.close()


if __name__ == "__main__":
    main()