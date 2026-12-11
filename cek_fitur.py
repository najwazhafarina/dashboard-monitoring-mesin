"""
Pemeriksa hasil bangun_fitur.py.   Pemakaian: python cek_fitur.py [--db dataset.db]
Hanya membaca database. Keluar dengan kode 1 kalau ada pemeriksaan yang gagal.
"""
import argparse
import math
import os
import sqlite3
import statistics
import sys

gagal = 0


def cek(judul, masalah):
    global gagal
    m = list(masalah)
    if m:
        gagal += 1
        print(f"[GAGAL] {judul}")
        for x in m[:6]:
            print("        -", x)
        if len(m) > 6:
            print(f"        ... dan {len(m) - 6} lainnya")
    else:
        print(f"[ OK  ] {judul}")


def info(t):
    print(f"[ info] {t}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "synthetic_features" not in have or con.execute("SELECT COUNT(*) FROM synthetic_features").fetchone()[0] == 0:
        sys.exit("synthetic_features kosong. Jalankan bangun_fitur.py dulu.")
    W = int(con.execute("SELECT value FROM feature_params WHERE parameter='window_hours'").fetchone()[0])

    cek("Kunci asing (FK) tabel fitur", (str(r) for r in con.execute("PRAGMA foreign_key_check")))
    cek("Tampilan v_sinyal_tanpa_label dan v_fitur_tanpa_label ada dan tidak memuat scenario_id", (
        f"{v}: {'tidak ada' if not cols else 'memuat scenario_id'}" for v, cols in (
            (v, [r[1] for r in con.execute(f"PRAGMA table_info({v})")]) for v in ("v_sinyal_tanpa_label", "v_fitur_tanpa_label"))
        if not cols or "scenario_id" in cols))
    cek("Data item berstatus placeholder tidak dipakai sebagai fitur XML", (
        f"{r[0]} {r[1]}" for r in con.execute(
            """SELECT f.machine_id, f.feature_name FROM xml_features f JOIN xml_observations o ON o.observation_id=f.source_observation_id
               WHERE o.value_status='placeholder'""")))
    cek("Nilai fitur terbatas (tidak ada NaN atau tak hingga)", (
        f"{r[0]} {r[1]} {r[2]}" for r in con.execute("SELECT machine_id, window_start_utc, feature_name, feature_value FROM synthetic_features") if not math.isfinite(r[3])))
    cek(f"Jendela sejajar kelipatan {W} jam UTC dan panjangnya {W} jam", (
        f"{r[0]} {r[1]}" for r in con.execute(
            """SELECT DISTINCT machine_id, window_start_utc FROM synthetic_features
               WHERE CAST(strftime('%H', window_start_utc) AS INTEGER) % ? != 0 OR strftime('%M', window_start_utc) != '00'
                  OR strftime('%s', window_end_utc) - strftime('%s', window_start_utc) != ? * 3600 LIMIT 10""", (W, W))))
    cek("Jumlah jendela fitur = jumlah jendela yang punya sinyal", (
        f"{m}: fitur {nf}, sinyal {ns}" for (m, nf, ns) in con.execute(
            f"""SELECT f.machine_id, f.n, s.n FROM
                  (SELECT machine_id, COUNT(DISTINCT window_start_utc) n FROM synthetic_features GROUP BY 1) f
                JOIN (SELECT machine_id, COUNT(*) n FROM (SELECT DISTINCT machine_id,
                        substr(timestamp_utc,1,11) || printf('%02d', CAST(substr(timestamp_utc,12,2) AS INTEGER) / {W} * {W}) FROM synthetic_signals) GROUP BY 1) s
                  USING(machine_id) WHERE f.n != s.n""")))
    cek("Semua fitur berstatus 'dihitung' muncul minimal sekali, dan fitur 'tidak_bisa_dihitung' tidak punya nilai", (
        r[0] for r in con.execute(
            """SELECT c.feature_name FROM feature_catalog c WHERE
                 (c.status='dihitung' AND NOT EXISTS (SELECT 1 FROM synthetic_features s WHERE s.feature_name=c.feature_name)
                                      AND NOT EXISTS (SELECT 1 FROM xml_features x WHERE x.feature_name=c.feature_name))
              OR (c.status!='dihitung' AND (EXISTS (SELECT 1 FROM synthetic_features s WHERE s.feature_name=c.feature_name)
                                         OR EXISTS (SELECT 1 FROM xml_features x WHERE x.feature_name=c.feature_name)))""")))
    cek("Tidak ada fitur yang memakai scenario atau label", (
        r[0] for r in con.execute("SELECT feature_name FROM feature_catalog WHERE lower(feature_name) LIKE '%scenario%' OR lower(feature_name) LIKE '%label%'")))
    cek("Fitur hanya dibuat untuk mesin yang jenisnya tercatat di applies_to", (
        f"{r[0]}/{r[1]}" for r in con.execute(
            """SELECT DISTINCT s.machine_id, s.feature_name FROM synthetic_features s JOIN machines m USING(machine_id)
               JOIN feature_catalog c USING(feature_name) WHERE instr(c.applies_to, m.machine_type) = 0""")))
    cek("Fitur terbaru dibuat dari generator yang sama dengan sinyal saat ini (tidak basi)", (
        f"{m}: fitur dari generator {fv}/seed {fs}, sinyal dari {gv}/seed {gs}. Jalankan ulang bangun_fitur.py" for (m, fv, fs, gv, gs) in con.execute(
            """SELECT f.machine_id, f.generator_version, f.generator_seed, g.version, g.seed FROM feature_run f JOIN generator_run g USING(machine_id)
               WHERE f.run_id = (SELECT MAX(run_id) FROM feature_run WHERE machine_id=f.machine_id)
                 AND g.run_id = (SELECT MAX(run_id) FROM generator_run WHERE machine_id=g.machine_id)
                 AND (f.generator_version IS NOT g.version OR f.generator_seed IS NOT g.seed)""")))
    cek("Waktu fitur terbaru tidak mendahului pembuatan sinyal (urutan jalan benar)", (
        f"{m}: bangun_fitur.py dijalankan sebelum generator_historis.py terakhir" for (m, fa, ga) in con.execute(
            """SELECT f.machine_id, f.started_at, g.started_at FROM feature_run f JOIN generator_run g USING(machine_id)
               WHERE f.run_id = (SELECT MAX(run_id) FROM feature_run WHERE machine_id=f.machine_id)
                 AND g.run_id = (SELECT MAX(run_id) FROM generator_run WHERE machine_id=g.machine_id) AND f.started_at < replace(g.started_at, 'T', ' ')""")))

    # z-score saat tanpa skenario harus dekat 0 (baseline sudah dijaga dari kontaminasi lewat nilai referensi)
    lon = []
    for m, nm in con.execute("SELECT DISTINCT machine_id, feature_name FROM synthetic_features WHERE feature_name LIKE '%z_smooth'"):
        v = [r[0] for r in con.execute("SELECT feature_value FROM synthetic_features WHERE machine_id=? AND feature_name=? AND scenario_id IS NULL", (m, nm))]
        if len(v) >= 100:
            mu, sd = statistics.mean(v), statistics.pstdev(v)
            if abs(mu) > 1.0 or sd > 2.0:
                lon.append(f"{m}/{nm}: rata-rata {mu:.2f}, sd {sd:.2f} saat tanpa skenario")
    cek("z_score saat tanpa skenario dekat 0 (rata-rata di dalam 1, sd di bawah 2)", lon)
    cek("Baseline tidak menyimpang >3 sd dari nilai normal katalog kecuali sudah diganti referensi", (
        f"{r[0]} {r[1][:10]} {r[2]}: baseline {r[3]:.3g} vs normal katalog {r[4]:.3g}" for r in con.execute(
            """SELECT b.machine_id, b.epoch_start_utc, b.signal_name, b.mean, k.normal_mean FROM feature_baselines b
               JOIN machines mm USING(machine_id) JOIN signal_catalog k ON k.machine_type=mm.machine_type AND k.signal_name=b.signal_name
               WHERE k.normal_mean IS NOT NULL AND k.normal_sd > 0 AND b.status='dari_data' AND abs(b.mean - k.normal_mean) > 3 * k.normal_sd""")))
    for r in con.execute("SELECT machine_id, SUM(status='diganti_referensi'), COUNT(*) FROM feature_baselines WHERE mode='ALL' GROUP BY 1"):
        info(f"{r[0]}: {r[1]} dari {r[2]} baseline (epoch x sinyal) diganti nilai referensi karena baseline 7 harinya terkontaminasi")
    cek("Setiap fitur XML menunjuk observasi XML yang ada", (
        str(r) for r in con.execute("SELECT x.machine_id, x.feature_name FROM xml_features x LEFT JOIN xml_observations o ON o.observation_id=x.source_observation_id WHERE o.observation_id IS NULL")))
    for r in con.execute("SELECT machine_id, COUNT(DISTINCT window_start_utc), COUNT(*) FROM synthetic_features GROUP BY 1"):
        info(f"{r[0]}: {r[1]} jendela, {r[2]} nilai fitur")
    n = con.execute("SELECT COUNT(*), SUM(status='tidak_bisa_dihitung') FROM feature_catalog").fetchone()
    info(f"feature_catalog: {n[0]} fitur, {n[1]} belum bisa dihitung")
    print()
    print("SEMUA LOLOS" if not gagal else f"{gagal} pemeriksaan GAGAL")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
