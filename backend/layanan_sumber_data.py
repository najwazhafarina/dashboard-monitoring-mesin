"""Pengelolaan sumber data (Spesifikasi 4.10 'Data source management'): daftar sumber, konfigurasi koneksi, pemetaan ke mesin, dan uji koneksi.
Ini CATATAN KONFIGURASI untuk administrator dan dashboard. Alamat di sini tidak otomatis dipakai oleh proses di luar backend (stream_client.py, sensor_simulator.py);
proses itu menerima alamatnya lewat argumen masing-masing. Melihat butuh admin.lihat, mengubah dan menguji butuh admin.kelola; semua perubahan masuk audit log."""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import layanan_pantau as pantau
from .audit import catat
from .db import get_db
from .security import butuh_izin

router = APIRouter()
JENIS = {"mtconnect_agent": "Agent MTConnect (HTTP)", "sensor_gateway": "Gateway sensor (mengirim ke /live-signals)", "xml_file": "Berkas XML dari mesin", "manual": "Input manual atau sumber lain"}


def now():
    return datetime.now(timezone.utc).isoformat()


def _cek_url(url, wajib):
    if not url:
        if wajib:
            raise HTTPException(422, "endpoint_url wajib diisi untuk jenis ini")
        return None
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise HTTPException(422, "endpoint_url harus berupa alamat http:// atau https://")
    return url.rstrip("/")


class SumberBaru(BaseModel):
    source_name: str = Field(min_length=2, max_length=80)
    source_type: str = Field(pattern="^(mtconnect_agent|sensor_gateway|xml_file|manual)$", description="mtconnect_agent, sensor_gateway, xml_file, atau manual")
    machine_id: Optional[int] = Field(None, description="Mesin yang dilayani sumber ini (pemetaan sumber ke mesin)")
    endpoint_url: Optional[str] = Field(None, max_length=300, description="Alamat agent (wajib untuk mtconnect_agent), mis. http://192.168.1.20:5000")
    is_enabled: bool = True
    notes: Optional[str] = Field(None, max_length=500)


class SumberUbah(BaseModel):
    source_name: Optional[str] = Field(None, min_length=2, max_length=80)
    machine_id: Optional[int] = None
    endpoint_url: Optional[str] = Field(None, max_length=300)
    is_enabled: Optional[bool] = None
    notes: Optional[str] = Field(None, max_length=500)


def _kesegaran(db, r):
    """Kesegaran data dari sumber ini, sebaik yang bisa diketahui: gateway sensor dari live_stream.db, selain itu dari sinyal tersimpan mesinnya."""
    if not r["machine_id"]:
        return {"status": "tidak_diketahui", "keterangan": "Sumber belum dipetakan ke mesin"}
    m = db.execute("SELECT * FROM machines WHERE machine_id=?", (r["machine_id"],)).fetchone()
    try:
        if r["source_type"] == "sensor_gateway":
            from . import layanan_live as L
            L.siapkan_tabel()
            con = L._buka()
            try:
                ms = con.execute("SELECT MAX(ts_ms) FROM live_sensor WHERE machine_code=?", (m["machine_code"],)).fetchone()[0]
            finally:
                con.close()
            if ms is None:
                return {"status": "tidak_tersedia", "waktu_data_terakhir": None}
            umur = max(0.0, time.time() - ms / 1000)
            return {"status": "terlambat" if umur > L._usang_detik() else "segar", "waktu_data_terakhir": L._iso(ms), "umur_detik": round(umur, 1)}
        k = pantau.kesegaran(db, m["machine_id"], pantau.konfigurasi_mesin(m))
        return {"status": k["status"], "waktu_data_terakhir": k["waktu_data_terakhir"], "umur_menit": k["umur_menit"]}
    except Exception as e:
        return {"status": "tidak_diketahui", "keterangan": f"Tidak bisa dihitung: {type(e).__name__}"}


def _tampil(db, r):
    m = db.execute("SELECT machine_code FROM machines WHERE machine_id=?", (r["machine_id"],)).fetchone() if r["machine_id"] else None
    return {"source_id": r["source_id"], "source_name": r["source_name"], "source_type": r["source_type"], "jenis": JENIS[r["source_type"]], "machine_id": r["machine_id"],
            "machine_code": m[0] if m else None, "endpoint_url": r["endpoint_url"], "is_enabled": bool(r["is_enabled"]), "notes": r["notes"],
            "created_at": r["created_at"], "updated_at": r["updated_at"], "kesegaran": _kesegaran(db, r)}


def _atau_404(db, sid):
    r = db.execute("SELECT * FROM data_sources WHERE source_id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "Sumber data tidak ditemukan")
    return r


def _mesin_ada(db, mid):
    if mid is not None and not db.execute("SELECT 1 FROM machines WHERE machine_id=?", (mid,)).fetchone():
        raise HTTPException(404, "Mesin tidak ditemukan")


@router.get("/api/data-sources", tags=["Administrasi"])
def daftar_sumber(db=Depends(get_db), u=Depends(butuh_izin("admin.lihat"))):
    """Semua sumber data beserta pemetaan mesin dan kesegaran datanya."""
    return {"jenis": JENIS, "items": [_tampil(db, r) for r in db.execute("SELECT * FROM data_sources ORDER BY source_name")]}


@router.post("/api/data-sources", status_code=201, tags=["Administrasi"])
def tambah_sumber(b: SumberBaru, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    _mesin_ada(db, b.machine_id)
    url = _cek_url(b.endpoint_url, wajib=b.source_type == "mtconnect_agent")
    if db.execute("SELECT 1 FROM data_sources WHERE lower(source_name)=lower(?)", (b.source_name,)).fetchone():
        raise HTTPException(409, "Nama sumber data sudah dipakai")
    t = now()
    cur = db.execute("INSERT INTO data_sources(source_name, source_type, machine_id, endpoint_url, is_enabled, notes, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (b.source_name.strip(), b.source_type, b.machine_id, url, int(b.is_enabled), b.notes, u["user_id"], t, t))
    db.commit()
    catat(db, u, "tambah_sumber_data", "admin", "data_source", cur.lastrowid, {"nama": b.source_name, "jenis": b.source_type, "machine_id": b.machine_id})
    return _tampil(db, _atau_404(db, cur.lastrowid))


@router.patch("/api/data-sources/{source_id}", tags=["Administrasi"])
def ubah_sumber(source_id: int, b: SumberUbah, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    r = _atau_404(db, source_id)
    data = b.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(422, "Tidak ada yang diubah")
    if "machine_id" in data:
        _mesin_ada(db, data["machine_id"])
    if "endpoint_url" in data:
        data["endpoint_url"] = _cek_url(data["endpoint_url"], wajib=r["source_type"] == "mtconnect_agent")
    if "source_name" in data and db.execute("SELECT 1 FROM data_sources WHERE lower(source_name)=lower(?) AND source_id<>?", (data["source_name"], source_id)).fetchone():
        raise HTTPException(409, "Nama sumber data sudah dipakai")
    if "is_enabled" in data:
        data["is_enabled"] = int(data["is_enabled"])
    db.execute("UPDATE data_sources SET " + ", ".join(f"{k}=?" for k in data) + ", updated_at=? WHERE source_id=?", (*data.values(), now(), source_id))
    db.commit()
    catat(db, u, "ubah_sumber_data", "admin", "data_source", source_id, {k: {"dari": r[k], "menjadi": v} for k, v in data.items()})
    return _tampil(db, _atau_404(db, source_id))


@router.delete("/api/data-sources/{source_id}", tags=["Administrasi"])
def hapus_sumber(source_id: int, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Menghapus catatan konfigurasi. Data yang sudah masuk tidak ikut terhapus."""
    r = _atau_404(db, source_id)
    db.execute("DELETE FROM data_sources WHERE source_id=?", (source_id,))
    db.commit()
    catat(db, u, "hapus_sumber_data", "admin", "data_source", source_id, {"nama": r["source_name"]})
    return {"ok": True}


class _TanpaRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _alamat_terlarang(host):
    """Menolak alamat IP khusus (link-local termasuk layanan metadata cloud 169.254.x.x, multicast, tak ditentukan). Alamat LAN biasa tetap boleh: agent mesin memang ada di jaringan internal."""
    try:
        ip = ip_address(host)
    except ValueError:
        return False                      # nama host: tidak diselesaikan di sini
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified


@router.post("/api/data-sources/{source_id}/test", tags=["Administrasi"])
def uji_sumber(source_id: int, db=Depends(get_db), u=Depends(butuh_izin("admin.kelola"))):
    """Menguji koneksi. Agent MTConnect: meminta /probe (batas 5 detik) dan menghitung data item. Jenis lain: melaporkan kesegaran data yang masuk."""
    r = _atau_404(db, source_id)
    hasil = {"source_id": source_id, "jenis": r["source_type"], "diuji_pada": now()}
    if r["source_type"] != "mtconnect_agent":
        hasil.update(ok=None, keterangan="Jenis ini tidak diuji lewat koneksi keluar; lihat kesegaran data di bawah.", kesegaran=_kesegaran(db, r))
    else:
        host = urlparse(r["endpoint_url"]).hostname
        if _alamat_terlarang(host):
            raise HTTPException(422, "Alamat ini tidak boleh diuji (link-local/multicast/tak ditentukan)")
        t0 = time.time()
        try:
            with urllib.request.build_opener(_TanpaRedirect).open(urllib.request.Request(r["endpoint_url"] + "/probe"), timeout=5) as resp:
                isi = resp.read(2_000_000).decode("utf-8", "replace")
                hasil.update(ok=resp.status == 200, status_http=resp.status, durasi_ms=round((time.time() - t0) * 1000), jumlah_data_item=len(re.findall(r"<DataItem\b", isi)),
                             bentuk_mtconnect="MTConnectDevices" in isi)
        except urllib.error.HTTPError as e:
            hasil.update(ok=False, status_http=e.code, keterangan=f"Agent menjawab HTTP {e.code}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            hasil.update(ok=False, keterangan=f"Tidak terhubung: {getattr(e, 'reason', e)}")
    catat(db, u, "uji_sumber_data", "admin", "data_source", source_id, {"ok": hasil.get("ok")})
    return hasil
