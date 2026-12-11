"""Lampiran (foto, PDF, berkas teks) pada permintaan pemeliharaan, work order, dan hasil inspeksi (Spesifikasi 4.7: 'lampiran', 'foto atau lampiran').
Berkas disimpan di disk (folder UPLOAD_DIR, bawaan: uploads di folder proyek) dengan nama acak; nama asli hanya disimpan sebagai label. Yang diperiksa:
  - jenis diizinkan menurut ekstensi DAN isi berkas (tanda awal berkas), bukan menurut Content-Type kiriman klien
  - ukuran paling besar UPLOAD_MAKS_MB (bawaan 10 MB), paling banyak 20 lampiran per pekerjaan
  - SVG dan HTML sengaja tidak diizinkan (bisa memuat skrip)
Unduhan butuh token, jadi di frontend tampilkan gambar dengan fetch (blob) lalu URL.createObjectURL, bukan <img src> langsung."""
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .audit import catat
from .db import ROOT, get_db
from .layanan_pemeliharaan import _pm, peristiwa
from .security import butuh_izin, user_saat_ini

router = APIRouter()
MAKS_PER_PEKERJAAN = 20


def _folder():
    d = os.environ.get("UPLOAD_DIR", os.path.join(ROOT, "uploads"))
    os.makedirs(d, exist_ok=True)
    return d


def _maks_byte():
    return int(float(os.environ.get("UPLOAD_MAKS_MB", "10")) * 1024 * 1024)


# ekstensi -> (Content-Type, fungsi pemeriksa isi, tampil di browser?)
def _teks(b):
    try:
        t = b.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return "\x00" not in t


JENIS = {
    ".jpg": ("image/jpeg", lambda b: b[:3] == b"\xff\xd8\xff", True), ".jpeg": ("image/jpeg", lambda b: b[:3] == b"\xff\xd8\xff", True),
    ".png": ("image/png", lambda b: b[:8] == b"\x89PNG\r\n\x1a\n", True),
    ".webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP", True),
    ".pdf": ("application/pdf", lambda b: b[:5] == b"%PDF-", False),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda b: b[:4] == b"PK\x03\x04", False),
    ".txt": ("text/plain", _teks, False), ".csv": ("text/csv", _teks, False), ".log": ("text/plain", _teks, False),
}


def _nama_aman(nama):
    nama = os.path.basename((nama or "berkas").replace("\\", "/"))
    nama = re.sub(r"[\x00-\x1f\x7f]", "", nama).strip() or "berkas"
    return nama[:150]


def _boleh_lampir(p, u):
    izin = u["izin"]
    if "maintenance.tugaskan" in izin:
        return
    if "maintenance.kerjakan" in izin and p["assigned_to"] == u["user_id"]:
        return
    if "maintenance.tambah" in izin and p["requested_by"] == u["user_id"]:
        return
    raise HTTPException(403, "Hanya pengaju, teknisi yang ditugaskan, atau perencana/supervisor/admin yang boleh menambah lampiran pada pekerjaan ini")


def _baris(r):
    return {"attachment_id": r["attachment_id"], "maintenance_id": r["maintenance_id"], "inspection_id": r["inspection_id"], "file_name": r["file_name"],
            "content_type": r["content_type"], "size_bytes": r["size_bytes"], "uploaded_by": r["uploaded_by"], "uploaded_at": r["uploaded_at"]}


def daftar_lampiran(db, maintenance_id):
    return [_baris(r) for r in db.execute("SELECT * FROM attachments WHERE maintenance_id=? ORDER BY attachment_id", (maintenance_id,))]


@router.post("/api/maintenance/{maintenance_id}/attachments", status_code=201, tags=["Pemeliharaan"])
def tambah_lampiran(maintenance_id: int, file: UploadFile = File(...), inspection_id: int = Form(None), db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Mengunggah satu lampiran (multipart/form-data, kolom `file`). `inspection_id` (opsional) mengaitkannya dengan hasil inspeksi pada pekerjaan yang sama."""
    p = _pm(db, maintenance_id); _boleh_lampir(p, u)
    if inspection_id is not None and not db.execute("SELECT 1 FROM inspection_records WHERE inspection_id=? AND maintenance_id=?", (inspection_id, maintenance_id)).fetchone():
        raise HTTPException(422, "inspection_id tidak ditemukan pada pekerjaan ini")
    if db.execute("SELECT COUNT(*) FROM attachments WHERE maintenance_id=?", (maintenance_id,)).fetchone()[0] >= MAKS_PER_PEKERJAAN:
        raise HTTPException(409, f"Satu pekerjaan paling banyak {MAKS_PER_PEKERJAAN} lampiran")
    nama = _nama_aman(file.filename)
    ext = os.path.splitext(nama)[1].lower()
    if ext not in JENIS:
        raise HTTPException(415, "Jenis berkas tidak diizinkan. Boleh: " + ", ".join(sorted(JENIS)))
    isi = file.file.read(_maks_byte() + 1)
    if len(isi) > _maks_byte():
        raise HTTPException(413, f"Berkas terlalu besar (maksimal {_maks_byte() // (1024 * 1024)} MB)")
    if not isi:
        raise HTTPException(422, "Berkas kosong")
    tipe, valid, _tampil = JENIS[ext]
    if not valid(isi):
        raise HTTPException(415, f"Isi berkas tidak sesuai dengan ekstensi {ext}")
    tersimpan = uuid.uuid4().hex + ext
    with open(os.path.join(_folder(), tersimpan), "wb") as f:
        f.write(isi)
    cur = db.execute("INSERT INTO attachments(maintenance_id, inspection_id, file_name, stored_name, content_type, size_bytes, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?,?,?)",
                     (maintenance_id, inspection_id, nama, tersimpan, tipe, len(isi), u["user_id"], datetime.now(timezone.utc).isoformat()))
    peristiwa(db, maintenance_id, u, "lampiran_ditambah", {"file": nama, "ukuran": len(isi), "inspection_id": inspection_id})
    db.commit()
    catat(db, u, "tambah_lampiran", "maintenance", "attachment", cur.lastrowid, {"maintenance_id": maintenance_id, "file": nama})
    return {"attachment_id": cur.lastrowid, "file_name": nama, "content_type": tipe, "size_bytes": len(isi)}


@router.get("/api/maintenance/{maintenance_id}/attachments", tags=["Pemeliharaan"])
def lihat_lampiran(maintenance_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    _pm(db, maintenance_id)
    return daftar_lampiran(db, maintenance_id)


def _lampiran_atau_404(db, aid):
    r = db.execute("SELECT * FROM attachments WHERE attachment_id=?", (aid,)).fetchone()
    if not r:
        raise HTTPException(404, "Lampiran tidak ditemukan")
    return r


@router.get("/api/attachments/{attachment_id}", tags=["Pemeliharaan"])
def unduh_lampiran(attachment_id: int, db=Depends(get_db), u=Depends(butuh_izin("maintenance.lihat"))):
    """Mengunduh isi lampiran. Gambar ditampilkan langsung (inline), jenis lain diunduh."""
    r = _lampiran_atau_404(db, attachment_id)
    path = os.path.join(_folder(), r["stored_name"])
    if not os.path.isfile(path):
        raise HTTPException(410, "Berkas lampiran sudah tidak ada di penyimpanan")
    tampil = JENIS.get(os.path.splitext(r["stored_name"])[1].lower(), (None, None, False))[2]
    return FileResponse(path, media_type=r["content_type"], filename=r["file_name"], content_disposition_type="inline" if tampil else "attachment",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/api/attachments/{attachment_id}", tags=["Pemeliharaan"])
def hapus_lampiran(attachment_id: int, db=Depends(get_db), u=Depends(user_saat_ini)):
    """Menghapus lampiran. Boleh oleh pengunggahnya atau pemegang izin maintenance.setujui (supervisor/admin)."""
    r = _lampiran_atau_404(db, attachment_id)
    if r["uploaded_by"] != u["user_id"] and "maintenance.setujui" not in u["izin"]:
        raise HTTPException(403, "Hanya pengunggah atau supervisor/admin yang boleh menghapus lampiran ini")
    db.execute("DELETE FROM attachments WHERE attachment_id=?", (attachment_id,))
    peristiwa(db, r["maintenance_id"], u, "lampiran_dihapus", {"file": r["file_name"]})
    db.commit()
    try:
        os.remove(os.path.join(_folder(), r["stored_name"]))
    except FileNotFoundError:
        pass
    catat(db, u, "hapus_lampiran", "maintenance", "attachment", attachment_id, {"file": r["file_name"]})
    return {"ok": True}
