"""Backend API (FastAPI). Pintu masuk: autentikasi -> pengendali -> validasi (Pydantic) -> layanan -> repositori (SQLite).
Jalankan dari folder magang_ahm:  python -m backend.seed   lalu   python -m uvicorn backend.main:app --reload   (dokumentasi interaktif: http://127.0.0.1:8000/docs)
Hak akses memakai izin per modul dan aksi (tabel permissions), bukan nama peran yang ditulis tetap di kode."""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from . import layanan_integrasi as li
from .layanan_admin import router as router_admin
from .layanan_pemeliharaan import router as router_pemeliharaan
from . import layanan_akun
from . import layanan_alert
from . import layanan_analisis
from . import layanan_perencanaan
from . import layanan_stok
from . import layanan_operasional
from . import layanan_laporan
from . import layanan_sistem
from . import layanan_notifikasi
from . import layanan_siklus
from . import layanan_stabilitas
from . import layanan_proyeksi
from . import layanan_iklim
from . import layanan_live
from . import layanan_ringkasan
from . import layanan_lampiran
from . import layanan_sumber_data
from . import pengaturan
from . import layanan_pantau as pantau
from . import layanan_prediksi as lp
from .audit import catat
from .db import get_db, init_db
from .dokumentasi import pasang
from .security import buat_token, butuh_izin, hash_password, user_saat_ini, verify_password

app = FastAPI(title="API Pemeliharaan Prediktif (CMM dan Contour)", version="0.2", docs_url=None)
# CORS: izinkan front end yang berjalan di alamat lain (mis. Vite di localhost:5173). Daftar asal bisa diganti lewat variabel lingkungan CORS_ORIGINS (dipisah koma).
import os
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
init_db().close()


def now():
    return datetime.now(timezone.utc).isoformat()


# ---------- autentikasi
@app.post("/api/auth/login", tags=["Autentikasi"])
def login(form: OAuth2PasswordRequestForm = Depends(), db=Depends(get_db)):
    """Masuk dengan username ATAU email (isi salah satunya di kolom username) dan kata sandi. Role ditentukan akun, bukan dipilih saat login."""
    ident = form.username.strip()
    u = db.execute("SELECT u.*, r.role_name, r.display_name FROM users u JOIN roles r USING(role_id) WHERE lower(u.username)=lower(?) OR lower(u.email)=lower(?)", (ident, ident)).fetchone()
    if u and u["account_status"] == "aktif" and verify_password(form.password, u["password_hash"]):
        catat(db, {"user_id": u["user_id"], "username": u["username"]}, "login", "auth", "user", u["user_id"])
        return {"access_token": buat_token(u["user_id"], u["role_name"]), "token_type": "bearer", "role": u["role_name"], "role_tampil": u["display_name"] or u["role_name"], "full_name": u["full_name"]}
    pesan = layanan_akun.status_pengajuan(db, ident, form.password)   # akun belum disetujui atau ditolak: dijelaskan hanya bila kata sandinya benar
    if pesan:
        catat(db, None, "login_ditolak_pengajuan", "auth", "account_request", None, {"alasan": "pengajuan akun belum disetujui atau ditolak"}, username=ident)
        raise HTTPException(403, pesan)
    catat(db, None, "login_gagal", "auth", "user", None, {"alasan": "username/email atau kata sandi salah, atau akun tidak aktif"}, username=ident)
    raise HTTPException(401, "Username/email atau kata sandi salah")


@app.get("/api/auth/me", tags=["Autentikasi"])
def me(u=Depends(user_saat_ini)):
    return {"user_id": u["user_id"], "username": u["username"], "full_name": u["full_name"], "role": u["role"], "role_tampil": u["role_tampil"], "izin": sorted(u["izin"])}


class GantiKataSandi(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128, description="Minimal 8 karakter dan berbeda dari yang sekarang")


@app.post("/api/auth/change-password", tags=["Autentikasi"])
def ganti_kata_sandi(b: GantiKataSandi, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Pengguna mengganti kata sandinya sendiri (wajib menyebut kata sandi saat ini). Galat memakai 400, bukan 401, supaya klien tidak mengira sesinya habis.
    Catatan: token yang sudah terbit tetap berlaku sampai kedaluwarsa (token tanpa status); untuk memaksa keluar semua perangkat, nonaktifkan lalu aktifkan akun."""
    baris = db.execute("SELECT password_hash FROM users WHERE user_id=?", (u["user_id"],)).fetchone()
    if not baris or not verify_password(b.current_password, baris["password_hash"]):
        catat(db, u, "ganti_kata_sandi_gagal", "auth", "user", u["user_id"], {"alasan": "kata sandi saat ini salah"})
        raise HTTPException(400, "Kata sandi saat ini salah")
    if b.new_password == b.current_password:
        raise HTTPException(422, "Kata sandi baru harus berbeda dari yang sekarang")
    db.execute("UPDATE users SET password_hash=?, updated_at=? WHERE user_id=?", (hash_password(b.new_password), datetime.now(timezone.utc).isoformat(), u["user_id"]))
    db.commit()
    catat(db, u, "ganti_kata_sandi", "auth", "user", u["user_id"])      # kata sandi tidak pernah dicatat
    return {"ok": True}


# ---------- informasi sistem
@app.get("/api/system/info", tags=["Sistem"])
def info_sistem(db=Depends(get_db), u=Depends(butuh_izin("overview.lihat"))):
    model = []
    for kode in ("CMM1", "CONTOUR1"):
        try:
            i = lp.model_mesin(kode)
            model.append({"machine_code": kode, "model_name": i["model_name"], "model_version": i["version"], "ambang_sedang": i["ambang_sedang"], "ambang_tinggi": i["ambang_tinggi"],
                          "generator_version": i.get("generator_version"), "simulasi": bool(i.get("generator_version"))})
        except FileNotFoundError:
            model.append({"machine_code": kode, "model_name": None, "tersedia": False})
    n = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("machines", "users", "prediction_results", "alerts", "maintenance_records", "audit_logs")}
    return {"aplikasi": app.title, "versi": app.version, "label_simulasi": lp.LABEL_SIMULASI, "model": model, "jumlah_data": n}


# ---------- jalur 1: manajemen mesin
STATUS_SIKLUS = "^(commissioning|aktif|perawatan|nonaktif|decommissioned)$"   # status siklus hidup: RANCANGAN, perlu persetujuan AHM


class MesinBaru(BaseModel):
    machine_code: str = Field(min_length=2, max_length=30)
    machine_name: str
    machine_type: str
    location: Optional[str] = None
    installation_date: Optional[str] = None
    serial_number: Optional[str] = None
    description: Optional[str] = None
    plant: Optional[str] = None
    area: Optional[str] = None
    line: Optional[str] = None
    machine_status: str = Field("aktif", pattern=STATUS_SIKLUS)


class MesinUbah(BaseModel):
    machine_name: Optional[str] = None
    location: Optional[str] = None
    machine_status: Optional[str] = Field(None, pattern=STATUS_SIKLUS, description="commissioning, aktif, perawatan, nonaktif, atau decommissioned")
    serial_number: Optional[str] = None
    description: Optional[str] = None
    plant: Optional[str] = None
    area: Optional[str] = None
    line: Optional[str] = None
    specification: Optional[dict] = Field(None, description="Spesifikasi teknis dan parameter referensi (objek bebas, mis. {\"akurasi_um\": 1.9})")
    configuration: Optional[dict] = Field(None, description="Ambang pemantauan: terlambat_menit, hilang_menit, kualitas_tidak_berubah_jam, quality_rate_min (bilangan bulat positif; quality_rate_min maksimal 100, kosong = aturan alert kualitas nonaktif)")


KUNCI_KONFIGURASI = ("terlambat_menit", "hilang_menit", "kualitas_tidak_berubah_jam", "quality_rate_min")


def _mesin_lengkap(m):
    d = dict(m)
    for k in ("specification", "configuration"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else None
        except ValueError:
            d[k] = None
    d["konfigurasi_berlaku"] = pantau.konfigurasi_mesin(m)
    return d


def _rul_ringkas(p):
    """RUL (sisa waktu sampai berhenti, hari) dari prediksi terakhir, bentuk ringkas untuk daftar mesin.
    status: ok (ada angka), tidak_berlaku (risiko RENDAH, tidak dihitung), tidak_tersedia (model RUL belum ada), belum_ada (prediksi lama sebelum fitur RUL)."""
    st = p["rul_status"]
    if st == "ok" and p["rul_days"] is not None:
        return {"status": "ok", "hari": round(p["rul_days"], 1), "bawah": round(p["rul_low"], 1) if p["rul_low"] is not None else None, "atas": round(p["rul_high"], 1) if p["rul_high"] is not None else None}
    return {"status": st if st in ("tidak_berlaku", "tidak_tersedia") else "belum_ada", "hari": None, "bawah": None, "atas": None}


@app.get("/api/machines", tags=["Mesin"])
def daftar_mesin(db=Depends(get_db), u=Depends(butuh_izin("machine.lihat"))):
    """Daftar mesin dengan ringkasan kondisi (prediksi terakhir termasuk RUL, peringatan terbuka, kesegaran data)."""
    out = []
    for m in db.execute("SELECT * FROM machines ORDER BY machine_code").fetchall():
        d = dict(m)
        p = db.execute("SELECT health_status, health_index, risk_level, predicted_at, is_simulated, rul_days, rul_low, rul_high, rul_status FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (m["machine_id"],)).fetchone()
        d["kondisi"] = {"health_status": p["health_status"], "health_index": p["health_index"], "risk_level": p["risk_level"], "prediksi_terakhir": p["predicted_at"], "simulasi": bool(p["is_simulated"]),
                        "rul": _rul_ringkas(p)} if p else None
        d["peringatan_terbuka"] = db.execute("SELECT COUNT(*) FROM alerts WHERE machine_id=? AND alert_status IN ('baru','diakui')", (m["machine_id"],)).fetchone()[0]
        d["kesegaran_data"] = pantau.kesegaran(db, m["machine_id"], pantau.konfigurasi_mesin(m))["status"]
        out.append(d)
    return out


@app.get("/api/machines/{machine_id}", tags=["Mesin"])
def detail_mesin(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("machine.lihat"))):
    """Pusat informasi satu mesin: identitas, lokasi, spesifikasi, konfigurasi, prediksi terakhir, peringatan terbuka, dan pemeliharaan berjalan."""
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    p = db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY COALESCE(window_start, predicted_at) DESC, prediction_id DESC LIMIT 1", (machine_id,)).fetchone()
    n = db.execute("SELECT COUNT(*) FROM alerts WHERE machine_id=? AND alert_status IN ('baru','diakui')", (machine_id,)).fetchone()[0]
    pem = db.execute("SELECT COUNT(*) FROM maintenance_records WHERE machine_id=? AND maintenance_status IN ('diajukan','dijadwalkan','dikerjakan')", (machine_id,)).fetchone()[0]
    return {**_mesin_lengkap(m), "prediksi_terakhir": lp.beri_label(dict(p)) if p else None, "peringatan_terbuka": n, "pemeliharaan_berjalan": pem,
            "kesegaran_data": pantau.kesegaran(db, machine_id, pantau.konfigurasi_mesin(m))}


@app.post("/api/machines", status_code=201, tags=["Mesin"])
def tambah_mesin(b: MesinBaru, db=Depends(get_db), u=Depends(butuh_izin("machine.tambah"))):
    if db.execute("SELECT 1 FROM machines WHERE machine_code=?", (b.machine_code,)).fetchone():
        raise HTTPException(409, "Kode mesin sudah ada")
    t = now()
    cur = db.execute("INSERT INTO machines(machine_code, machine_name, machine_type, location, installation_date, machine_status, serial_number, description, plant, area, line, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (b.machine_code, b.machine_name, b.machine_type, b.location, b.installation_date, b.machine_status, b.serial_number, b.description, b.plant, b.area, b.line, t, t))
    db.execute("INSERT INTO machine_history(machine_id, user_id, username, changed_at, field, old_value, new_value) VALUES (?,?,?,?,?,?,?)",
               (cur.lastrowid, u["user_id"], u["username"], t, "dibuat", None, b.machine_code))
    db.commit()
    catat(db, u, "tambah_mesin", "machine", "machine", cur.lastrowid, {"machine_code": b.machine_code, "machine_type": b.machine_type})
    return {"machine_id": cur.lastrowid}


@app.patch("/api/machines/{machine_id}", tags=["Mesin"])
def ubah_mesin(machine_id: int, b: MesinUbah, db=Depends(get_db), u=Depends(butuh_izin("machine.ubah"))):
    """Ubah data mesin. Setiap field yang benar-benar berubah dicatat di riwayat mesin (GET /api/machines/{id}/history) dan log audit."""
    data = {k: v for k, v in b.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(422, "Tidak ada field yang diubah")
    lama = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not lama:
        raise HTTPException(404, "Mesin tidak ditemukan")
    if "configuration" in data:
        asing = [k for k in data["configuration"] if k not in KUNCI_KONFIGURASI]
        salah = [k for k, v in data["configuration"].items() if k in KUNCI_KONFIGURASI and (not isinstance(v, int) or isinstance(v, bool) or v <= 0 or (k == "quality_rate_min" and v > 100))]
        if asing or salah:
            raise HTTPException(422, f"Konfigurasi tidak valid. Kunci yang boleh: {', '.join(KUNCI_KONFIGURASI)} (bilangan bulat positif; quality_rate_min maksimal 100). Bermasalah: {', '.join(asing + salah)}")
        data["configuration"] = {**(json.loads(lama["configuration"]) if lama["configuration"] else {}), **data["configuration"]}
    simpan = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v) for k, v in data.items()}
    berubah = {k: (lama[k], v) for k, v in simpan.items() if lama[k] != v}
    t = now()
    db.execute(f"UPDATE machines SET {', '.join(k + '=?' for k in simpan)}, updated_at=? WHERE machine_id=?", (*simpan.values(), t, machine_id))
    for k, (o, n) in berubah.items():
        db.execute("INSERT INTO machine_history(machine_id, user_id, username, changed_at, field, old_value, new_value) VALUES (?,?,?,?,?,?,?)", (machine_id, u["user_id"], u["username"], t, k, o, n))
    db.commit()
    catat(db, u, "ubah_mesin", "machine", "machine", machine_id, {k: {"dari": o, "menjadi": n} for k, (o, n) in berubah.items()})
    return {"ok": True, "berubah": sorted(berubah)}


# ---------- jalur 3: prediksi
class PermintaanPrediksi(BaseModel):
    window_start: Optional[str] = Field(None, description="Awal jendela (UTC, mis. 2026-10-28T08:00:00Z). Kosong = jendela terbaru yang punya fitur.")
    sumber: str = Field("dataset", pattern="^(dataset|live)$", description="dataset = fitur dari dataset.db; live = fitur dari sinyal live (butuh impor stream + sensor tambahan, memakan waktu puluhan detik)")


@app.post("/api/machines/{machine_id}/predict", status_code=201, tags=["Prediksi"])
def prediksi_mesin(machine_id: int, b: PermintaanPrediksi = PermintaanPrediksi(), db=Depends(get_db), u=Depends(butuh_izin("prediction.buat"))):
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    try:
        pid, aid = lp.jalankan(db, m, b.window_start, sumber=b.sumber)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    d = lp.detail(db, pid)
    d["alert_id"] = aid
    catat(db, u, "jalankan_prediksi", "prediction", "prediction", pid, {"machine_id": machine_id, "sumber": b.sumber, "risiko": d["risk_level"], "skor": round(d["prediction_score"], 4)})
    return d


@app.get("/api/machines/{machine_id}/predictions", tags=["Prediksi"])
def riwayat_prediksi(machine_id: int, limit: int = Query(20, ge=1, le=200), db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    return [lp.beri_label(dict(r)) for r in db.execute("SELECT * FROM prediction_results WHERE machine_id=? ORDER BY prediction_id DESC LIMIT ?", (machine_id, limit))]


@app.get("/api/predictions/{prediction_id}", tags=["Prediksi"])
def detail_prediksi(prediction_id: int, db=Depends(get_db), u=Depends(butuh_izin("prediction.lihat"))):
    d = lp.detail(db, prediction_id)
    if not d:
        raise HTTPException(404, "Prediksi tidak ditemukan")
    return d


# ---------- jalur 4: peringatan

# ---------- jalur 2: integrasi data mesin
class Sinyal(BaseModel):
    recorded_at: str = Field(description="UTC, mis. 2026-10-29T00:00:00Z")
    signal_name: str
    value_num: Optional[float] = None
    value_text: Optional[str] = None
    unit: Optional[str] = None


class BatchSinyal(BaseModel):
    signals: list[Sinyal] = Field(min_length=1, max_length=20000)


def _mesin_atau_404(db, machine_id):
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    return m


@app.post("/api/machines/{machine_id}/signals", status_code=201, tags=["Integrasi data"])
def kirim_sinyal(machine_id: int, b: BatchSinyal, db=Depends(get_db), u=Depends(butuh_izin("monitoring.tambah"))):
    """Penerima sinyal sensor tambahan (getaran, jitter, suhu, dst.) dari gateway sensor. Idempoten."""
    _mesin_atau_404(db, machine_id)
    bad = [s for s in b.signals if s.value_num is None and s.value_text is None]
    if bad:
        raise HTTPException(422, "Setiap sinyal harus punya value_num atau value_text")
    n = li.simpan_sinyal(db, machine_id, [(s.recorded_at, s.signal_name, s.value_num, s.value_text, s.unit) for s in b.signals])
    catat(db, u, "kirim_sinyal", "monitoring", "machine", machine_id, {"dikirim": len(b.signals), "disimpan": n})
    return {"disimpan": n}


@app.post("/api/machines/{machine_id}/import-stream", tags=["Integrasi data"])
def impor_stream(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("monitoring.kerjakan"))):
    """Salin pengamatan baru dari live_stream.db (hasil stream_client.py) ke machine_signals."""
    try:
        hasil = li.impor_stream(db, _mesin_atau_404(db, machine_id))
    except LookupError as e:
        raise HTTPException(404, str(e))
    catat(db, u, "impor_stream", "monitoring", "machine", machine_id, hasil if isinstance(hasil, dict) else None)
    return hasil


@app.get("/api/machines/{machine_id}/signals/latest", tags=["Integrasi data"])
def sinyal_terbaru(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    _mesin_atau_404(db, machine_id)
    rows = db.execute("""SELECT s.signal_name, s.recorded_at, s.value_num, s.value_text, s.unit, s.data_quality_status FROM machine_signals s
                         JOIN (SELECT signal_name, MAX(recorded_at) t FROM machine_signals WHERE machine_id=? GROUP BY signal_name) x
                         ON x.signal_name=s.signal_name AND x.t=s.recorded_at WHERE s.machine_id=? ORDER BY s.signal_name""", (machine_id, machine_id)).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/machines/{machine_id}/stream-status", tags=["Integrasi data"])
def status_stream(machine_id: int, db=Depends(get_db), u=Depends(butuh_izin("monitoring.lihat"))):
    _mesin_atau_404(db, machine_id)
    cp = db.execute("SELECT * FROM stream_checkpoints WHERE machine_id=?", (machine_id,)).fetchone()
    n = db.execute("SELECT COUNT(*), MIN(recorded_at), MAX(recorded_at) FROM machine_signals WHERE machine_id=?", (machine_id,)).fetchone()
    return {"checkpoint": dict(cp) if cp else None, "jumlah_sinyal": n[0], "dari": n[1], "sampai": n[2]}


app.include_router(layanan_akun.publik)
app.include_router(layanan_akun.admin)
app.include_router(pantau.router)
app.include_router(layanan_alert.router)
app.include_router(layanan_analisis.router)
app.include_router(layanan_stabilitas.router)
app.include_router(layanan_proyeksi.router)
app.include_router(layanan_iklim.router)
app.include_router(layanan_perencanaan.router)   # harus sebelum router_pemeliharaan: /api/maintenance/dashboard dan lainnya tidak boleh ditangkap /api/maintenance/{id}
app.include_router(router_pemeliharaan)
app.include_router(layanan_stok.router)
app.include_router(router_admin)
app.include_router(layanan_operasional.router)
app.include_router(layanan_laporan.router)
app.include_router(layanan_sistem.router)
app.include_router(pengaturan.router)
app.include_router(layanan_notifikasi.router)
app.include_router(layanan_siklus.router)
app.include_router(layanan_live.router)
app.include_router(layanan_ringkasan.router)
app.include_router(layanan_lampiran.router)
app.include_router(layanan_sumber_data.router)


@app.on_event("startup")
def _nyalakan_pemantau_model():
    # Pemantau model berjalan di belakang layar (utas). Jalankan server dengan satu proses saja. Dimatikan dengan MODEL_PEMANTAU=0.
    if os.environ.get("MODEL_PEMANTAU", "1") != "0":
        layanan_siklus.mulai_pemantau()


@app.on_event("startup")
def _nyalakan_evaluasi_alert():
    # Evaluasi aturan alert berjalan otomatis di belakang layar (utas). Satu proses server saja. Dimatikan dengan ALERT_OTOMATIS=0, atau lewat pengaturan alert.evaluasi_otomatis.
    if os.environ.get("ALERT_OTOMATIS", "1") != "0":
        layanan_alert.mulai_evaluasi_otomatis()


@app.on_event("startup")
def _nyalakan_data_live():
    # Menyiapkan penyimpanan data live (live_stream.db), pembersih retensinya, dan impor otomatis data agent (bila LIVE_IMPOR_INTERVAL > 0).
    # Data sensor masuk dari gateway lewat POST /api/machines/{id}/live-signals.
    layanan_live.mulai_live()


@app.on_event("startup")
def _nyalakan_ringkasan_harian():
    # Pekerja di belakang layar: ringkasan harian, penghapusan data mentah lama, prediksi harian. Satu proses server saja. Dimatikan dengan RINGKASAN_OTOMATIS=0.
    if os.environ.get("RINGKASAN_OTOMATIS", "1") != "0":
        layanan_ringkasan.mulai_ringkasan()


pasang(app)  # dokumentasi /docs berbahasa Indonesia (harus di baris paling akhir, setelah semua endpoint terdaftar)