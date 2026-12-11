"""
Pemeriksaan kesehatan dataset.db. Hanya membaca, tidak mengubah apa pun.

Pemakaian:
  python cek_database.py --db dataset.db

Keluar dengan kode 1 kalau ada masalah, jadi bisa dipasang sebagai langkah terakhir setelah
bangun_fondasi.py -> muat_catatan_perbaikan.py -> parse_xml.py -> bangun_generator_config.py.
"""
import argparse
import re
import sqlite3
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="dataset.db")
    a = ap.parse_args()
    if not Path(a.db).exists():
        sys.exit(f"File tidak ditemukan: {a.db}")
    con = sqlite3.connect(Path(a.db).resolve().as_uri() + "?mode=ro", uri=True)

    hasil = []      # (nama cek, daftar masalah)
    info = []       # catatan yang bukan kesalahan

    def cek(nama, masalah):
        hasil.append((nama, list(masalah)))

    # 1. kunci asing: tiap penunjuk harus ada tujuannya
    cek("Kunci asing (FK) semua tabel",
        (f"{t}: baris {r} menunjuk {p} yang tidak ada" for t, r, p, _ in con.execute("PRAGMA foreign_key_check")))

    # 2. kalibrasi: penanda dalam-toleransi harus cocok dengan angkanya
    cek("Kalibrasi: within_tolerance_before cocok dengan |error_before| <= toleransi",
        (f"calibration_id {c}: tertulis {w}, seharusnya {int(abs(b) <= t)}"
         for c, b, t, w in con.execute("SELECT calibration_id, error_before, tolerance, within_tolerance_before FROM calibration_results")
         if w != int(abs(b) <= t)))

    # 3. peluang penyebab tiap kejadian berjumlah 1
    cek("cause_priors: jumlah peluang per kejadian = 1",
        (f"kejadian {e}: jumlah {s:.4f}" for e, s in con.execute("SELECT event_id, SUM(probability) FROM cause_priors GROUP BY event_id")
         if abs(s - 1) > 1e-6))

    # 4. campuran penyebab: jumlah 1, hanya cetakan kegagalan
    cek("cause_mix: jumlah bobot per jenis mesin = 1",
        (f"{m}: jumlah {s:.4f}" for m, s in con.execute("SELECT machine_type, SUM(weight) FROM cause_mix GROUP BY machine_type") if abs(s - 1) > 1e-4))
    cek("cause_mix hanya memuat cetakan kegagalan (counts_as_failure = 1)",
        (f"{m}/{g}/{v}" for m, g, v in con.execute(
            """SELECT c.machine_type, c.cause_group_id, c.variant FROM cause_mix c
               JOIN scenario_templates s ON s.machine_type=c.machine_type AND s.cause_group_id=c.cause_group_id AND s.variant=c.variant
               WHERE s.counts_as_failure=0""")))

    cek("Setiap cetakan kegagalan punya bobot > 0 di cause_mix (tidak ada penyebab yang hilang)",
        (f"{m}/{g}/{v}" for m, g, v in con.execute(
            """SELECT s.machine_type, s.cause_group_id, s.variant FROM scenario_templates s
               LEFT JOIN cause_mix c ON c.machine_type=s.machine_type AND c.cause_group_id=s.cause_group_id AND c.variant=s.variant
               WHERE s.counts_as_failure=1 AND s.schedule_linked=0 AND COALESCE(c.weight, 0) <= 0""")))

    cek("Cetakan terikat-jadwal dan alarm palsu tidak ada di cause_mix",
        (f"{m}/{g}/{v}" for m, g, v in con.execute(
            """SELECT c.machine_type, c.cause_group_id, c.variant FROM cause_mix c
               JOIN scenario_templates s ON s.machine_type=c.machine_type AND s.cause_group_id=c.cause_group_id AND s.variant=c.variant
               WHERE s.schedule_linked=1 OR s.label_condition='alarm_palsu'""")))
    cek("Tiap jenis mesin punya cetakan alarm palsu dan cetakan terikat jadwal kalibrasi",
        (f"{m}: {k} tidak ada" for m in ("CMM", "Contour") for k, q in (
            ("alarm palsu", "label_condition='alarm_palsu'"), ("terikat jadwal", "schedule_linked=1"))
         if con.execute(f"SELECT COUNT(*) FROM scenario_templates WHERE machine_type=? AND {q}", (m,)).fetchone()[0] == 0))

    # 5. porsi kegagalan mendadak di config sama dengan hitungan ulang dari campuran
    def hitung_ulang():
        out = {}
        for m, w, s in con.execute(
                """SELECT c.machine_type, c.weight, s.abrupt_share FROM cause_mix c
                   JOIN scenario_templates s ON s.machine_type=c.machine_type AND s.cause_group_id=c.cause_group_id AND s.variant=c.variant"""):
            out[m] = out.get(m, 0) + w * s
        return out
    ulang = hitung_ulang()
    def porsi():
        for mid, t, v in con.execute(
                "SELECT g.machine_id, m.machine_type, g.value FROM generator_config g JOIN machines m ON m.machine_id=g.machine_id WHERE g.key='abrupt_failure_share'"):
            if abs(float(v) - ulang.get(t, -1)) > 0.002:
                yield f"{mid}: config {v}, hitungan ulang {ulang.get(t):.3f}"
    cek("Porsi kegagalan mendadak di generator_config sama dengan hitungan ulang", porsi())

    # 6. kejadian bertanggal harus di dalam jendela waktu dataset
    asm = dict(con.execute("SELECT parameter, value FROM assumptions"))
    w0, w1 = asm.get("window_start"), asm.get("window_end")
    cek("Tanggal kejadian ada di dalam window_start sampai window_end",
        (f"kejadian {e}: {t}" for e, t in con.execute("SELECT event_id, event_time FROM repair_events WHERE event_time IS NOT NULL")
         if w0 and w1 and not (w0 <= t <= w1)))

    # 7. log parser cocok dengan isi xml_observations
    cek("xml_parse_log cocok dengan jumlah baris xml_observations",
        (f"{m}: log {n}, tabel {c}" for m, n, c in con.execute(
            """SELECT l.machine_id, l.n_observations,
                      (SELECT COUNT(*) FROM xml_observations o WHERE o.machine_id=l.machine_id)
               FROM xml_parse_log l WHERE l.log_id IN (SELECT MAX(log_id) FROM xml_parse_log GROUP BY machine_id)""") if n != c))

    # 8. asal sinyal: yang berasal dari XML harus menunjuk data item, yang bukan XML tidak boleh
    cek("signal_catalog: mirip_xml wajib punya xml_data_item_id, sensor_tambahan tidak boleh",
        (f"{m}/{n} ({o})" for m, n, o, x in con.execute("SELECT machine_type, signal_name, origin, xml_data_item_id FROM signal_catalog")
         if (o == "mirip_xml" and not x) or (o == "sensor_tambahan" and x)))

    # 9. tiap asumsi 'aktif' atau 'perlu verifikasi'; tampilkan yang perlu verifikasi sebagai catatan
    n_ver = con.execute("SELECT COUNT(*) FROM assumptions WHERE status='perlu verifikasi'").fetchone()[0]
    n_all = con.execute("SELECT COUNT(*) FROM assumptions").fetchone()[0]
    info.append(f"Asumsi yang masih perlu verifikasi: {n_ver} dari {n_all}")

    # 10. catatan: cetakan yang tanda awalnya lebih panjang dari interval kegagalan terpendek
    m = re.search(r"dipotong\s*([\d.]+)\s*-\s*([\d.]+)", asm.get("failure_interval_distribution", ""))
    if m:
        lo = float(m.group(1))
        panjang = [f"{mt}/{g}/{v} (lead {a_}-{b_} hari)" for mt, g, v, a_, b_ in con.execute(
            "SELECT machine_type, cause_group_id, variant, lead_days_min, lead_days_max FROM scenario_templates WHERE has_stop_phase=1 AND lead_days_max > ?", (lo,))]
        if panjang:
            info.append(f"{len(panjang)} cetakan punya lead lebih panjang dari interval minimal {lo:g} hari; generator wajib memakai lead_cap_rule: " + "; ".join(panjang))

    gagal = 0
    for nama, masalah in hasil:
        if masalah:
            gagal += 1
            print(f"[GAGAL] {nama}")
            for x in masalah[:10]:
                print("   -", x)
        else:
            print(f"[ OK  ] {nama}")
    for x in info:
        print(f"[ info] {x}")
    print(f"\n{len(hasil) - gagal} dari {len(hasil)} pemeriksaan lolos")
    sys.exit(1 if gagal else 0)


if __name__ == "__main__":
    main()
