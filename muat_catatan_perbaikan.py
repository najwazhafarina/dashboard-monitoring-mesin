"""
Pembaca otomatis Excel catatan perbaikan -> database (SQLite).

Pemakaian:
  python muat_catatan_perbaikan.py catatan_perbaikan_template.xlsx            # baca sekali
  python muat_catatan_perbaikan.py catatan_perbaikan_template.xlsx --watch    # baca otomatis tiap file disimpan
  Pilihan: --db dataset.db (default: dataset.db di folder yang sama)

Aturan:
  - Semua atau tidak sama sekali: kalau ada kesalahan, database tidak berubah dan
    pesan menyebut sheet dan baris yang perlu diperbaiki.
  - Isi tabel diganti penuh tiap kali dibaca, jadi hasilnya selalu sama dengan isi Excel.
Tabel yang diisi: repair_events, calibration_results, import_log (sesuai ERD).
  - calibration_id tetap sama setiap kali dibaca: event_id * 100 + urutan baris kalibrasi untuk
    kejadian itu (kejadian 14 baris pertama = 1401, kedua = 1402). Jadi tabel lain yang menunjuk
    calibration_id tidak bergeser setelah impor ulang.
  - Kalau ada nomor kejadian lama yang hilang dari Excel, skrip memberi peringatan (tidak membatalkan).
  - Kalau tabel machines sudah ada di database, setiap Mesin di Excel harus ada di tabel itu (kalau tidak: GAGAL).
    Tambah mesin baru: tulis di sheet Pilihan DAN di bangun_fondasi.py, lalu jalankan keduanya.
  - Kalau tabel cause_priors sudah ada, kejadian CMM dengan penyebab 'belum diketahui' yang belum punya prior
    diberi peringatan: kejadian itu tidak ikut campuran penyebab generator.
"""
import argparse
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import warnings
from datetime import date, datetime, time as dtime

from openpyxl import load_workbook

# Peringatan ini tidak berbahaya: skrip hanya MEMBACA Excel dan tidak pernah menyimpannya kembali,
# jadi dropdown di file Excel tidak berubah.
warnings.filterwarnings("ignore", message="Data Validation extension is not supported")

SHEET_EV, SHEET_CAL, SHEET_OPT = "Kejadian", "Hasil Kalibrasi", "Pilihan"
EV_COLS = ["No", "Mesin", "Tanggal", "Jam", "Sumber tanggal", "Jenis kejadian", "Masalah / gejala",
           "Tindakan", "Penanganan", "Kelompok penyebab", "Status verifikasi", "Catatan"]
CAL_COLS = ["No kejadian", "Parameter", "Titik uji", "Error sebelum", "Error sesudah", "Satuan",
            "Toleransi (+/-)", "Sumber nilai", "Dasar toleransi"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS repair_events (
    event_id INTEGER PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    cause_group_id INTEGER REFERENCES cause_groups(cause_group_id),
    cause_group_name TEXT,
    event_type TEXT NOT NULL,
    event_time TEXT,
    time_of_day TEXT,
    date_source TEXT,
    symptom TEXT NOT NULL,
    action TEXT,
    handled_by TEXT,
    source TEXT,
    verification_status TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS calibration_results (
    calibration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES repair_events(event_id),
    machine_id TEXT NOT NULL REFERENCES machines(machine_id),
    parameter TEXT NOT NULL,
    test_point TEXT,
    error_before REAL,
    error_after REAL,
    unit TEXT,
    tolerance REAL,
    within_tolerance_before INTEGER,
    value_source TEXT,
    tolerance_basis TEXT
);
CREATE TABLE IF NOT EXISTS import_log (
    loaded_at TEXT, source_file TEXT, n_events INTEGER, n_calibrations INTEGER, status TEXT, message TEXT
);
"""


class FileTerkunci(Exception):
    """File Excel sedang dipakai program lain (Excel, OneDrive, antivirus)."""

def salin_sementara(path, percobaan=8, jeda=1.5):
    """Salin Excel ke file sementara lalu baca salinannya. Kalau file sedang dikunci
    (Errno 13), coba lagi beberapa kali sebelum menyerah."""
    terakhir = None
    for i in range(percobaan):
        try:
            fd, tmp = tempfile.mkstemp(suffix=".xlsx")
            os.close(fd)
            shutil.copyfile(path, tmp)
            return tmp
        except PermissionError as ex:
            terakhir = ex
            try:
                os.remove(tmp)
            except Exception:
                pass
            time.sleep(jeda)
    raise FileTerkunci(str(terakhir))

def kosong(v):
    return v is None or (isinstance(v, str) and v.strip() == "")

def teks(v):
    return None if kosong(v) else str(v).strip()

def baca_pilihan(wb):
    """Daftar pilihan dibaca dari sheet Pilihan, jadi menambah pilihan di Excel langsung berlaku."""
    ws = wb[SHEET_OPT]
    out = {}
    for col in range(1, ws.max_column + 1):
        nama = ws.cell(row=1, column=col).value
        if kosong(nama):
            continue
        out[nama] = {str(ws.cell(row=r, column=col).value).strip()
                     for r in range(2, 60) if not kosong(ws.cell(row=r, column=col).value)
                     and not str(ws.cell(row=r, column=col).value).startswith("Untuk menambah")}
    return out

def cek_header(ws, harapan, galat):
    nyata = [ws.cell(row=1, column=i + 1).value for i in range(len(harapan))]
    if [str(x).strip() if x else x for x in nyata] != harapan:
        galat.append(f"[{ws.title}] baris 1: judul kolom berubah. Harapan: {harapan}")
        return False
    return True

def parse_tanggal(v, galat, lokasi):
    if kosong(v):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            return datetime.strptime(s, "%Y-%m-%d").date().isoformat()
        except ValueError:
            pass
    galat.append(f"{lokasi}: Tanggal '{s}' tidak valid (contoh benar: 2025-11-14)")
    return None

def parse_jam(v, galat, lokasi):
    if kosong(v):
        return None
    if isinstance(v, dtime):
        return v.strftime("%H:%M")
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1:
        menit = int(round(v * 24 * 60)) % (24 * 60)
        return f"{menit // 60:02d}:{menit % 60:02d}"
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    galat.append(f"{lokasi}: Jam '{s}' tidak valid (contoh benar: 07:30)")
    return None

def angka(v, galat, lokasi, nama, wajib=False):
    if kosong(v):
        if wajib:
            galat.append(f"{lokasi}: {nama} wajib diisi")
        return None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        galat.append(f"{lokasi}: {nama} '{v}' bukan angka")
        return None

def baca_excel(path):
    wb = load_workbook(path, data_only=True)
    for s in (SHEET_EV, SHEET_CAL, SHEET_OPT):
        if s not in wb.sheetnames:
            return None, None, [f"Sheet '{s}' tidak ditemukan"], []
    galat, peringatan = [], []
    pil = baca_pilihan(wb)

    def cek_pilihan(val, nama_pilihan, lokasi, kolom):
        if val is not None and val not in pil.get(nama_pilihan, set()):
            galat.append(f"{lokasi}: {kolom} '{val}' tidak ada di daftar Pilihan ({nama_pilihan})")

    # ---- Kejadian ----
    ws = wb[SHEET_EV]
    events, nomor = [], set()
    if cek_header(ws, EV_COLS, galat):
        for r in range(2, ws.max_row + 1):
            baris = [ws.cell(row=r, column=c).value for c in range(1, 13)]
            if all(kosong(x) for x in baris):
                continue
            lok = f"[{SHEET_EV}] baris {r}"
            no, mesin, tgl, jam, sumber, jenis, masalah, tindakan, tangan, penyebab, verif, cat = baris
            if kosong(no):
                galat.append(f"{lok}: No wajib diisi"); continue
            try:
                no_i = int(float(no))
            except ValueError:
                galat.append(f"{lok}: No '{no}' bukan bilangan bulat"); continue
            if no_i in nomor:
                galat.append(f"{lok}: No {no_i} dipakai dua kali")
            nomor.add(no_i)
            mesin, jenis, masalah = teks(mesin), teks(jenis), teks(masalah)
            for nama, val in (("Mesin", mesin), ("Jenis kejadian", jenis), ("Masalah / gejala", masalah)):
                if val is None:
                    galat.append(f"{lok}: {nama} wajib diisi")
            sumber, tangan, penyebab, verif = teks(sumber), teks(tangan), teks(penyebab), teks(verif)
            cek_pilihan(mesin, "Mesin", lok, "Mesin")
            cek_pilihan(jenis, "Jenis kejadian", lok, "Jenis kejadian")
            cek_pilihan(sumber, "Sumber", lok, "Sumber tanggal")
            cek_pilihan(tangan, "Penanganan", lok, "Penanganan")
            cek_pilihan(penyebab, "Kelompok penyebab", lok, "Kelompok penyebab")
            cek_pilihan(verif, "Status verifikasi", lok, "Status verifikasi")
            tanggal = parse_tanggal(tgl, galat, lok)
            jam_s = parse_jam(jam, galat, lok)
            if tanggal is None and kosong(tgl):
                peringatan.append(f"{lok}: Tanggal kosong (diperbolehkan)")
            gid = None
            if penyebab and re.match(r"^\d+", penyebab):
                gid = int(re.match(r"^\d+", penyebab).group())
            events.append(dict(event_id=no_i, machine_id=mesin, cause_group_id=gid, cause_group_name=penyebab,
                               event_type=jenis, event_time=tanggal, time_of_day=jam_s, date_source=sumber,
                               symptom=masalah, action=teks(tindakan), handled_by=tangan,
                               verification_status=verif, notes=teks(cat), _row=r))

    # ---- Hasil kalibrasi ----
    cals = []
    urutan = {}  # berapa baris kalibrasi yang sudah dibaca per kejadian
    ev_by_id = {e["event_id"]: e for e in events}
    ws = wb[SHEET_CAL]
    if cek_header(ws, CAL_COLS, galat):
        for r in range(2, ws.max_row + 1):
            baris = [ws.cell(row=r, column=c).value for c in range(1, 10)]
            if all(kosong(x) for x in baris):
                continue
            lok = f"[{SHEET_CAL}] baris {r}"
            no, par, titik, sebelum, sesudah, satuan, tol, sumber, dasar = baris
            if kosong(no):
                galat.append(f"{lok}: No kejadian wajib diisi"); continue
            try:
                no_i = int(float(no))
            except ValueError:
                galat.append(f"{lok}: No kejadian '{no}' bukan bilangan bulat"); continue
            if no_i not in ev_by_id:
                galat.append(f"{lok}: No kejadian {no_i} tidak ada di sheet Kejadian"); continue
            elif ev_by_id[no_i]["event_type"] != "kalibrasi":
                peringatan.append(f"{lok}: kejadian {no_i} berjenis '{ev_by_id[no_i]['event_type']}', bukan kalibrasi")
            par = teks(par)
            if par is None:
                galat.append(f"{lok}: Parameter wajib diisi")
            sb = angka(sebelum, galat, lok, "Error sebelum", wajib=True)
            ss = angka(sesudah, galat, lok, "Error sesudah")
            tl = angka(tol, galat, lok, "Toleransi", wajib=True)
            if tl is not None and tl <= 0:
                galat.append(f"{lok}: Toleransi harus lebih dari 0")
            satuan, sumber = teks(satuan), teks(sumber)
            cek_pilihan(satuan, "Satuan", lok, "Satuan")
            cek_pilihan(sumber, "Sumber", lok, "Sumber nilai")
            dalam = None if (sb is None or tl is None) else int(abs(sb) <= tl)
            urutan[no_i] = urutan.get(no_i, 0) + 1
            if urutan[no_i] > 99:
                galat.append(f"{lok}: kejadian {no_i} punya lebih dari 99 baris kalibrasi")
                continue
            cals.append(dict(calibration_id=no_i * 100 + urutan[no_i], event_id=no_i,
                             machine_id=ev_by_id[no_i]["machine_id"], parameter=par,
                             test_point=teks(titik), error_before=sb, error_after=ss, unit=satuan,
                             tolerance=tl, within_tolerance_before=dalam, value_source=sumber,
                             tolerance_basis=teks(dasar)))
    return events, cals, galat, peringatan

def simpan(db_path, events, cals, sumber_file):
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        with con:  # satu transaksi: gagal berarti semuanya batal
            con.execute("DELETE FROM calibration_results")
            con.execute("DELETE FROM repair_events")
            for e in events:
                con.execute("""INSERT INTO repair_events (event_id, machine_id, cause_group_id, cause_group_name,
                    event_type, event_time, time_of_day, date_source, symptom, action, handled_by, source,
                    verification_status, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (e["event_id"], e["machine_id"], e["cause_group_id"], e["cause_group_name"], e["event_type"],
                     e["event_time"], e["time_of_day"], e["date_source"], e["symptom"], e["action"],
                     e["handled_by"], "excel:" + os.path.basename(sumber_file), e["verification_status"], e["notes"]))
            for c in cals:
                con.execute("""INSERT INTO calibration_results (calibration_id, event_id, machine_id, parameter,
                    test_point, error_before, error_after, unit, tolerance, within_tolerance_before, value_source,
                    tolerance_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (c["calibration_id"], c["event_id"], c["machine_id"], c["parameter"], c["test_point"], c["error_before"],
                     c["error_after"], c["unit"], c["tolerance"], c["within_tolerance_before"],
                     c["value_source"], c["tolerance_basis"]))
            con.execute("INSERT INTO import_log VALUES (?,?,?,?,?,?)",
                        (datetime.now().isoformat(timespec="seconds"), os.path.basename(sumber_file),
                         len(events), len(cals), "ok", ""))
    finally:
        con.close()

def data_hilir_ada(db_path):
    """True kalau sinyal dummy sudah pernah dibangkitkan (artinya sudah basi setelah Excel berubah)."""
    try:
        con = sqlite3.connect(db_path)
        try:
            ada = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='synthetic_signals'").fetchone()
            return bool(ada and con.execute("SELECT 1 FROM synthetic_signals LIMIT 1").fetchone())
        finally:
            con.close()
    except sqlite3.Error:
        return False


def periksa_terhadap_db(db_path, events):
    """Pemeriksaan silang ke tabel lain di database (kalau sudah ada). Kembalikan (galat, peringatan)."""
    galat, peringatan = [], []
    if not os.path.exists(db_path):
        return galat, peringatan
    try:
        con = sqlite3.connect(db_path)
        try:
            tabel = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            tipe = {}
            if "machines" in tabel:
                tipe = {m: t for m, t in con.execute("SELECT machine_id, machine_type FROM machines")}
                for e in events:
                    if e["machine_id"] not in tipe:
                        galat.append(f"[{SHEET_EV}] baris {e['_row']}: Mesin '{e['machine_id']}' belum ada di tabel machines. "
                                     "Tambahkan juga di bangun_fondasi.py lalu jalankan skrip itu, kemudian muat ulang Excel.")
            else:
                peringatan.append("tabel machines belum ada: pemeriksaan mesin ke database dilewati (jalankan bangun_fondasi.py)")
            if "cause_priors" in tabel:
                punya = {r[0] for r in con.execute("SELECT DISTINCT event_id FROM cause_priors")}
                for e in events:
                    if e["cause_group_id"] is None and e["event_id"] not in punya and tipe.get(e["machine_id"], "CMM") == "CMM":
                        peringatan.append(f"[{SHEET_EV}] baris {e['_row']}: kejadian {e['event_id']} penyebabnya 'belum diketahui' dan belum punya "
                                          "prior di cause_priors; kejadian ini tidak ikut campuran penyebab generator. "
                                          "Isi kelompok penyebabnya, atau tambahkan prior di bangun_fondasi.py.")
        finally:
            con.close()
    except sqlite3.Error as ex:
        peringatan.append(f"database tidak bisa dibaca untuk pemeriksaan silang ({ex})")
    return galat, peringatan

def id_lama_hilang(db_path, events):
    """Nomor kejadian yang ada di database tapi sudah tidak ada di Excel (peringatan saja)."""
    if not os.path.exists(db_path):
        return []
    try:
        con = sqlite3.connect(db_path)
        try:
            lama = {r[0] for r in con.execute("SELECT event_id FROM repair_events")}
        finally:
            con.close()
    except sqlite3.Error:
        return []
    baru = {e["event_id"] for e in events}
    return sorted(lama - baru)

def catat_gagal(db_path, sumber_file, galat):
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        with con:
            con.execute("INSERT INTO import_log VALUES (?,?,?,?,?,?)",
                        (datetime.now().isoformat(timespec="seconds"), os.path.basename(sumber_file),
                         0, 0, "gagal", "; ".join(galat[:5])))
    finally:
        con.close()

def jalankan(path, db_path):
    """Kembalikan 'ok', 'gagal' (isi Excel salah), atau 'terkunci' (file sedang dipakai program lain)."""
    tmp = None
    try:
        tmp = salin_sementara(path)
        events, cals, galat, peringatan = baca_excel(tmp)
    except FileTerkunci:
        print("  File Excel sedang dipakai program lain (Excel, OneDrive, atau antivirus).")
        print("  Database tidak diubah. Skrip akan mencoba lagi otomatis; kalau terus gagal,")
        print("  simpan lalu tutup file di Excel sebentar, atau pindahkan folder ini keluar dari OneDrive.")
        return "terkunci"
    except Exception as ex:  # file rusak, bukan xlsx, dll
        galat, events, cals, peringatan = [f"Tidak bisa membaca file: {ex}"], None, None, []
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
    if events is not None and not galat:
        g2, p2 = periksa_terhadap_db(db_path, events)
        galat, peringatan = galat + g2, peringatan + p2
    for p in peringatan:
        print("  peringatan:", p)
    if galat:
        print(f"GAGAL: {len(galat)} kesalahan. Database tidak diubah.")
        for g in galat:
            print("  -", g)
        try:
            catat_gagal(db_path, path, galat)
        except Exception:
            pass
        return "gagal"
    hilang = id_lama_hilang(db_path, events)
    if hilang:
        print(f"  peringatan: nomor kejadian {hilang} ada di database tapi tidak ada lagi di Excel."
              " Kalau barisnya sengaja dihapus, abaikan; tabel lain yang menunjuk nomor itu perlu dicek.")
    simpan(db_path, events, cals, path)
    print(f"OK: {len(events)} kejadian dan {len(cals)} hasil kalibrasi dimuat ke {db_path}")
    if data_hilir_ada(db_path):
        print("  peringatan: sinyal dummy dan fitur di database ini dibuat dari catatan yang LAMA. "
              "Jalankan 'python jalankan_semua.py' supaya ikut diperbarui.")
    return "ok"

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("excel")
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.db"))
    ap.add_argument("--watch", action="store_true", help="baca ulang otomatis tiap file Excel disimpan")
    ap.add_argument("--interval", type=float, default=3.0, help="detik antar pengecekan (mode watch)")
    a = ap.parse_args()
    if not os.path.exists(a.excel):
        print("File tidak ditemukan:", a.excel); sys.exit(2)
    hasil = jalankan(a.excel, a.db)
    if not a.watch:
        sys.exit(0 if hasil == "ok" else 1)
    print(f"Mode watch aktif. Menunggu perubahan pada {a.excel} (Ctrl+C untuk berhenti)")
    terakhir = os.path.getmtime(a.excel)
    tertunda = (hasil == "terkunci")  # kalau terkunci, coba lagi tanpa menunggu file berubah
    try:
        while True:
            time.sleep(a.interval)
            try:
                m = os.path.getmtime(a.excel)
            except FileNotFoundError:
                continue
            if m != terakhir or tertunda:
                if m != terakhir:
                    time.sleep(1.0)  # beri waktu Excel selesai menyimpan
                    terakhir = os.path.getmtime(a.excel)
                    print(datetime.now().strftime("[%H:%M:%S] perubahan terdeteksi"))
                else:
                    print(datetime.now().strftime("[%H:%M:%S] mencoba membaca ulang"))
                tertunda = (jalankan(a.excel, a.db) == "terkunci")
    except KeyboardInterrupt:
        print("Berhenti.")

if __name__ == "__main__":
    main()