"""
Generator data dummy, Historical Mode (kotak C3-C7 di flowchart).

Pemakaian (jalankan dulu: muat_catatan_perbaikan.py, bangun_fondasi.py, parse_xml.py, bangun_generator_config.py):
  python generator_historis.py                    # semua mesin di tabel machines
  python generator_historis.py --mesin CMM1       # satu mesin saja
  python generator_historis.py --db dataset.db --seed-offset 0
  python generator_historis.py --db dataset_live.db --sampai 2026-12-15   # mode lanjut: sambung data setelah window_end (data lama tetap sama persis)

Yang DIBACA (tidak diubah): machines, repair_events, calibration_results, cause_priors,
                            signal_catalog, scenario_templates, cause_mix, generator_config.
Yang DITULIS (dibuat ulang tiap dijalankan, untuk mesin yang dipilih):
  synthetic_signals  : machine_id, timestamp_utc, signal_name, value_num / value_text, unit, scenario_id, data_source
  scenario_log       : satu baris per skenario (kegagalan, drift kalibrasi, alarm palsu, lingkungan, non-mekanis, kalibrasi terjadwal)
  generator_state    : keadaan terakhir per mesin (dipakai Live Mode untuk melanjutkan)
  generator_params   : angka tambahan yang dipakai generator dan tidak ada di tabel lain (tingkat bukti E)
  generator_run      : catatan tiap kali dijalankan

Urutan kerja per mesin:
  1. Rencana (rng_plan): jangkar dari repair_events (penyebab kosong diundi dari cause_priors), kalibrasi (nyata + berkala),
     kegagalan acak setelah jangkar terakhir (jarak lognormal, penyebab diundi dari cause_mix), drift terikat kalibrasi
     (kalau hasil kalibrasi nyata di luar toleransi: pasti ada; kalau tidak ada hasil: peluang drift_out_of_tolerance_share),
     alarm palsu, episode lingkungan, gangguan non-mekanis. Aturan lead_cap_rule dipakai di semua kegagalan.
  2. Sinyal (rng_sig): tiap 10 menit pada jam operasi. Nilai normal dari signal_catalog, lalu efek skenario ditambahkan.
  3. Seed yang sama menghasilkan data yang sama persis.
Catatan jujur: semua data ini simulasi. Hubungan jenis kerusakan ke tanda di sinyal adalah hipotesis rancangan
(lihat scenario_templates.signals_evidence). Tanggal kejadian di Excel yang masih 'dummy' dipakai apa adanya sebagai jangkar.
"""
import argparse
import json
import math
import os
import random
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

VERSION = "hist-3.4"
WIB = timedelta(hours=7)
STEP = timedelta(minutes=10)
HARI = {"senin": 0, "selasa": 1, "rabu": 2, "kamis": 3, "jumat": 4, "sabtu": 5, "minggu": 6}
NON_FAILURE_EVENT_TYPES = ("kalibrasi", "gangguan non-mekanis")

# Angka tambahan yang tidak ada di tabel konfigurasi. Semua tingkat bukti E (rancangan), dicatat di generator_params.
PARAMS = {
    "ar_phi": (0.97, "", "Autokorelasi suhu, kelembapan, tekanan udara, titik embun antar interval 10 menit"),
    "position_noise_mm": (0.05, "mm", "Sebaran posisi path_position di sekitar posisi dasar program"),
    "program_switch_prob": (1 / 12, "per interval", "Peluang ganti program ukur (rata-rata sekitar 2 jam)"),
    "burst_base_prob": (0.03, "per interval", "Peluang letupan saat tanda baru muncul"),
    "burst_peak_prob": (0.35, "per interval", "Tambahan peluang letupan saat tanda mencapai puncak (dikali p kuadrat)"),
    "stopped_vibration_factor": (0.10, "faktor", "Getaran saat mesin berhenti (dari downtime_behavior)"),
    "spike_steps": (3, "interval", "Lama lonjakan sebelum berhenti pada kegagalan mendadak"),
    "min_gap_days_random_event": (2.0, "hari", "Jarak minimal episode acak dari kegagalan terdekat"),
    # --- kekacauan data (lapisan pengamatan di atas sinyal bersih; pengacak terpisah, seed*1000+3)
    "dropout_prob_sensor": (0.002, "per interval per sinyal", "Peluang satu sinyal sensor tambahan terbaca UNAVAILABLE sesaat (satu interval)"),
    "sensor_outage_rate_per_op_day": (1 / 30, "per hari operasi", "Laju sensor atau pencatat lingkungan terputus (UNAVAILABLE beberapa interval)"),
    "sensor_outage_median_steps": (6, "interval", "Median lama sensor terputus (lognormal, sigma 0.8)"),
    "sensor_outage_max_steps": (144, "interval", "Lama maksimum sensor terputus (sekitar 1 hari)"),
    "adapter_outage_rate_per_op_day": (1 / 60, "per hari operasi", "Laju adaptor mesin terputus: semua sinyal mirip XML UNAVAILABLE (perilaku MTConnect saat adaptor putus)"),
    "adapter_outage_max_steps": (6, "interval", "Lama maksimum adaptor terputus (seragam 1 sampai nilai ini)"),
    "freeze_rate_per_op_day": (1 / 20, "per hari operasi", "Laju satu sensor membeku (nilai basi: terus melaporkan nilai terakhir)"),
    "freeze_median_steps": (12, "interval", "Median lama sensor membeku (lognormal, sigma 0.8)"),
    "freeze_min_steps": (3, "interval", "Lama minimum sensor membeku"),
    "freeze_max_steps": (144, "interval", "Lama maksimum sensor membeku"),
    "counter_reset_rate_per_op_day": (1 / 90, "per hari operasi", "Laju penghitung jarak tempuh stylus (stylus_travel_m) ter-reset tanpa kalibrasi (perangkat lunak mulai ulang)"),
    "cmm_adapter_ts_offset_hours": (7, "jam", "Cap waktu adaptor CMM berlabel Z padahal waktu lokal WIB (teramati di CMM1.xml; Agent sudah UTC)"),
}
PARAM_EVIDENCE = {"cmm_adapter_ts_offset_hours": "A"}


def hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


def rng_range(text):
    m = re.match(r"^\s*([\d.]+)\s*-\s*([\d.]+)\s*$", str(text))
    return (float(m.group(1)), float(m.group(2))) if m else None


class Cfg:
    def __init__(self, con):
        self.g, self.m = {}, {}
        for mid, k, v in con.execute("SELECT machine_id, key, value FROM generator_config"):
            (self.g if mid is None else self.m.setdefault(mid, {}))[k] = v

    def get(self, key, mid=None, cast=str):
        v = self.m.get(mid, {}).get(key, self.g.get(key))
        if v is None:
            raise KeyError(f"generator_config tidak punya '{key}'" + (f" untuk {mid}" if mid else ""))
        return cast(v)


def parse_dt(s):
    return datetime.strptime(s[:10], "%Y-%m-%d")


# ------------------------------------------------------------------ rencana skenario
class Planner:
    def __init__(self, con, cfg, mid, mtype, rng, tpl, mix, win0, win1, horizon_end):
        self.con, self.cfg, self.mid, self.mtype, self.rng = con, cfg, mid, mtype, rng
        self.tpl, self.mix = tpl, mix
        self.win0, self.win1, self.hend = win0, win1, horizon_end
        self.op_days = self.days_of(cfg.get("operating_days"))
        h0, h1 = cfg.get("operating_hours").split("-")
        self.op_h0, self.op_h1 = hhmm(h0)[0], hhmm(h1)[0]
        self.cal_days = self.days_of(cfg.get("calibration_schedule_weekdays"))
        ch, cm = hhmm(cfg.get("calibration_start_time"))
        self.cal_start_h, self.cal_start_m = ch, cm
        self.cal_dt = rng_range(cfg.get("scheduled_calibration_downtime", mid))
        self.rec = rng_range(cfg.get("recovery_after_repair"))
        m = re.search(r"median ([\d.]+), sigma ([\d.]+), dipotong ([\d.]+)-([\d.]+)", cfg.get("failure_interval_distribution"))
        self.fi_med, self.fi_sig, self.fi_lo, self.fi_hi = (float(x) for x in m.groups())
        self.scen = []
        self.notes = []
        self.skipped = {}
        self.planned = {}
        self.n = 0

    @staticmethod
    def days_of(text):
        a, b = [HARI[x.strip().lower()] for x in text.split("-")]
        return set(range(a, b + 1))

    def new_id(self, kind):
        self.n += 1
        return f"{self.mid}-{self.n:04d}"

    def op_time(self, day):
        """Waktu acak (kelipatan 10 menit) di dalam jam operasi pada hari tertentu."""
        slots = (self.op_h1 - self.op_h0) * 6
        k = self.rng.randrange(slots)
        return day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=self.op_h0, minutes=10 * k)

    def next_op_day(self, day):
        day = day.replace(hour=0, minute=0, second=0, microsecond=0)      # hanya hari; jam dan detik dibuang supaya waktu kejadian tetap di kelipatan 10 menit
        while day.weekday() not in self.op_days:
            day += timedelta(days=1)
        return day

    def prev_cal_day(self, day):
        while day.weekday() not in self.cal_days:
            day -= timedelta(days=1)
        return day

    # ---- pembuat skenario
    def failure(self, tp, stop_start, prev_end, kind, source, ref, group=None):
        r = self.rng
        lead = r.uniform(tp["lead_days_min"], tp["lead_days_max"])
        abrupt = 1 if tp["shape"] == "mendadak" else int(r.random() < tp["abrupt_share"])
        gap = (stop_start - prev_end).total_seconds() / 86400 if prev_end else 1e9
        rec_max_d = (tp["recovery_hours_max"] or 0) / 24
        lead_eff = min(lead, gap - rec_max_d - 1.0)         # lead_cap_rule
        if lead_eff < 0.5 or abrupt:
            lead_eff, abrupt = 0.0, 1
        dmin, dmax = tp["downtime_hours_min"], tp["downtime_hours_max"]
        down = r.uniform(dmin, dmax) if tp["has_stop_phase"] else 0.0
        rec = r.uniform(tp["recovery_hours_min"], tp["recovery_hours_max"])
        stop_end = (stop_start + timedelta(hours=down)).replace(microsecond=0)   # detik penuh: sama persis dengan yang tercatat di scenario_log
        sc = dict(sid=self.new_id(kind), kind=kind, tpl=tp, cause_source=source, ref_event=ref, group=tp["cause_group_id"],
                  variant=tp["variant"], abrupt=abrupt, lead_days=round(lead_eff, 3),
                  start=stop_start - (timedelta(minutes=10 * int(PARAMS["spike_steps"][0])) if abrupt else timedelta(days=lead_eff)),
                  peak=stop_start, stop_start=stop_start if tp["has_stop_phase"] else None,
                  stop_end=stop_end if tp["has_stop_phase"] else None,
                  end=(stop_end + timedelta(hours=rec)).replace(microsecond=0), hump=0, pf=1.0)
        if not tp["has_stop_phase"]:       # pulih sendiri: puncak lalu turun pelan selama recovery_hours
            sc["end"] = stop_start + timedelta(hours=rec)
        self.draw_effects(sc)
        self.scen.append(sc)
        return sc

    def draw_effects(self, sc):
        eff, us = [], []
        for e in json.loads(sc["tpl"]["effects_json"]):
            if e["effect"] == "set_text":                      # tidak punya besaran; berlaku selama berhenti
                eff.append(dict(e, mag=0.0))
                continue
            u = self.rng.random()
            mag = e["min"] + u * (e["max"] - e["min"])
            if e["effect"] == "drift" and e.get("sign") == "acak" and self.rng.random() < 0.5:
                mag = -mag
            eff.append(dict(e, mag=mag))
            us.append(u)
        sc["effects"] = eff
        sc["severity"] = round(sum(us) / len(us), 4) if us else 0.0

    def draw_interval(self):
        while True:
            d = self.rng.lognormvariate(math.log(self.fi_med), self.fi_sig)
            if self.fi_lo <= d <= self.fi_hi:
                return d

    def pick_mix(self):
        rows = self.mix
        x, acc = self.rng.random() * sum(w for _, _, w in rows), 0.0
        for g, v, w in rows:
            acc += w
            if x <= acc:
                return g, v
        return rows[-1][:2]

    # ---- bagian-bagian rencana
    def plan(self):
        r, con, mid, mt = self.rng, self.con, self.mid, self.mtype
        events = con.execute("""SELECT event_id, event_type, event_time, time_of_day, cause_group_id FROM repair_events
                                WHERE machine_id=? ORDER BY event_time, event_id""", (mid,)).fetchall()
        priors = {}
        for eid, g, p in con.execute("SELECT event_id, cause_group_id, probability FROM cause_priors ORDER BY prior_id"):
            priors.setdefault(eid, []).append((g, p))

        # a. jangkar kegagalan dan gangguan non-mekanis dari Excel
        anchors = []
        for eid, typ, d, tod, g in events:
            if typ == "kalibrasi":
                continue
            day = self.next_op_day(parse_dt(d))
            if tod:
                hh, mm = re.split(r"[.:]", tod)[:2]
                t = day + timedelta(hours=int(hh), minutes=10 * (int(mm) // 10))
            else:
                t = self.op_time(day)
            if typ == "gangguan non-mekanis":
                g = g or 8
                src = "catatan_excel"
            elif g is None and eid in priors:
                lst = priors[eid]
                x, acc = r.random() * sum(p for _, p in lst), 0.0
                for gg, p in lst:
                    acc += p
                    if x <= acc:
                        g = gg
                        break
                src = "prior_diundi"
            elif g is None:
                self.notes.append(f"kejadian {eid} penyebabnya kosong dan tanpa prior: dilewati")
                continue
            else:
                src = "catatan_excel"
            anchors.append((t, eid, typ, g, src))
        anchors.sort()
        prev_end = None
        for t, eid, typ, g, src in anchors:
            variant = "memicu_berhenti" if g == 7 else "utama"
            tp = self.tpl.get((g, variant))
            if tp is None:
                self.notes.append(f"kejadian {eid}: tidak ada cetakan kelompok {g} varian {variant} untuk {mt}; dilewati")
                continue
            if g == 9 and tp["schedule_linked"]:
                self.notes.append(f"kejadian {eid}: kelompok 9 terikat jadwal kalibrasi, dihitung lewat drift; dilewati sebagai kegagalan")
                continue
            kind = "non_mekanis" if g == 8 else ("lingkungan_berhenti" if variant == "memicu_berhenti" else "kegagalan")
            sc = self.failure(tp, t, prev_end, kind, src, eid)
            prev_end = sc["end"]
        last_anchor_end = prev_end

        # b. kalibrasi: nyata + berkala dari jangkar
        interval = int(self.cfg.get("calibration_interval", mid))
        real_cal = [(self.cal_time(parse_dt(d), tod), eid) for eid, typ, d, tod, g in events if typ == "kalibrasi"]
        fixed_stops = [(s["stop_start"] - timedelta(days=1), s["end"] + timedelta(days=1)) for s in self.scen if s["stop_start"]]
        cal_all = [(t, eid, "catatan_excel") for t, eid in real_cal]
        key = "cmm_calibration_anchor" if mt == "CMM" else "contour_calibration_anchor"
        anchor = parse_dt(self.cfg.get(key))
        k0 = -((anchor - self.win0).days // interval) - 1
        k1 = ((self.hend - anchor).days // interval) + 1
        for k in range(k0, k1 + 1):
            if k == 0:
                continue
            d = self.prev_cal_day(anchor + timedelta(days=k * interval))
            for _ in range(60):
                t = self.cal_time(d, None)
                if not any(a <= t <= b for a, b in fixed_stops):
                    break
                d += timedelta(days=1)                        # geser ke hari kalibrasi berikutnya kalau bentrok dengan kegagalan
                while d.weekday() not in self.cal_days:
                    d += timedelta(days=1)
            if any(abs((t - rt).days) < 0.4 * interval for rt, _e in real_cal):
                continue
            if self.win0 - timedelta(days=1) <= t <= self.hend:
                cal_all.append((t, None, "jadwal_berkala"))
        cal_all.sort()
        cal_events = []
        for t, eid, src in cal_all:
            dur = r.uniform(*self.cal_dt)
            rec = r.uniform(*self.rec)
            sc = dict(sid=self.new_id("kalibrasi"), kind="kalibrasi_terjadwal", tpl=None, cause_source=src, ref_event=eid, group=9,
                      variant="kalibrasi", abrupt=0, lead_days=0.0, start=t, peak=t, stop_start=t,
                      stop_end=(t + timedelta(hours=dur)).replace(microsecond=0), end=(t + timedelta(hours=dur + rec)).replace(microsecond=0), hump=0, pf=1.0,
                      effects=[], severity=0.0)
            self.scen.append(sc)
            cal_events.append(sc)

        # c. kegagalan acak setelah jangkar terakhir (atau dari awal jendela kalau tidak ada jangkar)
        cursor = last_anchor_end or self.win0
        stops_cal = [(c["stop_start"] - timedelta(days=1), c["end"] + timedelta(days=1)) for c in cal_events]
        # Lantai cakupan (tingkat bukti E): kombinasi (kelompok, varian) di cause_mix yang belum muncul sebagai kegagalan di mesin ini dipaksa
        # muncul satu kali di urutan undian acak. Tanpa ini, kelompok berbobot kecil bisa tidak muncul sama sekali karena kebetulan, padahal
        # dataset harus mencakup kelompok penyebab. Slot dibatasi ke ~55% awal perkiraan jumlah undian di dalam window (bukan horizon).
        # Catatan: undian acak baru mulai setelah kejadian dari Excel, jadi kalau kejadian Excel sudah menempati periode train, kelompok
        # yang dipaksa bisa jatuh di validation atau test (dilaporkan oleh validasi_dataset.py). pick_mix tetap dipanggil agar urutan angka acak tidak bergeser.
        covered = {(sc["group"], sc["variant"]) for sc in self.scen if sc["kind"] in ("kegagalan", "lingkungan_berhenti")}
        uncovered = [(g, v) for g, v, _w in self.mix if (g, v) not in covered]
        n_in_window = max(1.0, (self.win1 - cursor).days / self.fi_med)
        span_est = max(len(uncovered) + 2, int(n_in_window * 0.55))
        rng_f = random.Random(sum(map(ord, self.mid)) * 7919 + 17)
        slots = list(range(span_est))
        forced = {}
        for item in uncovered:
            if slots:
                forced[slots.pop(rng_f.randrange(len(slots)))] = item
        k_draw = 0
        while True:
            day = self.next_op_day((cursor + timedelta(days=self.draw_interval())).replace(hour=0, minute=0))
            t = None
            for _ in range(20):
                t = self.op_time(day)
                if not any(a <= t <= b for a, b in stops_cal):
                    break
                day = self.next_op_day(day + timedelta(days=1))
            else:
                self.notes.append("kegagalan acak dilewati: bentrok dengan kalibrasi")
                cursor = t
                continue
            if t > self.hend:
                break
            g, v = self.pick_mix()
            src_mix = "campuran_diundi"
            if k_draw in forced:
                g, v = forced[k_draw]
                src_mix = "lantai_cakupan"
            covered.add((g, v))
            forced = {i: x for i, x in forced.items() if i > k_draw and x not in covered}
            k_draw += 1
            tp = self.tpl[(g, v)]
            sc = self.failure(tp, t, cursor, "kegagalan", src_mix, None)
            cursor = sc["end"]

        # d. drift terikat kalibrasi
        share = float(self.cfg.get("drift_out_of_tolerance_share"))
        drift_tp = next((t for t in self.tpl.values() if t["schedule_linked"] == 1), None)
        # Kalibrasi yang punya hasil nyata: SELALU ada drift, besar puncaknya = rasio |error_before| / toleransi terbesar (dibatasi 0.25-1.25).
        # Jadi hasil 28% toleransi menghasilkan drift kecil, hasil 108% toleransi menghasilkan drift penuh. Kalibrasi tanpa hasil: peluang share.
        ratio = {}
        for eid, rt in con.execute("""SELECT event_id, MAX(ABS(error_before) / tolerance) FROM calibration_results
                                      WHERE machine_id=? AND tolerance > 0 GROUP BY event_id""", (mid,)):
            ratio[eid] = min(1.25, max(0.25, rt))
        cal_sorted = sorted(cal_events, key=lambda c: c["stop_start"])
        for i, c in enumerate(cal_sorted):
            if drift_tp is None:
                break
            eid = c["ref_event"]
            has_drift = True if eid in ratio else (r.random() < share)
            c["drift"] = has_drift
            c["drift_source"] = "hasil_kalibrasi_nyata" if eid in ratio else "peluang_diundi"
            c["drift_factor"] = ratio.get(eid, 1.0)
            if not has_drift:
                continue
            # Drift kalibrasi berjalan sendiri dan tidak terhenti oleh perbaikan kegagalan; yang membatasi hanya kalibrasi sebelumnya (drift diulang dari nol di situ)
            prev_end = cal_sorted[i - 1]["end"] if i > 0 else None
            self.failure_like_drift(drift_tp, c, prev_end)

        # e. proses acak: alarm palsu, episode lingkungan, gangguan non-mekanis
        busy = [(s["start"] - timedelta(days=PARAMS["min_gap_days_random_event"][0]), s["end"] + timedelta(days=PARAMS["min_gap_days_random_event"][0]))
                for s in self.scen if s["kind"] in ("kegagalan", "non_mekanis", "kalibrasi_terjadwal", "drift_kalibrasi")]
        gap_env = PARAMS["min_gap_days_random_event"][0] / 2
        busy_stop = [(s["stop_start"] - timedelta(days=gap_env), s["end"] + timedelta(days=gap_env)) for s in self.scen if s["stop_start"]]
        span_days = (self.hend - self.win0).days
        for rate_key, kind in (("false_alarm_rate_per_day", "alarm_palsu"), ("environment_episode_rate_per_day", "lingkungan_pulih"),
                               ("non_mechanical_rate_per_day", "non_mekanis_acak")):
            n = self.poisson(float(self.cfg.get(rate_key)) * span_days)
            self.planned[kind] = n
            for _ in range(n):
                cands = self.random_templates(kind)
                if not cands:
                    continue
                tp = cands[r.randrange(len(cands))]
                placed = False
                for _try in range(30):
                    day = self.win0 + timedelta(days=r.random() * span_days)
                    day = self.next_op_day(day.replace(hour=0, minute=0))
                    t = self.op_time(day)
                    if kind == "alarm_palsu":
                        dur = r.uniform(tp["lead_days_min"], tp["lead_days_max"])
                        a, b = t, t + timedelta(days=dur)
                    elif kind == "lingkungan_pulih":
                        a, b = t, t + timedelta(days=tp["lead_days_max"]) + timedelta(hours=tp["recovery_hours_max"])
                    else:
                        a, b = t, t + timedelta(hours=tp["downtime_hours_max"] + 3)
                    # Lingkungan datang dari luar mesin, jadi boleh bertepatan dengan tanda kegagalan; yang dihindari hanya masa berhenti.
                    zona = busy_stop if kind == "lingkungan_pulih" else busy
                    if b > self.hend or any(not (b < x or a > y) for x, y in zona):
                        continue
                    if kind == "lingkungan_pulih":
                        busy_stop.append((a, b + timedelta(days=gap_env)))
                    else:
                        busy.append((a - timedelta(days=PARAMS["min_gap_days_random_event"][0]), b + timedelta(days=PARAMS["min_gap_days_random_event"][0])))
                        if tp["has_stop_phase"]:
                            busy_stop.append((a - timedelta(days=gap_env), b + timedelta(days=gap_env)))
                    self.add_random(tp, kind, t)
                    placed = True
                    break
                if not placed:
                    self.skipped[kind] = self.skipped.get(kind, 0) + 1
        for kind, n in self.skipped.items():
            self.notes.append(f"{n} dari {self.planned[kind]} episode {kind} dilewati: tidak ada tempat kosong (jauh dari kegagalan dan kalibrasi)")
        self.scen.sort(key=lambda s: (s["start"], s["sid"]))
        return self.scen

    def cal_time(self, day, tod):
        h, m = (self.cal_start_h, self.cal_start_m)
        if tod:
            hh, mm = re.split(r"[.:]", tod)[:2]
            h, m = int(hh), int(mm)
        return day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=h, minutes=m)

    def poisson(self, lam):
        L, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= L:
                return k
            k += 1

    def random_templates(self, kind):
        out = []
        for (g, v), tp in self.tpl.items():
            if kind == "alarm_palsu" and tp["label_condition"] == "alarm_palsu":
                out.append(tp)
            elif kind == "lingkungan_pulih" and g == 7 and v == "utama":
                out.append(tp)
            elif kind == "non_mekanis_acak" and g == 8 and v == "utama":
                out.append(tp)
        return out

    def add_random(self, tp, kind, t):
        r = self.rng
        if kind == "alarm_palsu":
            dur = r.uniform(tp["lead_days_min"], tp["lead_days_max"])
            pf = r.uniform(tp["peak_fraction_min"], tp["peak_fraction_max"])
            sc = dict(sid=self.new_id(kind), kind=kind, tpl=tp, cause_source="proses_acak", ref_event=None, group=tp["cause_group_id"],
                      variant=tp["variant"], abrupt=0, lead_days=round(dur, 3), start=t, peak=t + timedelta(days=dur / 2),
                      stop_start=None, stop_end=None, end=t + timedelta(days=dur), hump=1, pf=pf)
        elif kind == "lingkungan_pulih":
            sc = self.failure(tp, t + timedelta(days=0), None, kind, "proses_acak", None)
            self.scen.remove(sc)
            lead = r.uniform(tp["lead_days_min"], tp["lead_days_max"])
            rec = r.uniform(tp["recovery_hours_min"], tp["recovery_hours_max"])
            sc.update(start=t, peak=t + timedelta(days=lead), end=t + timedelta(days=lead, hours=rec), lead_days=round(lead, 3),
                      abrupt=0, stop_start=None, stop_end=None)
            self.scen.append(sc)
            return sc
        else:
            sc = self.failure(tp, t, None, "non_mekanis", "proses_acak", None)
            return sc
        self.draw_effects(sc)
        self.scen.append(sc)
        return sc

    def failure_like_drift(self, tp, cal, prev_end):
        r = self.rng
        lead = r.uniform(tp["lead_days_min"], tp["lead_days_max"])
        if prev_end:
            lead = min(lead, (cal["stop_start"] - prev_end).total_seconds() / 86400 - 1.0)
        if lead < 3.0:
            self.notes.append(f"drift sebelum kalibrasi {cal['sid']} dilewati: jarak ke kejadian sebelumnya terlalu pendek")
            return None
        sc = dict(sid=self.new_id("drift"), kind="drift_kalibrasi", tpl=tp, cause_source=cal.get("drift_source", "peluang_diundi"),
                  ref_event=cal["ref_event"], group=tp["cause_group_id"], variant=tp["variant"], abrupt=0, lead_days=round(lead, 3),
                  start=cal["stop_start"] - timedelta(days=lead), peak=cal["stop_start"], stop_start=None, stop_end=None,
                  end=cal["stop_start"], hump=0, pf=1.0, sched_cal=cal["sid"], drift_factor=cal.get("drift_factor", 1.0), drift=True, drift_source=cal.get("drift_source"))
        self.draw_effects(sc)
        for e in sc["effects"]:                       # besar puncak diskalakan dari hasil kalibrasi nyata
            e["mag"] *= sc["drift_factor"]
        efs = [e for e in sc["effects"] if e.get("max")]   # severity = besar puncak relatif terhadap maksimum cetakan (setelah penskalaan)
        if efs:
            sc["severity"] = round(sum(e["mag"] / e["max"] for e in efs) / len(efs), 4)
        self.scen.append(sc)
        return sc


# ------------------------------------------------------------------ sinyal
class Mess:
    """Lapisan pengamatan: mengubah sinyal bersih menjadi apa yang akan dilaporkan mesin dan sensor di lapangan.
    Bentuk kekacauan (semua dicatat di data_quality_events):
      adapter_putus      semua sinyal mirip/turunan XML jadi UNAVAILABLE beberapa interval (adaptor terputus)
      sensor_putus       satu sensor tambahan atau seluruh kelompok lingkungan jadi UNAVAILABLE (lama bervariasi)
      unavailable_acak   satu sinyal sensor tambahan UNAVAILABLE sesaat (ringkasan per sinyal)
      nilai_basi         satu sensor tambahan membeku di nilai terakhir
      counter_reset      stylus_travel_m kembali ke 0 tanpa kalibrasi
      zona_waktu_adaptor CMM: sinyal mirip XML membawa timestamp_raw berlabel Z padahal WIB (timestamp_utc sudah benar)
    Pengacak terpisah dari sinyal bersih: nilai bersih tidak berubah untuk seed yang sama."""
    ENV = ("room_temp_c", "room_humidity_pct", "air_pressure_mpa", "dew_point_c")

    def __init__(self, rng, sigs, mtype, mid, steps_per_day):
        self.rng, self.mt, self.mid = rng, mtype, mid
        g = lambda k: PARAMS[k][0]
        spd = float(steps_per_day)
        self.p_drop = g("dropout_prob_sensor")
        self.p_sens = g("sensor_outage_rate_per_op_day") / spd
        self.p_adp = g("adapter_outage_rate_per_op_day") / spd
        self.p_frz = g("freeze_rate_per_op_day") / spd
        self.p_rst = g("counter_reset_rate_per_op_day") / spd
        self.g = g
        self.sensors = sorted(n for n, s in sigs.items() if s["origin"] == "sensor_tambahan" and n not in ("error_text", "stylus_travel_m"))
        self.env = [n for n in self.ENV if n in sigs]
        self.xml = sorted(n for n, s in sigs.items() if s["origin"] in ("mirip_xml", "turunan_xml"))
        self.xml_ts = {n for n, s in sigs.items() if s["origin"] == "mirip_xml"}     # yang membawa cap waktu adaptor
        self.active, self.events = [], []
        self.last = {}
        self.off, self.prev_travel = 0.0, 0.0
        self.drop_n, self.first_ts, self.last_ts = {}, None, None
        self.n_raw = 0

    def _len(self, med, lo, hi):
        return int(min(hi, max(lo, round(self.rng.lognormvariate(math.log(med), 0.8)))))

    def _close(self, ep):
        if ep["n"] > 0:
            self.events.append((self.mid, ep["kind"], ep["scope"], ep["name"], ep["start"], ep["end"], ep["n"], ep["params"]))

    def apply(self, rows, ts, t):
        rng, g = self.rng, self.g
        if self.first_ts is None:
            self.first_ts = ts
        self.last_ts = ts
        # --- episode baru (selalu menarik angka dalam urutan tetap supaya seed memberi hasil yang sama)
        r_adp, r_sens, r_frz, r_rst = rng.random(), rng.random(), rng.random(), rng.random()
        busy = {n for ep in self.active for n in ep["names"]}
        if r_adp < self.p_adp and not any(ep["kind"] == "adapter_putus" for ep in self.active):
            k = rng.randint(1, int(g("adapter_outage_max_steps")))
            self.active.append(dict(kind="adapter_putus", scope="xml_like", name=None, names=set(self.xml), left=k, held={}, start=ts, end=ts, n=0,
                                    params=json.dumps({"steps": k})))
        if r_sens < self.p_sens and self.sensors:
            if self.env and rng.random() < 0.5:
                names, scope, nm = [n for n in self.env if n not in busy], "kelompok_lingkungan", None
            else:
                pick = rng.choice(self.sensors)
                names, scope, nm = ([pick] if pick not in busy else []), "sinyal", pick
            if names:
                k = self._len(g("sensor_outage_median_steps"), 1, g("sensor_outage_max_steps"))
                self.active.append(dict(kind="sensor_putus", scope=scope, name=nm, names=set(names), left=k, held={}, start=ts, end=ts, n=0,
                                        params=json.dumps({"steps": k, "sinyal": sorted(names)})))
                busy |= set(names)
        if r_frz < self.p_frz and self.sensors:
            cand = [n for n in self.sensors if n not in busy and n in self.last]
            if cand:
                pick = rng.choice(cand)
                k = self._len(g("freeze_median_steps"), g("freeze_min_steps"), g("freeze_max_steps"))
                self.active.append(dict(kind="nilai_basi", scope="sinyal", name=pick, names={pick}, left=k, held={pick: self.last[pick]}, start=ts, end=ts, n=0,
                                        params=json.dumps({"steps": k, "nilai_beku": self.last[pick]})))
        do_reset = r_rst < self.p_rst
        # --- terapkan
        raw = t.strftime("%Y-%m-%dT%H:%M:%SZ") if self.mt == "CMM" else None
        out, true_vals = [], {}
        for r in rows:
            mid, ts_, name, num, txt, unit, sid, dsrc = r[:8]
            if num is not None:
                true_vals[name] = num
            if name == "stylus_travel_m" and num is not None:
                if num < self.prev_travel - 1e-9:
                    self.off = 0.0                                   # reset sungguhan (kalibrasi atau penggantian stylus)
                elif do_reset and num > 0:
                    self.off = num
                    self.events.append((self.mid, "counter_reset", "sinyal", name, ts, ts, 1, json.dumps({"offset_m": num})))
                self.prev_travel = num
                num = round(num - self.off, 5)
            ts_raw = raw if (raw is not None and name in self.xml_ts) else None
            if ts_raw is not None:
                self.n_raw += 1
            hit = False
            for ep in self.active:
                if name in ep["names"]:
                    if ep["kind"] == "nilai_basi":
                        if num is not None:
                            num = ep["held"][name]
                    else:
                        num, txt = None, "UNAVAILABLE"
                    ep["n"] += 1
                    ep["end"] = ts
                    hit = True
                    break
            if not hit and name in self.sensors and num is not None and rng.random() < self.p_drop:
                num, txt = None, "UNAVAILABLE"
                self.drop_n[name] = self.drop_n.get(name, 0) + 1
            out.append((mid, ts_, name, num, txt, unit, sid, dsrc, ts_raw))
        for n, v in true_vals.items():
            self.last[n] = v
        nxt = []
        for ep in self.active:
            ep["left"] -= 1
            if ep["left"] <= 0:
                self._close(ep)
            else:
                nxt.append(ep)
        self.active = nxt
        return out

    def finish(self):
        for ep in self.active:
            self._close(ep)
        self.active = []
        for n, k in sorted(self.drop_n.items()):
            self.events.append((self.mid, "unavailable_acak", "sinyal", n, self.first_ts, self.last_ts, k,
                                json.dumps({"peluang_per_interval": self.p_drop})))
        if self.n_raw:
            self.events.append((self.mid, "zona_waktu_adaptor", "xml_like", None, self.first_ts, self.last_ts, self.n_raw,
                                json.dumps({"selisih_jam": self.g("cmm_adapter_ts_offset_hours"), "arti": "timestamp_raw = waktu lokal WIB berlabel Z; timestamp_utc sudah dikoreksi"})))
        return self.events


class Signals:
    def __init__(self, con, cfg, mid, mtype, scen, rng, win0, win1, sigs, rng_mess=None):
        self.cfg, self.mid, self.mt, self.rng = cfg, mid, mtype, rng
        self.rng_mess = rng_mess or random.Random(0)
        self.scen = sorted(scen, key=lambda s: s["start"])
        self.win0, self.win1 = win0, win1
        self.s = {s["signal_name"]: s for s in sigs}
        h0, h1 = cfg.get("operating_hours").split("-")
        self.h0, self.h1 = hhmm(h0)[0], hhmm(h1)[0]
        self.days = Planner.days_of(cfg.get("operating_days"))
        self.ng = float(cfg.get("ng_rate_normal", mid))
        self.manual = float(cfg.get("manual_mode_share_normal", mid))
        self.per_char = float(cfg.get("stylus_travel_per_characteristic"))
        self.open_f = float(cfg.get("activity_open_factor"))
        self.lunch_f = float(cfg.get("activity_lunch_factor"))
        self.n_prog = int(cfg.get("program_count"))
        self.phi = PARAMS["ar_phi"][0]
        self.stop_wins = [(s["stop_start"], s["stop_end"], s["end"], s) for s in self.scen if s["stop_start"]]
        self.stop_wins.sort(key=lambda x: x[0])
        self.is_cal = lambda s: s["kind"] == "kalibrasi_terjadwal"

    def normal(self, name, rng):
        s = self.s[name]
        v = rng.gauss(s["normal_mean"], s["normal_sd"])
        if s["valid_min"] is not None:
            v = max(v, s["valid_min"])
        if s["valid_max"] is not None:
            v = min(v, s["valid_max"])
        return v

    def progress(self, sc, t):
        if t < sc["start"] or t > sc["end"]:
            return None
        if sc["abrupt"]:
            steps = (sc["peak"] - t).total_seconds() / 600
            if t > sc["peak"]:
                return None
            return min(1.0, max(0.0, 1.0 - steps / PARAMS["spike_steps"][0] + 1 / PARAMS["spike_steps"][0]))
        if sc["hump"]:
            x = (t - sc["start"]) / (sc["end"] - sc["start"])
            return math.sin(math.pi * x) * sc["pf"]
        if t <= sc["peak"]:
            span = (sc["peak"] - sc["start"]).total_seconds()
            return 1.0 if span <= 0 else (t - sc["start"]).total_seconds() / span
        if sc["tpl"] is not None and sc["tpl"]["has_stop_phase"] == 0:        # turun pelan setelah puncak
            span = (sc["end"] - sc["peak"]).total_seconds()
            return max(0.0, 1.0 - (t - sc["peak"]).total_seconds() / span) if span > 0 else 0.0
        return None                                                          # sesudah berhenti: sinyal kembali normal

    def run(self, out, progress_cb):
        rng, mt = self.rng, self.mt
        names = list(self.s.keys())
        st = dict(temp=0.0, hum=0.0, press=0.0, dew=0.0)
        phi, sd_f = self.phi, math.sqrt(1 - self.phi ** 2)
        prog_idx = rng.randrange(self.n_prog)
        axes = ["path_position"] if mt == "CMM" else ["path_position_x", "path_position_y", "path_position_z"]
        base = {ax: [rng.gauss(self.s[ax]["normal_mean"], self.s[ax]["normal_sd"]) for _ in range(self.n_prog)] for ax in axes}
        travel = 0.0
        burst = {}
        t = self.win0.replace(hour=0, minute=0)
        active = []
        nxt = 0
        sw = self.stop_wins
        sc_by_cal = [s for s in self.scen if self.is_cal(s)]
        reset_times = sorted([s["stop_end"] for s in sc_by_cal] +
                             [s["stop_end"] for s in self.scen if s["kind"] == "kegagalan" and s["group"] == 5 and s["stop_end"]])
        ri = 0
        last_row_t = None
        mess = Mess(self.rng_mess, self.s, mt, self.mid, (self.h1 - self.h0) * 6)
        scale = lambda a: a
        end_t = self.win1.replace(hour=0, minute=0) + timedelta(days=1)
        while t < end_t:
            if t.weekday() not in self.days or not (self.h0 <= t.hour < self.h1):
                nt = t.replace(hour=self.h0, minute=0)       # loncat ke awal jam operasi berikutnya
                t = nt if nt > t else nt + timedelta(days=1)
                continue
            # skenario aktif
            while nxt < len(self.scen) and self.scen[nxt]["start"] <= t:
                active.append(self.scen[nxt])
                nxt += 1
            active = [s for s in active if s["end"] >= t]
            while ri < len(reset_times) and reset_times[ri] <= t:
                travel = 0.0
                ri += 1
            # keadaan mesin
            state, err, cur = "NORMAL", "", None
            for a, b, c, s in sw:
                if a <= t < b:
                    state, cur = "STOPPED", s
                    err = (s["tpl"]["at_stop_error_text"] if s["tpl"] else "") or ""
                    break
                if b <= t < c:
                    state, cur = "WARMUP", s
                    break
            # AR(1) sensor lingkungan
            for k, nm in (("temp", "room_temp_c"), ("hum", "room_humidity_pct"), ("press", "air_pressure_mpa"), ("dew", "dew_point_c")):
                if nm in self.s:
                    st[k] = phi * st[k] + rng.gauss(0, sd_f)
            # efek
            add = {}
            rel_cycle = 1.0
            ng_add = 0.0
            man_add = 0.0
            lead_sc = None
            for s in active:
                if s["kind"] == "kalibrasi_terjadwal":
                    continue
                p = self.progress(s, t)
                if p is None:
                    continue
                if lead_sc is None or s["kind"] in ("kegagalan", "drift_kalibrasi"):
                    lead_sc = s
                for i, e in enumerate(s["effects"]):
                    sig, typ, mag = e["signal"], e["effect"], e["mag"]
                    if typ == "set_text":
                        continue
                    if typ == "ramp_rate":
                        ng_add += mag * p
                        continue
                    if typ == "ramp_share":
                        man_add += mag * p
                        continue
                    if s["abrupt"]:
                        val = mag * p
                    elif typ in ("ramp", "drift"):
                        val = mag * p
                    elif typ == "burst":
                        key = (s["sid"], i)
                        left, amp = burst.get(key, (0, 0.0))
                        if left <= 0 and rng.random() < PARAMS["burst_base_prob"][0] + PARAMS["burst_peak_prob"][0] * p * p:
                            left, amp = rng.randint(1, 3), mag * (0.4 + 0.6 * min(1.0, p)) * rng.uniform(0.6, 1.0)
                        if left > 0:
                            val, left = amp, left - 1
                        else:
                            val = 0.0
                        burst[key] = (left, amp)
                    elif typ == "spike":
                        val = mag * p
                    else:
                        val = mag * p
                    if e.get("relative"):
                        if sig == "cycle_time_ratio":
                            rel_cycle *= 1 + val
                        continue
                    add[sig] = add.get(sig, 0.0) + val
            sid = lead_sc["sid"] if lead_sc else (cur["sid"] if cur else None)
            ts = (t - WIB).strftime("%Y-%m-%dT%H:%M:%SZ")
            rows = []

            def emit(name, num=None, text=None):
                sg = self.s[name]
                rows.append((self.mid, ts, name, None if num is None else round(num, 5), text, sg["unit"],
                             sid, "sensor_tambahan" if sg["origin"] == "sensor_tambahan" else "xml_like", None))

            # lingkungan (selalu ada)
            for k, nm in (("temp", "room_temp_c"), ("hum", "room_humidity_pct"), ("press", "air_pressure_mpa"), ("dew", "dew_point_c")):
                if nm in self.s:
                    sg = self.s[nm]
                    v = sg["normal_mean"] + st[k] * sg["normal_sd"] + add.get(nm, 0.0)
                    if sg["valid_min"] is not None:
                        v = max(v, sg["valid_min"])
                    if sg["valid_max"] is not None:
                        v = min(v, sg["valid_max"])
                    emit(nm, v)
            vib = max(0.0, rng.gauss(self.s["vibration_rms"]["normal_mean"], self.s["vibration_rms"]["normal_sd"]) + add.get("vibration_rms", 0.0))
            if state == "STOPPED":
                vib = rng.gauss(self.s["vibration_rms"]["normal_mean"], self.s["vibration_rms"]["normal_sd"]) * PARAMS["stopped_vibration_factor"][0]
                vib = max(0.0, vib)
            emit("vibration_rms", vib)
            emit("error_text", text=err)
            # aktivitas
            hour = t.hour
            act = self.open_f if hour == self.h0 else (self.lunch_f if hour == 12 else 1.0)
            chars = 0
            if state == "NORMAL":
                s1 = self.s["characteristics_all"]
                chars = max(0, round(rng.gauss(s1["normal_mean"] * act, s1["normal_sd"] * math.sqrt(act))))
            exe = "STOPPED" if state == "STOPPED" else ("ACTIVE" if chars > 0 else "READY")
            emit("execution", text=exe)
            mode = "MANUAL" if rng.random() < min(1.0, self.manual + man_add) else "AUTOMATIC"
            emit("controller_mode", text=mode)
            if exe == "ACTIVE":
                bad = sum(1 for _ in range(chars) if rng.random() < min(1.0, self.ng + ng_add))
                emit("characteristics_all", chars)
                emit("characteristics_bad", bad)
                emit("characteristics_good", chars - bad)
                travel += self.per_char * chars
                if rng.random() < PARAMS["program_switch_prob"][0]:
                    prog_idx = rng.randrange(self.n_prog)
                for ax in axes:
                    emit(ax, base[ax][prog_idx] + rng.gauss(0, PARAMS["position_noise_mm"][0]))
                for nm in names:
                    if nm.startswith("pos_jitter") or nm in ("hole_spacing_err_um", "radius_err_um", "angle_err_arcmin"):
                        emit(nm, max(0.0, self.normal(nm, rng) + add.get(nm, 0.0)))
                if "cycle_time_ratio" in self.s:
                    emit("cycle_time_ratio", max(self.s["cycle_time_ratio"]["valid_min"] or 1.0, self.normal("cycle_time_ratio", rng) * rel_cycle))
            elif exe == "READY":
                emit("characteristics_all", 0)
                emit("characteristics_bad", 0)
                emit("characteristics_good", 0)
            if "probe_qual_error_um" in self.s and t.hour == self.h0 and t.minute == 0 and state != "STOPPED":
                emit("probe_qual_error_um", max(0.0, self.normal("probe_qual_error_um", rng) + add.get("probe_qual_error_um", 0.0)))
            emit("stylus_travel_m", travel)
            out.extend(mess.apply(rows, ts, t))
            last_row_t = t
            t += STEP
            if len(out) >= 50000:
                progress_cb()
        return dict(last_t=last_row_t, travel=travel, active=[s["sid"] for s in active], quality=mess.finish(),
                    ar={k: round(v, 6) for k, v in st.items()}, program_index=prog_idx)


# ------------------------------------------------------------------ utama
SCHEMA = """
DROP TABLE IF EXISTS generator_params;
CREATE TABLE generator_params (parameter TEXT PRIMARY KEY, value REAL NOT NULL, unit TEXT, evidence_level TEXT NOT NULL DEFAULT 'E', notes TEXT);
CREATE TABLE IF NOT EXISTS synthetic_signals (
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    timestamp_utc TEXT NOT NULL,
    signal_name TEXT NOT NULL,
    value_num REAL,
    value_text TEXT,
    unit TEXT,
    scenario_id TEXT,
    data_source TEXT NOT NULL CHECK (data_source IN ('xml_like','sensor_tambahan')),
    timestamp_raw TEXT,
    PRIMARY KEY (machine_id, timestamp_utc, signal_name),
    CHECK (value_num IS NOT NULL OR value_text IS NOT NULL)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS data_quality_events (
    quality_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    type TEXT NOT NULL CHECK (type IN ('adapter_putus','sensor_putus','unavailable_acak','nilai_basi','counter_reset','zona_waktu_adaptor')),
    scope TEXT,
    signal_name TEXT,
    start_time_utc TEXT NOT NULL,
    end_time_utc TEXT NOT NULL,
    n_rows INTEGER NOT NULL,
    params_json TEXT
);
CREATE TABLE IF NOT EXISTS scenario_log (
    scenario_id TEXT PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    type TEXT NOT NULL,
    cause_group_id INTEGER REFERENCES cause_groups(cause_group_id),
    variant TEXT,
    template_id INTEGER,
    ref_event_id INTEGER REFERENCES repair_events(event_id),
    cause_source TEXT,
    start_time_utc TEXT NOT NULL,
    peak_time_utc TEXT,
    stop_start_utc TEXT,
    stop_end_utc TEXT,
    end_time_utc TEXT NOT NULL,
    lead_days REAL,
    abrupt INTEGER,
    label_condition TEXT,
    severity REAL,
    seed INTEGER,
    status TEXT NOT NULL CHECK (status IN ('selesai','terjadwal')),
    params_json TEXT
);
CREATE TABLE IF NOT EXISTS generator_state (
    machine_id TEXT PRIMARY KEY REFERENCES machines(machine_id),
    last_timestamp_utc TEXT,
    active_scenario TEXT,
    signal_state TEXT,
    version TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS generator_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT, version TEXT, machine_id TEXT, seed INTEGER,
    window_start TEXT, window_end TEXT, n_rows INTEGER, n_scenarios INTEGER, notes TEXT
);
"""


def utc(t):
    return None if t is None else (t - WIB).strftime("%Y-%m-%dT%H:%M:%SZ")


def jalankan(db, pilih, seed_offset, sampai=None):
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys=ON")
    need = ["machines", "repair_events", "calibration_results", "cause_priors", "signal_catalog", "scenario_templates", "cause_mix", "generator_config"]
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    miss = [t for t in need if t not in have]
    if miss:
        sys.exit(f"Tabel belum ada: {miss}. Jalankan dulu muat_catatan_perbaikan.py, bangun_fondasi.py, parse_xml.py, bangun_generator_config.py.")
    cfg = Cfg(con)
    win0, win1 = parse_dt(cfg.get("window_start")), parse_dt(cfg.get("window_end"))
    horizon = win1 + timedelta(days=int(cfg.get("horizon_extra_days")), hours=23)
    # Mode lanjut: sinyal diperpanjang sampai tanggal --sampai. Rencana skenario TIDAK berubah (sudah dibuat sampai horizon),
    # jadi data sampai window_end sama persis dengan tanpa --sampai dan yang baru hanya menyambung setelahnya.
    sig_end = win1
    if sampai:
        sig_end = parse_dt(sampai)
        if sig_end < win1 or sig_end > horizon:
            sys.exit(f"--sampai harus antara window_end ({win1:%Y-%m-%d}) dan {horizon:%Y-%m-%d} (window_end + horizon_extra_days)")
    machines = con.execute("SELECT machine_id, machine_type FROM machines ORDER BY machine_id").fetchall()
    if pilih:
        unknown = set(pilih) - {m for m, _ in machines}
        if unknown:
            sys.exit(f"Mesin tidak ada di tabel machines: {sorted(unknown)}")
        machines = [(m, t) for m, t in machines if m in pilih]
    con.executescript(SCHEMA)
    if "timestamp_raw" not in [r[1] for r in con.execute("PRAGMA table_info(synthetic_signals)")]:
        con.execute("ALTER TABLE synthetic_signals ADD COLUMN timestamp_raw TEXT")     # database dari versi 3.0
    for k, (v, u, n) in PARAMS.items():
        con.execute("INSERT INTO generator_params VALUES (?,?,?,?,?)", (k, v, u, PARAM_EVIDENCE.get(k, "E"), n))
    con.commit()
    cols = ["signal_id", "machine_type", "signal_name", "origin", "unit", "value_kind", "normal_mean", "normal_sd", "valid_min", "valid_max"]
    for mid, mt in machines:
        seed = int(cfg.get("seed", mid)) + seed_offset
        sigs = [dict(zip(cols, r)) for r in con.execute(f"SELECT {','.join(cols)} FROM signal_catalog WHERE machine_type=?", (mt,))]
        tcols = [r[1] for r in con.execute("PRAGMA table_info(scenario_templates)")]
        tpl = {}
        for r in con.execute("SELECT * FROM scenario_templates WHERE machine_type=?", (mt,)):
            d = dict(zip(tcols, r))
            tpl[(d["cause_group_id"], d["variant"])] = d
        mix = [(g, v, w) for g, v, w in con.execute("SELECT cause_group_id, variant, weight FROM cause_mix WHERE machine_type=?", (mt,))]
        if not mix:
            sys.exit(f"cause_mix kosong untuk {mt}")
        for g, v, _w in mix:
            if (g, v) not in tpl:
                sys.exit(f"cause_mix memuat ({g},{v}) untuk {mt} tetapi tidak ada cetakan yang cocok")
        # hapus hasil lama mesin ini (fitur yang dibuat dari sinyal lama ikut dihapus karena sudah basi dan menunjuk scenario_log)
        if "synthetic_features" in have:
            n_f = con.execute("DELETE FROM synthetic_features WHERE machine_id=?", (mid,)).rowcount
            if n_f:
                print(f"  catatan: {n_f} nilai fitur lama {mid} dihapus karena sinyalnya dibuat ulang. Jalankan bangun_fitur.py lagi.")
        if "experiment_dataset" in have:              # dataset akhir menunjuk label dan skenario lama, jadi basi juga
            con.execute("DELETE FROM experiment_dataset WHERE record_id IN (SELECT record_id FROM analysis_dataset WHERE machine_id=?)", (mid,))
            con.execute("DELETE FROM analysis_dataset WHERE machine_id=?", (mid,))
            con.execute("DELETE FROM split_log WHERE machine_id=?", (mid,))
        if "experiment_labels" in have:               # label menunjuk scenario_log lama, jadi basi juga
            con.execute("DELETE FROM experiment_window_labels WHERE machine_id=?", (mid,))
            n_l = con.execute("DELETE FROM experiment_labels WHERE machine_id=?", (mid,)).rowcount
            if n_l:
                print(f"  catatan: {n_l} segmen label lama {mid} dihapus. Jalankan python jalankan_semua.py lagi.")
        con.execute("DELETE FROM synthetic_signals WHERE machine_id=?", (mid,))
        con.execute("DELETE FROM data_quality_events WHERE machine_id=?", (mid,))
        con.execute("DELETE FROM scenario_log WHERE machine_id=?", (mid,))
        con.execute("DELETE FROM generator_state WHERE machine_id=?", (mid,))
        rng_plan = random.Random(seed * 1000 + 1)
        rng_sig = random.Random(seed * 1000 + 2)
        pl = Planner(con, cfg, mid, mt, rng_plan, tpl, mix, win0, win1, horizon)
        scen = pl.plan()
        # simpan skenario
        win1_end = sig_end + timedelta(hours=23, minutes=59)
        for s in scen:
            tp = s["tpl"]
            status = "selesai" if s["end"] <= win1_end else "terjadwal"
            typ = s["kind"]
            con.execute("""INSERT INTO scenario_log (scenario_id, machine_id, type, cause_group_id, variant, template_id, ref_event_id, cause_source,
                           start_time_utc, peak_time_utc, stop_start_utc, stop_end_utc, end_time_utc, lead_days, abrupt, label_condition,
                           severity, seed, status, params_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (s["sid"], mid, typ, s["group"], s["variant"], tp["template_id"] if tp else None, s["ref_event"], s["cause_source"],
                         utc(s["start"]), utc(s["peak"]), utc(s["stop_start"]), utc(s["stop_end"]), utc(s["end"]), s["lead_days"], s["abrupt"],
                         tp["label_condition"] if tp else None, s["severity"], seed, status,
                         json.dumps({"effects": [{k: (round(v, 5) if isinstance(v, float) else v) for k, v in e.items()} for e in s["effects"]],
                                     "peak_fraction": round(s["pf"], 3) if s["hump"] else None,
                                     "drift": s.get("drift"), "drift_source": s.get("drift_source"),
                                     "drift_factor": round(s["drift_factor"], 3) if s.get("drift_factor") is not None else None}, ensure_ascii=False)))
        con.commit()
        # sinyal
        rng_mess = random.Random(seed * 1000 + 3)
        gen = Signals(con, cfg, mid, mt, scen, rng_sig, win0, sig_end, sigs, rng_mess)
        out, total = [], [0]

        def flush():
            con.executemany("INSERT INTO synthetic_signals (machine_id, timestamp_utc, signal_name, value_num, value_text, unit, scenario_id, data_source, timestamp_raw) "
                            "VALUES (?,?,?,?,?,?,?,?,?)", out)
            total[0] += len(out)
            out.clear()
        info = gen.run(out, flush)
        flush()
        con.executemany("INSERT INTO data_quality_events (machine_id, type, scope, signal_name, start_time_utc, end_time_utc, n_rows, params_json) "
                        "VALUES (?,?,?,?,?,?,?,?)", info["quality"])
        con.execute("INSERT INTO generator_state VALUES (?,?,?,?,?,?)",
                    (mid, utc(info["last_t"]), json.dumps(info["active"]), json.dumps({"stylus_travel_m": round(info["travel"], 3), "seed": seed,
                     "ar_state": info["ar"], "program_index": info["program_index"], "rng_sig_state": rng_sig.getstate()}),
                    VERSION, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
        con.execute("""INSERT INTO generator_run (started_at, version, machine_id, seed, window_start, window_end, n_rows, n_scenarios, notes)
                       VALUES (?,?,?,?,?,?,?,?,?)""", (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), VERSION, mid, seed,
                                                    cfg.get("window_start"), f"{sig_end:%Y-%m-%d}", total[0], len(scen), "; ".join(pl.notes)))
        con.commit()
        ks = {}
        for s in scen:
            ks[s["kind"]] = ks.get(s["kind"], 0) + 1
        print(f"{mid}: {total[0]} baris sinyal, {len(scen)} skenario {ks}")
        kq = {}
        for e in info["quality"]:
            kq.setdefault(e[1], [0, 0])
            kq[e[1]][0] += 1
            kq[e[1]][1] += e[6]
        print("  kekacauan data (kejadian / baris):", {k: tuple(v) for k, v in sorted(kq.items())})
        for n in pl.notes:
            print("  catatan:", n)
    con.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--mesin", nargs="*", help="machine_id yang dibangkitkan (default: semua)")
    ap.add_argument("--seed-offset", type=int, default=0, help="ditambahkan ke seed di generator_config (ganti untuk data lain)")
    ap.add_argument("--sampai", default=None, help="mode lanjut: bangkitkan sinyal sampai tanggal ini (YYYY-MM-DD), antara window_end dan window_end + horizon_extra_days")
    a = ap.parse_args()
    jalankan(a.db, set(a.mesin or []), a.seed_offset, a.sampai)


if __name__ == "__main__":
    main()
