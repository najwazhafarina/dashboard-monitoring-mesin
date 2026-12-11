"""
Antarmuka prediksi (kotak I): skor risiko, tingkat risiko, indeks kesehatan, kontribusi fitur, rekomendasi.
Pemakaian:  python prediksi_model.py --mesin CMM1 --mode contoh      (3 jendela: risiko tinggi, sedang, rendah)
            python prediksi_model.py --mesin CONTOUR1 --mode terbaru --n 5   (n jendela terakhir di dataset.db)
Fungsi untuk backend: muat_model(mesin), prediksi(info, df_fitur) -> list hasil (dict).
Catatan: model final dilatih pada semua jendela di dataset.db, jadi memprediksi jendela yang sama ini "melihat data latihnya" (hanya demonstrasi bentuk keluaran, bukan ukuran akurasi). Data simulasi.
Kontribusi fitur: dihitung dari jalur keputusan tiap pohon random forest (metode Saabas): setiap percabangan menambah/mengurangi skor, dan perubahannya dicatat ke fitur pada percabangan itu. Jumlah semua kontribusi + nilai awal = skor persis (diperiksa lewat assert). Fitur/kelompok ditampilkan menurut besar pengaruh (positif atau negatif); rekomendasi hanya dari pendorong positif >= 0.02. Kontribusi menunjukkan fitur apa yang mendorong skor, bukan sebab-akibat.
Indeks kesehatan 0-100 dibuat piecewise dari dua ambang: >=70 sehat (skor <= ambang sedang), 40-70 waspada, <40 kritis (skor >= ambang tinggi). Bukan probabilitas.
Rekomendasi: aturan sederhana per kelompok sinyal; berupa dugaan awal untuk diperiksa teknisi dan perlu divalidasi Pak Edwin/teknisi.
"""
import argparse
import os
import sqlite3
import numpy as np
import pandas as pd
import joblib

HERE = os.path.dirname(os.path.abspath(__file__))

# kelompok sinyal -> (nama tampilan, tindakan yang disarankan)
KELOMPOK = {
    "vibration_rms": ("Getaran", "Periksa bearing, rel pemandu (guideway) dan kekencangan mekanis; bandingkan dengan getaran baseline."),
    "pos_jitter": ("Jitter posisi", "Periksa kebersihan dan pelumasan rel/skala, kondisi bearing udara, dan kestabilan sumbu."),
    "air_pressure_mpa": ("Tekanan udara", "Periksa suplai udara, regulator dan kebocoran pada jalur air bearing."),
    "dew_point_c": ("Titik embun udara", "Periksa pengering udara (dryer) dan filter; udara lembap merusak air bearing."),
    "room_temp_c": ("Suhu ruangan", "Periksa kestabilan suhu ruang ukur (AC); suhu berubah menggeser hasil ukur."),
    "room_humidity_pct": ("Kelembapan ruangan", "Periksa kelembapan ruang ukur dan sistem pengatur udara."),
    "probe_qual_error_um": ("Error kualifikasi probe", "Lakukan kualifikasi ulang probe/stylus dan periksa ujung stylus."),
    "stylus_travel_m": ("Jarak tempuh stylus", "Periksa keausan stylus dan jadwal penggantiannya."),
    "cycle_time_ratio": ("Rasio waktu siklus", "Periksa program ukur dan hambatan gerak yang memperlambat siklus."),
    "characteristics_bad": ("Karakteristik tidak lolos", "Periksa kalibrasi dengan artefak standar; tingkat tidak lolos naik bisa tanda drift kalibrasi."),
    "characteristics_all": ("Jumlah karakteristik diukur", "Periksa apakah beban/jenis pengukuran berubah."),
    "angle_err_arcmin": ("Error sudut", "Lakukan pemeriksaan kalibrasi dengan artefak standar (drift kalibrasi)."),
    "radius_err_um": ("Error radius", "Lakukan pemeriksaan kalibrasi dengan artefak standar (drift kalibrasi)."),
    "hole_spacing_err_um": ("Error jarak lubang", "Lakukan pemeriksaan kalibrasi dengan artefak standar (drift kalibrasi)."),
    "error_text": ("Pesan error", "Periksa log error pada controller mesin."),
    "execution": ("Status eksekusi", "Periksa pola operasi: porsi waktu aktif/berhenti berubah dari biasanya."),
    "controller_mode": ("Mode controller", "Periksa apakah mesin banyak dijalankan manual."),
    "path_position": ("Posisi lintasan", "Periksa program/jalur ukur yang berubah."),
}
UMUM = "Jadwalkan pemeriksaan visual dan fungsi oleh teknisi."


def kelompok(fitur):
    nama = fitur.split("__")[0]
    for k in KELOMPOK:
        if nama == k or nama.startswith(k):
            return k
    return nama


def muat_model(mesin, folder=None):
    return joblib.load(os.path.join(folder or os.path.join(HERE, "models"), f"final_{mesin}.joblib"))


def tingkat(skor, info):
    if skor >= info["ambang_tinggi"]:
        return "TINGGI"
    if skor >= info["ambang_sedang"]:
        return "SEDANG"
    return "RENDAH"


def indeks_kesehatan(skor, info):
    s, t = info["ambang_sedang"], info["ambang_tinggi"]
    if skor <= s:
        v = 100 - 30 * (skor / s if s > 0 else 0)
    elif skor < t:
        v = 70 - 30 * (skor - s) / (t - s)
    else:
        v = 40 - 40 * (skor - t) / (1 - t if t < 1 else 1)
    return float(np.clip(v, 0, 100))


def status(idx):
    return "Sehat" if idx >= 70 else ("Waspada" if idx >= 40 else "Kritis")


def kontribusi(info, X):
    """Kontribusi per fitur (Saabas) untuk tiap baris X (array sudah berurutan sesuai info['features']). -> (bias, matriks n x fitur, skor)."""
    pipe = info["model"]
    Xi = pipe.steps[0][1].transform(X)
    rf = pipe.steps[-1][1]
    n, p = Xi.shape
    C = np.zeros((n, p)); bias = 0.0
    for est in rf.estimators_:
        t = est.tree_
        v = t.value[:, 0, :]; v = v / v.sum(axis=1, keepdims=True)
        v1 = v[:, list(est.classes_).index(1)]
        bias += v1[0]
        paths = est.decision_path(Xi)
        for i in range(n):
            nodes = paths.indices[paths.indptr[i]:paths.indptr[i + 1]]
            for a, b in zip(nodes[:-1], nodes[1:]):
                C[i, t.feature[a]] += v1[b] - v1[a]
    k = len(rf.estimators_)
    return bias / k, C / k, rf.predict_proba(Xi)[:, list(rf.classes_).index(1)]


def prediksi(info, df, top=5):
    """df: DataFrame dengan kolom fitur (boleh ada kolom lain, mis. ws). Kolom fitur yang kosong diisi median oleh model. -> list dict."""
    cols = info["features"]
    X = df.reindex(columns=cols).values.astype(float)
    bias, C, skor = kontribusi(info, X)
    out = []
    for i in range(len(df)):
        assert abs(bias + C[i].sum() - skor[i]) < 1e-6
        per_kel = {}
        for j, c in enumerate(cols):
            per_kel[kelompok(c)] = per_kel.get(kelompok(c), 0.0) + C[i, j]
        urut = sorted(per_kel.items(), key=lambda kv: -abs(kv[1]))
        fit = sorted(((cols[j], C[i, j], X[i, j]) for j in range(len(cols))), key=lambda x: -abs(x[1]))[:top]
        idx = indeks_kesehatan(skor[i], info)
        tk = tingkat(skor[i], info)
        pendorong = sorted([(k, c) for k, c in urut if c >= 0.02], key=lambda kv: -kv[1])[:3]
        if tk == "RENDAH":
            rek = ["Tidak ada tindakan khusus; lanjutkan pemantauan rutin."]
        else:
            rek = [f"{KELOMPOK.get(k, (k, UMUM))[0]}: {KELOMPOK.get(k, (k, UMUM))[1]}" for k, _ in pendorong] or [UMUM]
            if tk == "TINGGI":
                rek.insert(0, "Jadwalkan pemeriksaan teknisi lebih awal; jangan menunggu mesin berhenti.")
        out.append(dict(ws=df["ws"].iloc[i] if "ws" in df else None, skor=float(skor[i]), tingkat=tk, indeks=idx, status=status(idx), nilai_awal=float(bias),
                        kontribusi_kelompok=urut[:6], fitur_teratas=fit, rekomendasi=rek))
    return out


def tabel(kepala, baris):
    lebar = [max(len(str(r[i])) for r in [kepala] + baris) for i in range(len(kepala))]
    g = "+-" + "-+-".join("-" * w for w in lebar) + "-+"
    return "\n".join([g, "| " + " | ".join(str(c).ljust(w) for c, w in zip(kepala, lebar)) + " |", g] +
                     ["| " + " | ".join(str(c).ljust(w) for c, w in zip(r, lebar)) + " |" for r in baris] + [g])


def muat_fitur(db, mesin):
    con = sqlite3.connect(db)
    d = pd.read_sql_query("SELECT window_start_utc ws, feature_name, feature_value FROM synthetic_features WHERE machine_id=?", con, params=(mesin,))
    lab = pd.read_sql_query("SELECT window_start_utc ws, condition, label_scope FROM experiment_window_labels WHERE machine_id=?", con, params=(mesin,))
    con.close()
    X = d.pivot_table(index="ws", columns="feature_name", values="feature_value").reset_index()
    return X.merge(lab, on="ws", how="left").sort_values("ws").reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesin", required=True, choices=["CMM1", "CONTOUR1"])
    ap.add_argument("--mode", default="contoh", choices=["contoh", "terbaru"])
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--db", default=os.path.join(HERE, "dataset.db"))
    a = ap.parse_args()
    info = muat_model(a.mesin)
    d = muat_fitur(a.db, a.mesin)
    d = d.dropna(subset=[c for c in info["features"][:3]], how="all")
    hasil_all = prediksi(info, d, top=5)
    skor = np.array([h["skor"] for h in hasil_all])
    if a.mode == "terbaru":
        pilih = list(range(len(d) - a.n, len(d)))
    else:
        def dekat(nilai):
            return int(np.argmin(np.abs(skor - nilai)))
        pilih = [int(np.argmax(skor)), dekat((info["ambang_sedang"] + info["ambang_tinggi"]) / 2), int(np.argmin(skor))]
    print(f"\nMesin {a.mesin} | model {info['version']} | ambang sedang {info['ambang_sedang']:.3f}, tinggi {info['ambang_tinggi']:.3f} | DATA SIMULASI")
    print(tabel(["Jendela (UTC)", "Skor", "Risiko", "Indeks", "Status", "Label di data"],
                [(hasil_all[i]["ws"], f"{hasil_all[i]['skor']:.3f}", hasil_all[i]["tingkat"], f"{hasil_all[i]['indeks']:.0f}", hasil_all[i]["status"],
                  f"{d.condition.iloc[i]}/{d.label_scope.iloc[i]}") for i in pilih]))
    for i in pilih:
        h = hasil_all[i]
        print(f"\n--- {h['ws']} | skor {h['skor']:.3f} | risiko {h['tingkat']} | indeks {h['indeks']:.0f} ({h['status']}) ---")
        print("Kontribusi per kelompok sinyal, + naikkan skor / - turunkan (nilai awal skor = %.3f):" % h["nilai_awal"])
        print(tabel(["Kelompok sinyal", "Kontribusi ke skor"], [(KELOMPOK.get(k, (k,))[0], f"{c:+.3f}") for k, c in h["kontribusi_kelompok"]]))
        print("Fitur teratas:")
        print(tabel(["Fitur", "Nilai", "Kontribusi"], [(f, f"{v:.3f}" if v == v else "kosong", f"{c:+.3f}") for f, c, v in h["fitur_teratas"]]))
        print("Rekomendasi (dugaan awal, perlu divalidasi teknisi):")
        for r in h["rekomendasi"]:
            print("  -", r)


if __name__ == "__main__":
    main()
