"""
Fungsi bersama untuk tahap pemodelan (kotak I: model prediksi). Dipakai bangun_model_baseline.py dan tahap sesudahnya.
Tugas model: membedakan jendela 'menurun' (kegagalan mekanis dan drift kalibrasi) dari jendela 'normal' (tanpa skenario dan alarm palsu).
Sama dengan tugas uji di validasi_dataset.py. Jendela berhenti, non-mekanis, kalibrasi terjadwal, dan lingkungan tidak ikut.
"""
import sqlite3
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score, precision_recall_curve

TIME_COLS_ALL = ["t_hour", "t_wday", "t_dayidx", "days_since_calibration"]


def muat_tugas(db, riwayat=False):
    """-> (DataFrame tugas dengan kolom y, split, machine_id, ws, target_value, scenario_id, fitur...), daftar kolom fitur, daftar kolom waktu."""
    con = sqlite3.connect(db)
    df = pd.read_sql_query(
        """SELECT a.record_id, a.machine_id, a.window_start_utc ws, a.scenario_id, e.split, w.condition, w.label_scope, w.is_failure_path, w.target_value
           FROM experiment_dataset e JOIN analysis_dataset a USING(record_id)
           JOIN experiment_window_labels w ON w.machine_id=a.machine_id AND w.window_start_utc=a.window_start_utc""", con)
    feat = pd.read_sql_query("SELECT machine_id, window_start_utc ws, feature_name, feature_value FROM synthetic_features", con)
    gen = con.execute("SELECT machine_id, version, seed FROM generator_run WHERE run_id IN (SELECT MAX(run_id) FROM generator_run GROUP BY machine_id)").fetchall()
    con.close()
    X = feat.pivot_table(index=["machine_id", "ws"], columns="feature_name", values="feature_value").reset_index()
    if riwayat:
        X = tambah_fitur_riwayat(X)
    df = df.merge(X, on=["machine_id", "ws"], how="left")
    pos = df.label_scope.isin(["kegagalan_mekanis", "drift_kalibrasi"]) & (df.condition == "menurun")
    neg = df.label_scope.isin(["tanpa_skenario", "alarm_palsu"]) & (df.condition == "normal")
    task = df[pos | neg].copy()
    task["y"] = pos[pos | neg].astype(int)
    t = pd.to_datetime(task.ws)
    task["t_hour"] = (t.dt.hour + 7) % 24
    task["t_wday"] = (t + pd.Timedelta(hours=7)).dt.weekday
    task["t_dayidx"] = (t - t.min()).dt.days
    feat_cols_all = [c for c in X.columns if c not in ("machine_id", "ws") and not c.startswith("window__") and c not in TIME_COLS_ALL]
    return task.reset_index(drop=True), feat_cols_all, TIME_COLS_ALL, {m: (v, s) for m, v, s in gen}


def kolom_mesin(tr, feat_cols_all, time_cols_all):
    """Kolom yang terisi untuk satu mesin (fitur milik mesin lain kosong)."""
    return ([c for c in feat_cols_all if tr[c].notna().sum() > 0], [c for c in time_cols_all if tr[c].notna().sum() > 0])


def pilih_ambang(y, p, presisi_target):
    """Ambang yang memberi recall terbesar dengan precision >= target pada (y, p) (dipakai pada data validasi). None kalau tidak ada."""
    if len(set(y)) < 2:
        return None
    pr, rc, th = precision_recall_curve(y, p)
    ok = [(rc[i], th[i]) for i in range(len(th)) if pr[i] >= presisi_target]
    if not ok:
        return None
    return float(max(ok)[1])


def metrik_ambang(y, p, ambang):
    y = np.asarray(y)
    yhat = (np.asarray(p) >= ambang).astype(int)
    tp = int(((yhat == 1) & (y == 1)).sum()); fp = int(((yhat == 1) & (y == 0)).sum())
    fn = int(((yhat == 0) & (y == 1)).sum()); tn = int(((yhat == 0) & (y == 0)).sum())
    pre = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * pre * rec / (pre + rec) if tp and pre == pre and rec == rec else 0.0
    return dict(ambang=float(ambang), tp=tp, fp=fp, fn=fn, tn=tn, precision=pre, recall=rec, f1=f1)


def skor_tanpa_ambang(y, p):
    if len(set(y)) < 2:
        return dict(pr_auc=float("nan"), roc_auc=float("nan"))
    return dict(pr_auc=float(average_precision_score(y, p)), roc_auc=float(roc_auc_score(y, p)))


def lead_time(d, p, ambang):
    """d: jendela uji satu mesin (urut waktu) dengan kolom y, label_scope, scenario_id, target_value (hari sampai henti).
    Per episode kegagalan mekanis: terdeteksi bila ada jendela 'menurun' dengan skor >= ambang; lead = target_value jendela pertama yang terdeteksi."""
    d = d.assign(p=np.asarray(p))
    fm = d[(d.label_scope == "kegagalan_mekanis") & (d.y == 1)]
    out = []
    for sid, g in fm.groupby("scenario_id"):
        g = g.sort_values("ws")
        hit = g[g.p >= ambang]
        out.append((sid, len(hit) > 0, float(hit.iloc[0].target_value) if len(hit) and hit.iloc[0].target_value == hit.iloc[0].target_value else None))
    return out


RIWAYAT_SUFFIX = ("__r6", "__r18", "__mx18", "__lonjak")


def tambah_fitur_riwayat(X):
    """Fitur riwayat dari jendela-jendela SEBELUMNYA (dan jendela sekarang) per mesin, hanya dari kolom '*__z_smooth' (penyimpangan dari baseline, sudah dihaluskan).
    Jendela fitur 4 jam pada jam operasi, jadi 6 jendela kira-kira satu hari kerja dan 18 jendela kira-kira tiga hari kerja.
      __r6      rata-rata 6 jendela terakhir          __r18   rata-rata 18 jendela terakhir
      __mx18    nilai tertinggi 18 jendela terakhir   __lonjak rata-rata 6 terakhir dikurangi rata-rata 12 jendela sebelumnya (kenaikan baru-baru ini)
    Tidak memakai jendela masa depan dan tidak memakai label. Saat dipakai di aplikasi, dibutuhkan riwayat 18 jendela terakhir mesin tersebut."""
    X = X.sort_values(["machine_id", "ws"]).reset_index(drop=True)
    zc = [c for c in X.columns if c.endswith("__z_smooth")]
    baru = {}
    for mid, g in X.groupby("machine_id"):
        for c in zc:
            sr = g[c]
            if sr.notna().sum() == 0:
                continue
            r6 = sr.rolling(6, min_periods=3).mean()
            prev12 = sr.shift(6).rolling(12, min_periods=6).mean()
            for suf, val in (("__r6", r6), ("__r18", sr.rolling(18, min_periods=6).mean()), ("__mx18", sr.rolling(18, min_periods=6).max()), ("__lonjak", r6 - prev12)):
                baru.setdefault(c + suf, pd.Series(np.nan, index=X.index)).loc[g.index] = val
    return pd.concat([X, pd.DataFrame(baru)], axis=1) if baru else X


def lipatan_waktu(dv, n_blok=4):
    """Lipatan ekspansif menurut waktu: blok 1..k latih, blok k+1 validasi (k=1..n_blok-1). Jendela latih dari skenario yang juga ada di blok validasi dibuang (purging)."""
    dv = dv.sort_values("ws").reset_index(drop=True)
    blok = np.array_split(np.arange(len(dv)), n_blok)
    out = []
    for k in range(1, n_blok):
        tr, va = dv.iloc[np.concatenate(blok[:k])], dv.iloc[blok[k]]
        tr = tr[~tr.scenario_id.isin(set(va.scenario_id.dropna()))]
        if len(set(tr.y)) == 2 and len(set(va.y)) == 2:
            out.append((tr, va))
    return out
