"""Informasi suhu dan kelembapan ruangan (kotak "Suhu ruangan" di Manajemen Mesin).

Sumber: sinyal room_temp_c dan room_humidity_pct pada machine_signals (sinyal yang sama dengan yang dibaca /monitoring), DITAMBAH titik live dari
live_stream.db (tabel live_sensor), karena gateway/simulator sensor mengirim suhu lewat /live-signals ke sana, bukan ke machine_signals.
Pita normal = rata-rata normal +/- 2 simpangan baku, diambil dari signal_catalog (dataset.db) bila terbaca, selain itu dari nilai bawaan
layanan_live (23 C +/- 0,4 dan 49 persen +/- 3). Jadi pita ini SAMA dengan dasar yang dipakai skor kesehatan live, bukan spesifikasi
ruangan resmi AHM. Status: normal bila dalam 2 sd, perhatian bila 2 sampai 3 sd, di_luar bila lebih dari 3 sd.
Deret dihitung mundur dari sinyal terbaru (bukan dari jam server) supaya data simulasi yang berhenti beberapa jam lalu tetap tampil utuh.
Nilai 0 dibuang (placeholder), sama dengan /monitoring.
Ruangan dikelompokkan menurut JENIS mesin (CMM satu ruangan, Contour satu ruangan): semua mesin sejenis menampilkan suhu yang sama.
Datanya diambil dari satu mesin acuan, yaitu mesin sejenis yang sinyal suhunya paling baru (seri: machine_id terkecil)."""
import os
import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from . import layanan_live
from .db import get_db
from .security import butuh_izin

router = APIRouter()

SINYAL = {"suhu": "room_temp_c", "kelembapan": "room_humidity_pct"}
MAKS_TITIK = 48


def _ms(iso):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def _status(z):
    a = abs(z)
    return "normal" if a <= 2 else "perhatian" if a <= 3 else "di_luar"


def _live_ada():
    return os.path.exists(layanan_live._path_db())


def _titik_live(kode, sinyal, mulai_ms=None):
    """Titik (ms, nilai) sinyal ini dari live_stream.db untuk mesin berkode `kode`. Kosong bila berkas atau tabelnya belum ada (tidak membuat berkas baru)."""
    if not _live_ada():
        return []
    try:
        con = layanan_live._buka()
        try:
            q = "SELECT ts_ms, json_extract(vals, ?) FROM live_sensor WHERE machine_code=? AND json_extract(vals, ?) IS NOT NULL"
            arg = [f"$.{sinyal}", kode, f"$.{sinyal}"]
            if mulai_ms is not None:
                q += " AND ts_ms >= ?"
                arg.append(int(mulai_ms))
            return [(int(t), float(v)) for t, v in con.execute(q + " ORDER BY ts_ms", arg) if v is not None and float(v) != 0]
        finally:
            con.close()
    except sqlite3.Error:
        return []


def _terbaru_ms(db, mesin):
    """Waktu (ms) sinyal suhu/kelembapan terbaru milik satu mesin, dari machine_signals maupun live_stream.db. None bila belum ada."""
    kandidat = []
    t = db.execute("SELECT MAX(recorded_at) FROM machine_signals WHERE machine_id=? AND signal_name IN (?, ?) AND value_num IS NOT NULL AND value_num != 0 "
                   "AND COALESCE(data_quality_status, '') != 'hilang'", (mesin["machine_id"], *SINYAL.values())).fetchone()[0]
    if t is not None and _ms(t) is not None:
        kandidat.append(_ms(t))
    if _live_ada():
        try:
            con = layanan_live._buka()
            try:
                for s in SINYAL.values():
                    r = con.execute("SELECT MAX(ts_ms) FROM live_sensor WHERE machine_code=? AND json_extract(vals, ?) IS NOT NULL", (mesin["machine_code"], f"$.{s}")).fetchone()[0]
                    if r is not None:
                        kandidat.append(int(r))
            finally:
                con.close()
        except sqlite3.Error:
            pass
    return max(kandidat) if kandidat else None


def _acuan(db, m):
    """Mesin acuan untuk ruangan jenis ini: mesin sejenis dengan sinyal suhu/kelembapan terbaru. Tanpa data sama sekali, mesin yang diminta sendiri."""
    terbaik, waktu = m, None
    for r in db.execute("SELECT machine_id, machine_code, machine_type FROM machines WHERE machine_type=? ORDER BY machine_id", (m["machine_type"],)).fetchall():
        t = _terbaru_ms(db, r)
        if t is not None and (waktu is None or t > waktu):
            terbaik, waktu = r, t
    return terbaik


def _satu(db, mesin, sinyal, dasar, jam):
    baris = db.execute("SELECT recorded_at, value_num, unit FROM machine_signals WHERE machine_id=? AND signal_name=? AND value_num IS NOT NULL AND value_num != 0 "
                       "AND COALESCE(data_quality_status, '') != 'hilang' ORDER BY recorded_at DESC LIMIT 20000", (mesin["machine_id"], sinyal)).fetchall()
    titik = [(ms, float(r["value_num"])) for r in baris if (ms := _ms(r["recorded_at"])) is not None]
    titik += _titik_live(mesin["machine_code"], sinyal)
    titik.sort()
    if not titik:
        return {"tersedia": False}
    terbaru_ms, nilai = titik[-1]
    awal = terbaru_ms - jam * 3600 * 1000
    titik = [(ms, v) for ms, v in titik if ms >= awal]
    # lebar keranjang mengikuti rentang data yang ada: data live yang baru jalan beberapa menit tetap membentuk garis, data historis tetap 30 menit
    rentang = min(jam * 3600 * 1000, max(terbaru_ms - titik[0][0], 1))
    langkah = max(1000, rentang // MAKS_TITIK)
    per = {}
    for ms, v in titik:
        per.setdefault(ms // langkah, []).append(v)
    deret = [[k * langkah, round(sum(v) / len(v), 2)] for k, v in sorted(per.items())]
    nilai_d = [v for _, v in deret]
    unit = baris[0]["unit"] if baris else None
    out = {"tersedia": True, "nilai": round(nilai, 2), "unit": unit, "waktu_ms": terbaru_ms, "deret": deret,
           "min": min(nilai_d), "maks": max(nilai_d), "rata_rata": round(sum(nilai_d) / len(nilai_d), 2)}
    if dasar:
        mu, sd, satuan = dasar
        out.update(normal=[round(mu - 2 * sd, 2), round(mu + 2 * sd, 2)], rata_normal=mu, status=_status((nilai - mu) / sd), z=round((nilai - mu) / sd, 1), unit=out["unit"] or satuan)
    return out


@router.get("/api/machines/{machine_id}/room-climate", tags=["Pemantauan"])
def iklim_ruangan(machine_id: int, jam: int = Query(24, ge=1, le=168, description="Panjang deret dalam jam, dihitung mundur dari sinyal terbaru"),
                  db=Depends(get_db), u=Depends(butuh_izin("machine.lihat"))):
    """Suhu dan kelembapan ruangan untuk jenis mesin ini (semua mesin sejenis satu ruangan): nilai terbaru, deret `jam` terakhir, pita normal, dan statusnya.
    `acuan` = kode mesin yang datanya dipakai. tersedia=false bila belum ada sinyal itu untuk jenis mesin ini."""
    m = db.execute("SELECT machine_id, machine_code, machine_type FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
    if not m:
        raise HTTPException(404, "Mesin tidak ditemukan")
    semua = layanan_live.dasar(m["machine_type"])[1]
    a = _acuan(db, m)
    hasil = {k: _satu(db, a, s, semua.get(s), jam) for k, s in SINYAL.items()}
    return {"machine_code": m["machine_code"], "tipe": m["machine_type"], "acuan": a["machine_code"], "jam": jam, **hasil, "tersedia": any(h["tersedia"] for h in hasil.values()),
            "catatan": "Pita normal diambil dari pola normal data latih (rata-rata +/- 2 simpangan baku), bukan spesifikasi ruangan resmi."}