import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { ArrowLeft, ChevronDown, Plus, RefreshCw, Trash2, X } from "lucide-react"

import { INK, LIME, Tile, useMounted, useReducedMotion, type Kondisi } from "@/components/ui/bento"
import { HealthForecast } from "@/components/ui/health-forecast"
import { RuangKpi } from "@/components/ui/kpi-kreator"
import { PageHeader } from "@/components/ui/page-header"
import { StabilitasModel } from "@/components/ui/stabilitas-model"
import { SuhuRuangan } from "@/components/ui/suhu-ruangan"
import { Skeleton } from "@/components/ui/skeleton"
import {
  GalatApi,
  ambilDetailMesin,
  ambilRiwayatMesin,
  ambilSumberDataMesin,
  daftarMesinLengkap,
  tambahMesin,
  ubahMesin,
  type DetailMesin,
  type KesegaranData,
  type MesinBaruData,
  type MesinLengkap,
  type RiwayatMesin,
} from "@/lib/api"
import { useBahasa, type Terjemah } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

type Props = { token: string; onSesiBerakhir: () => void; izin?: string[] }

const STATUS_SIKLUS = ["commissioning", "aktif", "perawatan", "nonaktif", "decommissioned"]
type Aktivitas = { id: string; kode: string; field: string; lama: string | null; baru: string | null; oleh: string | null; waktu: string }
/** Batas pita Kesegaran data bila konfigurasi mesin tidak mengirim ambang (sama dengan bawaan backend). */
const AMBANG_BAWAAN = { telat: 30, hilang: 1440 }

function waktuMs(iso: string): number {
  return Date.parse(/(z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : `${iso}Z`)
}

function lalu(iso: string | null | undefined, locale: string): string {
  if (!iso) return "-"
  const ms = waktuMs(iso)
  if (Number.isNaN(ms)) return iso
  const detik = Math.round((ms - Date.now()) / 1000)
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" })
  const a = Math.abs(detik)
  if (a < 60) return rtf.format(Math.trunc(detik / 1), "second")
  if (a < 3600) return rtf.format(Math.round(detik / 60), "minute")
  if (a < 86400) return rtf.format(Math.round(detik / 3600), "hour")
  return rtf.format(Math.round(detik / 86400), "day")
}

function kondisiDari(m: MesinLengkap): Kondisi {
  const r = m.kondisi?.risk_level
  return r === "RENDAH" ? "normal" : r === "SEDANG" ? "perhatian" : r === "TINGGI" ? "kritis" : "tidak_tersedia"
}

function tanggal(iso: string | null | undefined, locale: string, denganJam = false): string {
  if (!iso) return "-"
  const sendiri = iso.length === 10
  const ms = sendiri ? Date.parse(`${iso}T00:00:00`) : Date.parse(/(z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : `${iso}Z`)
  if (Number.isNaN(ms)) return iso
  return new Intl.DateTimeFormat(locale, denganJam && !sendiri ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", year: "numeric" }).format(ms)
}

function tampil(v: unknown): string {
  if (v === null || v === undefined || v === "") return "-"
  return typeof v === "object" ? JSON.stringify(v) : String(v)
}

/** Nama kolom mentah (terlambat_menit) jadi teks biasa bila belum ada terjemahan. */
const humanisasi = (k: string) => k.replace(/_/g, " ").trim()

/** Menit jadi satuan yang enak dibaca: 45 menit, 20 jam, 3 hari. Angka mengikuti bahasa (koma desimal di Indonesia). */
function durasi(menit: number, locale: string, t: Terjemah): string {
  const nf = (n: number) => n.toLocaleString(locale, { maximumFractionDigits: 0 })
  if (menit < 60) return `${nf(Math.round(menit))} ${t("mm.menit")}`
  if (menit < 1440) return `${nf(Math.round(menit / 60))} ${t("mm.jam")}`
  return `${nf(Math.round(menit / 1440))} ${t("mm.hari")}`
}

/** Versi rinci: 1 hari 2 jam, 5 jam 10 menit, 45 menit. Dipakai untuk angka utama agar tidak dibulatkan kasar. */
function durasiRinci(menit: number, locale: string, t: Terjemah): string {
  const nf = (n: number) => n.toLocaleString(locale, { maximumFractionDigits: 0 })
  const total = Math.round(menit)
  const hari = Math.floor(total / 1440)
  const jam = Math.floor((total % 1440) / 60)
  const mnt = total % 60
  if (hari > 0) return jam > 0 ? `${nf(hari)} ${t("mm.hari")} ${nf(jam)} ${t("mm.jam")}` : `${nf(hari)} ${t("mm.hari")}`
  if (jam > 0) return mnt > 0 ? `${nf(jam)} ${t("mm.jam")} ${nf(mnt)} ${t("mm.menit")}` : `${nf(jam)} ${t("mm.jam")}`
  return `${nf(mnt)} ${t("mm.menit")}`
}

const Kosong = ({ teks }: { teks: string }) => (
  <p className="my-auto text-center text-[13px]" style={{ color: "var(--tx3)" }}>
    {teks}
  </p>
)

function Baris({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1.5 text-[13px]">
      <dt className="shrink-0 opacity-65 first-letter:uppercase">{label}</dt>
      <dd className="min-w-0 truncate text-right font-medium">{children}</dd>
    </div>
  )
}

/* ---------- palet dan kotak halaman utama (mengikuti wireframe Manajemen Mesin v2) ---------- */

const C = {
  kartu: "#0f1524",
  dalam: "#18213a",
  alur: "#222d4a",
  batang: "#2b3757",
  chip: "#243050",
  garis: "rgba(255,255,255,.07)",
  teks: "#e7ecf5",
  teks2: "rgba(231,236,245,.66)",
  teks3: "rgba(231,236,245,.44)",
  teks4: "rgba(231,236,245,.82)",
  lime: LIME,
  ink: INK,
  amber: "#f59e0b",
  merah: "#ef4444",
  ungu: "#a78bfa",
  abu: "#64748b",
}
const WARNA_AVATAR = [C.lime, C.teks2, C.ungu, C.amber]

function warnaPengguna(nama: string | null): string {
  if (!nama) return C.abu
  let h = 0
  for (const ch of nama) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return WARNA_AVATAR[h % WARNA_AVATAR.length]
}

/** Batang isi yang tumbuh halus dari kosong saat muncul (dan saat nilainya berubah). */
function BatangIsi({ persen, warna, tinggi = 7, lacak = C.alur }: { persen: number; warna: string; tinggi?: number; lacak?: string }) {
  const mounted = useMounted()
  const reduced = useReducedMotion()
  return (
    <span className="block w-full overflow-hidden rounded-full" style={{ height: tinggi, background: lacak }} aria-hidden>
      <span className="block h-full rounded-full" style={{ width: mounted ? `${Math.max(0, Math.min(100, persen))}%` : "0%", background: warna, transition: reduced ? "none" : "width 900ms cubic-bezier(0.22,1,0.36,1)" }} />
    </span>
  )
}

/** Gauge setengah lingkaran untuk Kesegaran data, bentuknya sama dengan Sisa umur di Overview: jalur redup, busur terisi sampai umur data mesin, dan jarum.
 *  Busurnya bergradasi tiga warna dari segar (lime), terlambat (amber), sampai hilang (merah). */
const PANJANG_GAUGE = Math.PI * 62
function GaugeKesegaran({ posisi }: { posisi: number | null }) {
  const mounted = useMounted()
  const reduced = useReducedMotion()
  const f = posisi === null ? 0 : Math.max(0, Math.min(1, posisi / 100))
  const lintasan = "M 13 78 A 62 62 0 0 1 137 78"
  const ease = "cubic-bezier(0.22,1,0.36,1)"
  return (
    <svg viewBox="0 0 150 86" className="w-full max-w-[210px]" aria-hidden="true">
      <defs>
        <linearGradient id="grad-kesegaran" gradientUnits="userSpaceOnUse" x1="13" y1="0" x2="137" y2="0">
          <stop offset="0.15" stopColor={C.lime} />
          <stop offset="0.5" stopColor={C.amber} />
          <stop offset="0.85" stopColor={C.merah} />
        </linearGradient>
      </defs>
      <path d={lintasan} fill="none" strokeWidth="10" strokeLinecap="round" stroke="rgba(255,255,255,.05)" />
      {posisi !== null && <path d={lintasan} fill="none" strokeWidth="10" strokeLinecap="round" stroke="url(#grad-kesegaran)" strokeDasharray={PANJANG_GAUGE} style={{ strokeDashoffset: PANJANG_GAUGE * (1 - (mounted ? f : 0)), transition: reduced ? "none" : `stroke-dashoffset 900ms ${ease}` }} />}
      {posisi !== null && (
        <g style={{ transform: `rotate(${mounted ? -90 + f * 180 : -90}deg)`, transformOrigin: "75px 78px", transition: reduced ? "none" : `transform 900ms ${ease}` }}>
          <line x1="75" y1="78" x2="75" y2="30" stroke={C.teks} strokeWidth="2.5" strokeLinecap="round" />
        </g>
      )}
      <circle cx="75" cy="78" r="5" fill={C.teks} />
    </svg>
  )
}

/** Kotak bento: sudut 22px, judul 15px, keterangan 12px. solid = satu-satunya kotak lime (titik fokus). */
function Kotak({ judul, sub, aksi, solid, className, children }: { judul: string; sub?: string; aksi?: ReactNode; solid?: boolean; className?: string; children: ReactNode }) {
  return (
    <section className={cn("flex min-h-[176px] min-w-0 flex-col overflow-hidden rounded-[22px] px-5 py-[18px] lg:min-h-0", className)} style={{ background: solid ? C.lime : C.kartu, color: solid ? C.ink : C.teks, border: solid ? "1px solid transparent" : `1px solid ${C.garis}` }}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="m-0 truncate text-[15px] font-semibold">{judul}</h3>
          {sub && (
            <p className="mt-[3px] line-clamp-2 text-[12px] leading-[1.35]" style={{ color: solid ? C.ink : C.teks2, fontWeight: solid ? 500 : 400 }}>
              {sub}
            </p>
          )}
        </div>
        {aksi}
      </div>
      {children}
    </section>
  )
}

const Sepi = ({ teks }: { teks: string }) => (
  <p className="m-auto text-center text-[13px]" style={{ color: C.teks3 }}>
    {teks}
  </p>
)

/** Tombol saring berbentuk pil (Plant, Tipe, Status). */
function FilterPil({ judul, nilai, pilihan, onUbah }: { judul: string; nilai: string; pilihan: { value: string; label: string }[]; onUbah: (v: string) => void }) {
  const [buka, setBuka] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!buka) return
    const tutup = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setBuka(false)
    }
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setBuka(false)
    }
    document.addEventListener("mousedown", tutup)
    document.addEventListener("keydown", esc)
    return () => {
      document.removeEventListener("mousedown", tutup)
      document.removeEventListener("keydown", esc)
    }
  }, [buka])
  const terpilihLabel = pilihan.find((p) => p.value === nilai)?.label ?? judul
  const disaring = nilai !== "semua"
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={buka}
        onClick={() => setBuka((b) => !b)}
        className="flex items-center gap-1.5 whitespace-nowrap rounded-full px-4 py-[9px] text-[12px] outline-none transition-colors hover:brightness-125 focus-visible:ring-2"
        style={{ background: C.kartu, color: disaring ? C.lime : C.teks4 }}
      >
        {disaring ? terpilihLabel : judul}
        <ChevronDown className="h-3 w-3" aria-hidden />
      </button>
      {buka && (
        <ul role="listbox" aria-label={judul} className="absolute right-0 top-[calc(100%+6px)] z-40 max-h-64 min-w-[150px] overflow-y-auto rounded-2xl p-1.5" style={{ background: C.kartu, boxShadow: `0 14px 32px -10px rgba(0,0,0,.7), 0 0 0 1px ${C.alur}` }}>
          {pilihan.map((p) => (
            <li key={p.value}>
              <button
                type="button"
                role="option"
                aria-selected={p.value === nilai}
                onClick={() => {
                  onUbah(p.value)
                  setBuka(false)
                }}
                className="w-full rounded-xl px-3 py-1.5 text-left text-[12px] outline-none hover:bg-[#18213a] focus-visible:ring-2"
                style={{ color: p.value === nilai ? C.lime : C.teks4 }}
              >
                {p.label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function ManajemenMesin({ token, onSesiBerakhir, izin = [] }: Props) {
  const { t, locale } = useBahasa()
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir
  const bisaTambah = izin.includes("machine.tambah")
  const bisaUbah = izin.includes("machine.ubah")

  const [mesin, setMesin] = useState<MesinLengkap[]>([])
  const [memuat, setMemuat] = useState(true)
  const [gagal, setGagal] = useState(false)
  const [pilihId, setPilihId] = useState<number | null>(null)
  const [cari, setCari] = useState("")
  const [fPlant, setFPlant] = useState("semua")
  const [fTipe, setFTipe] = useState("semua")
  const [fStatus, setFStatus] = useState("semua")
  const [bukaDetail, setBukaDetail] = useState(false)
  const [form, setForm] = useState<null | "tambah" | "ubah">(null)
  const [diperbarui, setDiperbarui] = useState<Date | null>(null)

  const [detail, setDetail] = useState<DetailMesin | null>(null)
  const [riwayat, setRiwayat] = useState<RiwayatMesin | null>(null)
  /** Jumlah sinyal per asal (Agent MTConnect, sensor tambahan, ...), dijumlahkan dari semua mesin. */
  const [asalSinyal, setAsalSinyal] = useState<[string, number][]>([])
  const [memuatDetail, setMemuatDetail] = useState(false)
  const [versi, setVersi] = useState(0)
  /** Detail semua mesin (untuk umur data pada pita Kesegaran, spesifikasi pada matriks kelengkapan). */
  const [semuaDetail, setSemuaDetail] = useState<Record<number, DetailMesin>>({})
  const [aktivitas, setAktivitas] = useState<Aktivitas[]>([])

  const tangani = useCallback((e: unknown) => {
    if (e instanceof GalatApi && e.status === 401) berakhir.current()
  }, [])

  const muat = useCallback(async () => {
    setMemuat(true)
    try {
      const d = await daftarMesinLengkap(token)
      setMesin(d)
      setGagal(false)
      setDiperbarui(new Date())
      setPilihId((id) => (id !== null && d.some((m) => m.machine_id === id) ? id : (d[0]?.machine_id ?? null)))
    } catch (e) {
      tangani(e)
      setGagal(true)
    } finally {
      setMemuat(false)
    }
  }, [token, tangani])

  useEffect(() => {
    muat()
  }, [muat])

  useEffect(() => {
    if (pilihId === null) return
    let batal = false
    setMemuatDetail(true)
    Promise.all([ambilDetailMesin(token, pilihId).catch((e) => (tangani(e), null)), ambilRiwayatMesin(token, pilihId, 50).catch(() => null)]).then(([d, r]) => {
      if (batal) return
      setDetail(d)
      setRiwayat(r)
      setMemuatDetail(false)
    })
    return () => {
      batal = true
    }
  }, [token, pilihId, versi, tangani])

  // detail semua mesin: umur data terakhir dan spesifikasi
  useEffect(() => {
    if (!mesin.length) return
    let batal = false
    Promise.allSettled(mesin.slice(0, 24).map((m) => ambilDetailMesin(token, m.machine_id))).then((hasil) => {
      if (batal) return
      const h: Record<number, DetailMesin> = {}
      for (const r of hasil) if (r.status === "fulfilled") h[r.value.machine_id] = r.value
      setSemuaDetail(h)
    })
    return () => {
      batal = true
    }
  }, [token, mesin, versi])

  // perubahan terbaru dari seluruh mesin
  useEffect(() => {
    if (!mesin.length) {
      setAktivitas([])
      return
    }
    let batal = false
    Promise.allSettled(mesin.slice(0, 24).map((m) => ambilRiwayatMesin(token, m.machine_id, 3))).then((hasil) => {
      if (batal) return
      const semua: Aktivitas[] = []
      hasil.forEach((r, i) => {
        if (r.status !== "fulfilled") return
        for (const h of r.value.items) semua.push({ id: `${mesin[i].machine_id}-${h.history_id}`, kode: mesin[i].machine_code, field: h.field, lama: h.old_value, baru: h.new_value, oleh: h.username, waktu: h.changed_at })
      })
      semua.sort((a, b) => waktuMs(b.waktu) - waktuMs(a.waktu))
      setAktivitas(semua.slice(0, 3))
    })
    return () => {
      batal = true
    }
  }, [token, mesin, versi])

  // jumlah sinyal per asal dari semua mesin
  useEffect(() => {
    if (!mesin.length) {
      setAsalSinyal([])
      return
    }
    let batal = false
    Promise.allSettled(mesin.slice(0, 24).map((m) => ambilSumberDataMesin(token, m.machine_id))).then((hasil) => {
      if (batal) return
      const jumlah = new Map<string, number>()
      for (const r of hasil) if (r.status === "fulfilled") for (const [asal, d] of Object.entries(r.value.per_asal ?? {})) jumlah.set(asal, (jumlah.get(asal) ?? 0) + d.jumlah_sinyal)
      setAsalSinyal([...jumlah.entries()].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]))
    })
    return () => {
      batal = true
    }
  }, [token, mesin, versi])

  const terpilih = mesin.find((m) => m.machine_id === pilihId) ?? null
  const detailIni = (detail && detail.machine_id === pilihId ? detail : pilihId !== null ? semuaDetail[pilihId] : undefined) ?? null
  const riwayatIni = riwayat && terpilih ? riwayat : null

  const unik = (f: (m: MesinLengkap) => string | null | undefined) => [...new Set(mesin.map(f).filter((x): x is string => !!x))].sort()
  const plants = useMemo(() => unik((m) => m.plant), [mesin]) // eslint-disable-line react-hooks/exhaustive-deps
  const tipes = useMemo(() => unik((m) => m.machine_type), [mesin]) // eslint-disable-line react-hooks/exhaustive-deps
  const statuses = useMemo(() => unik((m) => m.machine_status), [mesin]) // eslint-disable-line react-hooks/exhaustive-deps

  const tersaring = useMemo(() => {
    const q = cari.trim().toLowerCase()
    return mesin.filter((m) => {
      if (fPlant !== "semua" && m.plant !== fPlant) return false
      if (fTipe !== "semua" && m.machine_type !== fTipe) return false
      if (fStatus !== "semua" && m.machine_status !== fStatus) return false
      return !q || m.machine_code.toLowerCase().includes(q) || m.machine_name.toLowerCase().includes(q)
    })
  }, [mesin, cari, fPlant, fTipe, fStatus])

  const segar = useMemo(() => {
    const h: Record<KesegaranData, number> = { segar: 0, terlambat: 0, tidak_tersedia: 0 }
    for (const m of mesin) h[m.kesegaran_data] = (h[m.kesegaran_data] ?? 0) + 1
    return h
  }, [mesin])

  const reduced = useReducedMotion()
  /* Armada diurutkan dari RUL terpendek (paling mendesak). Mesin tanpa angka RUL di belakang, diurutkan dari skor kesehatan terendah. */
  const urutRul = useMemo(() => {
    const rul = (m: MesinLengkap) => (m.kondisi?.rul?.status === "ok" && m.kondisi.rul.hari != null ? m.kondisi.rul.hari : Infinity)
    return [...mesin].sort((a, b) => {
      const ra = rul(a)
      const rb = rul(b)
      if (ra !== rb) return ra - rb
      return (a.kondisi?.health_index ?? 101) - (b.kondisi?.health_index ?? 101)
    })
  }, [mesin])
  const munculArmada = useMounted()
  /* posisi tiap mesin pada pita Kesegaran: tiga zona (segar, terlambat, hilang), diisi sesuai umur data terakhir */
  const posisiBand = (m: MesinLengkap): number => {
    const d = semuaDetail[m.machine_id]
    if (!d) return m.kesegaran_data === "segar" ? 17 : m.kesegaran_data === "terlambat" ? 52 : 92
    const umur = d.kesegaran_data.umur_menit
    if (umur === null || umur === undefined) return 97
    const telat = Number(d.konfigurasi_berlaku.terlambat_menit) || AMBANG_BAWAAN.telat
    const hilang = Number(d.konfigurasi_berlaku.hilang_menit) || AMBANG_BAWAAN.hilang
    const p = umur <= telat ? (umur / telat) * 34 : umur <= hilang ? 34 + ((umur - telat) / (hilang - telat)) * 36 : 70 + Math.min(1, (umur - hilang) / hilang) * 30
    return Math.max(2, Math.min(98, p))
  }
  const umurTerpilih = detailIni?.kesegaran_data.umur_menit ?? null
  const batasTelat = Number(detailIni?.konfigurasi_berlaku.terlambat_menit) || AMBANG_BAWAAN.telat
  const batasHilang = Number(detailIni?.konfigurasi_berlaku.hilang_menit) || AMBANG_BAWAAN.hilang
  const statusSegar: KesegaranData = detailIni?.kesegaran_data.status ?? terpilih?.kesegaran_data ?? "tidak_tersedia"
  const labelField = (f: string) => {
    const v = t(`mm.fld.${f}`)
    return v === `mm.fld.${f}` ? humanisasi(f) : v
  }
  const labelKonfig = (k: string) => {
    const v = t(`mm.cfg.${k}`)
    return v === `mm.cfg.${k}` ? humanisasi(k) : v
  }
  const labelSpek = (k: string) => {
    const v = t(`mm.spek.${k}`)
    return v === `mm.spek.${k}` ? humanisasi(k) : v
  }
  /** Nilai konfigurasi dengan satuannya: *_menit jadi menit/jam/hari, *_jam jadi jam. */
  const nilaiKonfig = (k: string, v: unknown) => {
    const n = Number(v)
    if (typeof v === "boolean") return v ? t("mm.ya") : t("mm.tidak")
    if (v === null || v === undefined || v === "" || !Number.isFinite(n)) return tampil(v)
    if (k.endsWith("_menit")) return durasi(n, locale, t)
    if (k.endsWith("_jam")) return `${n.toLocaleString(locale)} ${t("mm.jam")}`
    return n.toLocaleString(locale)
  }
  const nilaiSpek = (v: unknown) => (typeof v === "boolean" ? (v ? t("mm.ya") : t("mm.tidak")) : typeof v === "number" ? v.toLocaleString(locale) : tampil(v))
  const nilaiRiwayat = (f: string, v: string | null) => (v === null || v === "" ? t("mm.kosongNilai") : f === "machine_status" ? t(`mm.st.${v}`) : v)
  const pilihMesin = (id: number) => setPilihId(id)

  const pilihan = (judul: string, nilai: string[], label: (v: string) => string = (v) => v) => [{ value: "semua", label: judul }, ...nilai.map((v) => ({ value: v, label: label(v) }))]
  const labelKondisi = (k: Kondisi) => (k === "tidak_tersedia" ? t("mm.belumPrediksi") : t(`mm.${k}`))

  const simpan = async (data: MesinBaruData, spesifikasi: Record<string, unknown>) => {
    if (form === "tambah") {
      const r = await tambahMesin(token, data)
      await muat()
      setPilihId(r.machine_id)
    } else if (terpilih) {
      const { machine_code: _k, machine_type: _t, installation_date: _i, ...ubah } = data
      await ubahMesin(token, terpilih.machine_id, { ...ubah, ...(Object.keys(spesifikasi).length ? { specification: spesifikasi } : {}) })
      await muat()
      setVersi((v) => v + 1)
    }
    setForm(null)
  }

  const modal = form && (
    <FormMesin t={t} mode={form} mesin={form === "ubah" ? terpilih : null} detail={form === "ubah" ? detailIni : null} tipeSaran={tipes} onTutup={() => setForm(null)} onSimpan={simpan} />
  )

  /* ---------- halaman detail satu mesin ---------- */
  if (bukaDetail && terpilih) {
    const p = detailIni?.prediksi_terakhir
    return (
      <div className="px-6 pb-6 pt-2">
        <PageHeader halaman={t("menu.machine")} judul={t("mm.judul")} sub={t("mm.sub")} status={{ live: !gagal, diperbarui, memuat, onMuat: muat }} />
        <div className="mt-5" style={{ color: C.teks }}>
        <button type="button" onClick={() => setBukaDetail(false)} className="flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground">
          <ArrowLeft className="h-4 w-4" />
          {t("mm.kembali")}
        </button>
        <div className="mt-3 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-foreground">
              <span className="font-mono">{terpilih.machine_code}</span> · {terpilih.machine_name}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">{terpilih.machine_type}</p>
          </div>
          {bisaUbah && (
            <button type="button" onClick={() => setForm("ubah")} className="h-8 rounded-full px-4 text-xs font-semibold outline-none focus-visible:ring-2" style={{ background: LIME, color: INK }}>
              {t("mm.ubahData")}
            </button>
          )}
        </div>

        <RuangKpi className="mt-5">
          <div className="mm-grid grid grid-cols-1 gap-3 lg:grid-cols-3">
            <Tile judul={t("mm.identitas")}>
              <dl>
                <Baris label={t("mm.f.kode")}>{terpilih.machine_code}</Baris>
                <Baris label={t("mm.f.nama")}>{terpilih.machine_name}</Baris>
                <Baris label={t("mm.f.tipe")}>{terpilih.machine_type}</Baris>
                <Baris label={t("mm.f.status")}>{t(`mm.st.${terpilih.machine_status}`)}</Baris>
                <Baris label={t("mm.f.plant")}>{tampil(terpilih.plant)}</Baris>
                <Baris label={t("mm.f.area")}>{tampil(terpilih.area)}</Baris>
                <Baris label={t("mm.f.line")}>{tampil(terpilih.line)}</Baris>
                <Baris label={t("mm.f.lokasi")}>{tampil(terpilih.location)}</Baris>
                <Baris label={t("mm.f.serial")}>{tampil(terpilih.serial_number)}</Baris>
                <Baris label={t("mm.f.instalasi")}>{tanggal(terpilih.installation_date, locale)}</Baris>
              </dl>
            </Tile>

            <Tile judul={t("mm.spesifikasi")}>
              {memuatDetail && !detailIni ? (
                <Skeleton className="h-24 w-full" />
              ) : (
                <div className="min-h-0 flex-1 overflow-y-auto">
                  {detailIni?.specification && Object.keys(detailIni.specification).length ? (
                    <dl>
                      {Object.entries(detailIni.specification).map(([k, v]) => (
                        <Baris key={k} label={labelSpek(k)}>
                          {nilaiSpek(v)}
                        </Baris>
                      ))}
                    </dl>
                  ) : (
                    <Kosong teks={t("mm.spesifikasiKosong")} />
                  )}
                  {detailIni && (
                    <>
                      <h4 className="mb-1 mt-4 text-[12px] font-medium" style={{ color: "var(--tx2)" }}>
                        {t("mm.konfigBerlaku")}
                      </h4>
                      <dl>
                        {Object.entries(detailIni.konfigurasi_berlaku).map(([k, v]) => (
                          <Baris key={k} label={labelKonfig(k)}>
                            <span className="font-mono">{nilaiKonfig(k, v)}</span>
                          </Baris>
                        ))}
                      </dl>
                    </>
                  )}
                </div>
              )}
            </Tile>

            <Tile solid judul={t("mm.skor")}>
              <p className="font-mono text-[56px] font-semibold leading-none tracking-[-0.04em] tabular-nums">{(p?.health_index ?? terpilih.kondisi?.health_index) != null ? Math.round((p?.health_index ?? terpilih.kondisi?.health_index) as number) : "-"}</p>
              <p className="mt-1.5 text-[13px] font-medium opacity-75">{labelKondisi(kondisiDari(terpilih))}</p>
              <dl className="mt-auto pt-6">
                <Baris label={t("mm.alert")}>{terpilih.peringatan_terbuka}</Baris>
                <Baris label={t("mm.f.pemeliharaan")}>{detailIni?.pemeliharaan_berjalan ?? "-"}</Baris>
                <Baris label={t("mm.f.dataTerakhir")}>{tanggal(detailIni?.kesegaran_data.waktu_data_terakhir, locale, true)}</Baris>
              </dl>
            </Tile>

            <Tile judul={`${t("mm.riwayat")}${riwayatIni ? ` (${riwayatIni.total})` : ""}`} className="lg:col-span-3">
              {riwayatIni && riwayatIni.items.length ? (
                <ul className="max-h-[320px] divide-y overflow-y-auto" style={{ borderColor: "var(--bd)" }}>
                  {riwayatIni.items.map((h) => (
                    <li key={h.history_id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-2.5 text-[13px]" style={{ borderColor: "var(--bd)" }}>
                      <span className="w-32 shrink-0 font-mono text-[12px]" style={{ color: "var(--tx3)" }}>
                        {tanggal(h.changed_at, locale, true)}
                      </span>
                      <span className="w-40 shrink-0 font-medium">{labelField(h.field)}</span>
                      <span className="min-w-0 flex-1 truncate" style={{ color: "var(--tx2)" }}>
                        {h.field === "dibuat" ? nilaiRiwayat(h.field, h.new_value) : `${nilaiRiwayat(h.field, h.old_value)} → ${nilaiRiwayat(h.field, h.new_value)}`}
                      </span>
                      <span className="shrink-0 text-[12px]" style={{ color: "var(--tx3)" }}>
                        {h.username ?? "-"}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <Kosong teks={t("mm.riwayatKosong")} />
              )}
            </Tile>
          </div>
        </RuangKpi>
        </div>
        {modal}
      </div>
    )
  }

  /* ---------- halaman utama: tata letak bento mengikuti wireframe v2 ---------- */
  const isiGrid = "mm-grid grid grid-cols-1 gap-[14px] sm:grid-cols-2 lg:grid-cols-4 lg:[grid-template-rows:276px_200px_200px_176px]"
  const labelSiklus = (st: string) => t(`mm.stp.${st}`)
  const totalSinyal = asalSinyal.reduce((a, [, n]) => a + n, 0)

  return (
    <div className="px-6 pb-6 pt-2">
      <PageHeader halaman={t("menu.machine")} judul={t("mm.judul")} sub={t("mm.sub")} status={{ live: !gagal, diperbarui, memuat, onMuat: muat }} />
      <div className="mt-6" style={{ color: C.teks }}>
        <div className="flex flex-wrap items-center gap-[10px]">
          <label className="flex h-[34px] min-w-[200px] flex-1 items-center rounded-full px-4" style={{ background: C.kartu }}>
            <input value={cari} onChange={(e) => setCari(e.target.value)} placeholder={t("mm.cari")} aria-label={t("mm.cari")} className="w-full bg-transparent text-[12px] outline-none placeholder:text-[rgba(231,236,245,.44)]" />
          </label>
          <FilterPil judul={t("mm.plant")} nilai={fPlant} onUbah={setFPlant} pilihan={pilihan(t("mm.plant"), plants)} />
          <FilterPil judul={t("mm.tipeFilter")} nilai={fTipe} onUbah={setFTipe} pilihan={pilihan(t("mm.tipeFilter"), tipes)} />
          <FilterPil judul={t("mm.statusFilter")} nilai={fStatus} onUbah={setFStatus} pilihan={pilihan(t("mm.statusFilter"), statuses, (s) => t(`mm.st.${s}`))} />
          <button type="button" onClick={muat} disabled={memuat} aria-label={t("peng.muatUlang")} className="rounded-full p-2 outline-none transition-colors hover:text-white focus-visible:ring-2 disabled:opacity-60" style={{ color: C.teks3 }}>
            <RefreshCw className={cn("h-4 w-4", memuat && "animate-spin")} />
          </button>
          {bisaTambah && (
            <button type="button" onClick={() => setForm("tambah")} className="flex items-center gap-1.5 rounded-full px-[18px] py-[9px] text-[12px] font-semibold outline-none transition-transform active:scale-[0.97] focus-visible:ring-2" style={{ background: C.lime, color: C.ink }}>
              <Plus className="h-3.5 w-3.5" aria-hidden />
              {t("mm.tambah")}
            </button>
          )}
        </div>

        {gagal && !mesin.length ? (
          <div className="mt-16 flex flex-col items-center gap-3 pb-10 text-center">
            <p style={{ color: C.teks2 }}>{t("mm.gagalMuat")}</p>
            <button type="button" onClick={muat} className="rounded-full px-4 py-2 text-sm font-semibold" style={{ background: C.lime, color: C.ink }}>
              {t("mm.coba")}
            </button>
          </div>
        ) : (
          <>
            <div className={cn("mt-[14px]", isiGrid)}>
              {/* 1. Armada mesin: daftar per mesin bergaya kotak "Onchain activity" (template web3-bento), diurutkan dari RUL terpendek.
                  Sampai 4 mesin, baris dibagi rata mengisi tinggi kotak (tanpa gulir); lebih dari 4 baru bisa digulir. */}
              <section
                className="flex min-h-[176px] min-w-0 flex-col overflow-hidden rounded-[22px] p-5 sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-start-1 lg:min-h-0"
                style={{ background: C.kartu, color: C.teks, border: `1px solid ${C.garis}` }}
              >
                <header className="mb-2 flex items-center justify-between gap-3">
                  <h3 className="text-[13px] font-medium" style={{ color: C.teks2 }}>
                    {t("mm.armada")}
                  </h3>
                </header>
                {memuat && !mesin.length ? (
                  <div className="space-y-2">
                    {[0, 1, 2, 3].map((i) => (
                      <Skeleton key={i} className="h-11 rounded-2xl" />
                    ))}
                  </div>
                ) : !mesin.length ? (
                  <Sepi teks="-" />
                ) : (
                  <ul className={cn("-mx-2 -mb-2 flex min-h-0 flex-1 flex-col", mesin.length > 4 ? "overflow-y-auto pr-1" : "justify-between")} aria-label={t("mm.perMesin")}>
                    {urutRul.map((m, i) => {
                      const k = kondisiDari(m)
                      const aktif = m.machine_id === pilihId
                      const rul = m.kondisi?.rul
                      const ada = rul?.status === "ok" && rul.hari != null
                      const angka = (v: number) => v.toLocaleString(locale, { maximumFractionDigits: 1 })
                      const alasan = t(`mm.rul.${rul?.status ?? "belum_ada"}`)
                      const rentang = ada && rul.bawah != null && rul.atas != null ? t("mm.rul.rentang", { a: angka(rul.bawah), b: angka(rul.atas) }) : null
                      const skor = m.kondisi?.health_index
                      const warnaStatus = k === "kritis" ? C.merah : k === "perhatian" ? C.amber : C.teks3
                      // kotak kiri = skor kesehatan, diwarnai menurut kondisi (lime normal, amber perhatian, merah kritis)
                      const warnaSkor = k === "kritis" ? C.merah : k === "perhatian" ? C.amber : k === "normal" ? C.lime : C.teks3
                      return (
                        <li
                          key={m.machine_id}
                          style={{ opacity: munculArmada ? 1 : 0, transform: munculArmada ? "none" : "translateY(6px)", transition: reduced ? "none" : `opacity 500ms ease ${300 + i * 70}ms, transform 500ms cubic-bezier(0.22,1,0.36,1) ${300 + i * 70}ms` }}
                        >
                          <button
                            type="button"
                            onClick={() => pilihMesin(m.machine_id)}
                            aria-pressed={aktif}
                            aria-label={t("mm.rul.aria", { kode: m.machine_code, kondisi: labelKondisi(k), rul: ada ? t("mm.rul.hari", { n: angka(rul.hari!) }) : alasan })}
                            title={ada ? (rentang ?? undefined) : alasan}
                            className="flex w-full items-center gap-3 rounded-2xl px-2 py-2 text-left outline-none transition-colors hover:bg-white/[.04] focus-visible:ring-2"
                            style={{ background: aktif ? "rgba(255,255,255,.05)" : undefined }}
                          >
                            <span
                              className="grid size-9 shrink-0 place-items-center rounded-xl font-mono text-[12px] font-semibold tabular-nums"
                              style={{ background: `color-mix(in oklch, ${warnaSkor} 14%, ${C.dalam})`, color: warnaSkor, boxShadow: aktif ? `inset 0 0 0 1.5px ${warnaSkor}` : undefined }}
                              title={t("mm.skorSingkat")}
                            >
                              {skor == null ? "–" : Math.round(skor)}
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-[13px] font-medium leading-[18px]" style={{ color: aktif ? C.lime : C.teks }}>
                                {m.machine_code}
                              </span>
                              <span className="block truncate text-[11px] leading-4" style={{ color: C.teks3 }}>
                                {m.machine_type} · {lalu(m.kondisi?.prediksi_terakhir, locale)}
                              </span>
                            </span>
                            <span className="shrink-0 text-right">
                              <span className="block font-mono text-[13px] font-medium leading-[18px] tabular-nums" style={{ color: ada ? C.teks : C.teks3 }}>
                                {ada ? t("mm.rul.hari", { n: angka(rul.hari!) }) : "–"}
                              </span>
                              <span className="flex items-center justify-end gap-1 font-mono text-[10px] font-semibold leading-4" style={{ color: warnaStatus }}>
                                {k === "kritis" && <span className="size-1.5 animate-pulse rounded-full motion-reduce:animate-none" style={{ background: C.merah }} aria-hidden />}
                                {labelKondisi(k).toLowerCase()}
                              </span>
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>

              {/* 2. Suhu ruangan: suhu dan kelembapan ruang jenis mesin terpilih (satu ruangan per jenis) */}
              <Kotak judul={t("mm.suhu")} sub={t("mm.suhu.sub", { tipe: terpilih?.machine_type ?? "" })} className="lg:col-start-3 lg:row-start-1">
                <SuhuRuangan token={token} mesinId={pilihId} tipe={terpilih?.machine_type ?? null} onSesiBerakhir={onSesiBerakhir} />
              </Kotak>

              {/* 3. Kesegaran data: gauge gradasi, jarum di umur data mesin terpilih */}
              <Kotak judul={t("mm.kesegaran")} sub={t("mm.umurData")} className="lg:col-start-4 lg:row-start-1">
                {mesin.length ? (
                  <div className="flex min-h-0 flex-1 flex-col items-center justify-center">
                    <div className="w-full max-w-[170px]">
                      <GaugeKesegaran posisi={terpilih ? posisiBand(terpilih) : null} />
                      <div className="-mt-1 flex justify-between text-[10px]" style={{ color: C.teks3 }}>
                        <span>{t("mm.segar")}</span>
                        <span>{t("mm.hilang")}</span>
                      </div>
                    </div>
                    <p className="mt-1.5 whitespace-nowrap font-mono text-[22px] font-semibold leading-none tabular-nums">{umurTerpilih == null ? "–" : t("mm.umurLalu", { u: durasiRinci(umurTerpilih, locale, t) })}</p>
                    <p className="mt-1.5 text-center font-mono text-[11px]">
                      <span style={{ color: C.teks2 }}>{terpilih?.machine_code}</span>
                      {terpilih && (
                        <span className="ml-1.5 font-semibold" style={{ color: statusSegar === "segar" ? C.lime : statusSegar === "terlambat" ? C.amber : C.merah }}>
                          {t(statusSegar === "segar" ? "mm.segar" : statusSegar === "terlambat" ? "mm.terlambat" : "mm.hilang")}
                        </span>
                      )}
                    </p>
                    <p className="mt-0.5 text-center text-[10px]" style={{ color: C.teks3 }}>
                      {t("mm.batasSegar", { a: durasi(batasTelat, locale, t), b: durasi(batasHilang, locale, t) })}
                    </p>
                    <ul className="mt-auto flex flex-wrap justify-center gap-x-3 gap-y-1 pt-2 text-[11px]" style={{ color: C.teks2 }}>
                      {([["segar", C.lime, "mm.segar"], ["terlambat", C.amber, "mm.terlambat"], ["tidak_tersedia", C.merah, "mm.hilang"]] as const)
                        .filter(([k]) => segar[k] > 0)
                        .map(([k, w, kunci]) => (
                          <li key={k} className="flex items-center gap-1.5">
                            <span className="h-2 w-2 rounded-full" style={{ background: w }} aria-hidden />
                            <span className="font-mono font-semibold tabular-nums" style={{ color: C.teks }}>{segar[k]}</span>
                            {t(kunci).toLowerCase()}
                          </li>
                        ))}
                    </ul>
                  </div>
                ) : (
                  <Sepi teks="-" />
                )}
              </Kotak>

              {/* 4. Tren Health Index: riwayat dan proyeksi semua mesin; baris mesin di bawah grafik juga pemilih mesin */}
              <Kotak judul={t("mm.hf.judul")} sub={t("mm.hf.sub")} className="sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-span-2 lg:row-start-2">
                <HealthForecast token={token} mesin={mesin} tampilkan={tersaring.map((m) => m.machine_id)} pilihId={pilihId} onPilih={pilihMesin} onSesiBerakhir={onSesiBerakhir} />
              </Kotak>

              {/* 5. Mesin terpilih: satu-satunya kotak lime solid */}
              <Kotak solid judul={t("mm.terpilih")} sub={terpilih?.machine_name} className="lg:col-start-3 lg:row-span-2 lg:row-start-2">
                {terpilih ? (
                  <>
                    <div className="mt-4 truncate font-mono text-[30px] font-semibold leading-tight">{terpilih.machine_code}</div>
                    <div className="mt-3.5 flex gap-2">
                      {[
                        { k: "mm.skorSingkat", v: terpilih.kondisi?.health_index != null ? String(Math.round(terpilih.kondisi.health_index)) : "–" },
                        { k: "mm.alertSingkat", v: String(terpilih.peringatan_terbuka) },
                        { k: "mm.rulSingkat", v: terpilih.kondisi?.rul?.status === "ok" && terpilih.kondisi.rul.hari != null ? terpilih.kondisi.rul.hari.toLocaleString(locale, { maximumFractionDigits: 1 }) : "–" },
                      ].map((x) => (
                        <div key={x.k} className="flex h-[62px] flex-1 flex-col justify-between rounded-2xl px-3 py-2" style={{ background: "color-mix(in oklch, oklch(0.24 0.06 135) 12%, transparent)" }}>
                          <span className="text-[10px] font-medium opacity-70">{t(x.k)}</span>
                          <span className="font-mono text-[22px] font-semibold leading-none">{x.v}</span>
                        </div>
                      ))}
                    </div>
                    <dl className="mt-4 space-y-2 text-[12px]">
                      {[
                        { k: "mm.f.tipe", v: `${terpilih.machine_type} · ${t(`mm.st.${terpilih.machine_status}`)}` },
                        { k: "mm.tab.lokasi", v: [terpilih.plant, terpilih.area, terpilih.line].filter(Boolean).join(" · ") || "-" },
                        { k: "mm.f.dataTerakhir", v: detailIni ? lalu(detailIni.kesegaran_data.waktu_data_terakhir, locale) : "…" },
                        {
                          k: "mm.rul.label",
                          v: (() => {
                            const r = terpilih.kondisi?.rul
                            const f = (v: number) => v.toLocaleString(locale, { maximumFractionDigits: 1 })
                            if (r?.status === "ok" && r.bawah != null && r.atas != null) return t("mm.rul.rentang", { a: f(r.bawah), b: f(r.atas) })
                            if (r?.status === "ok" && r.hari != null) return t("mm.rul.hari", { n: f(r.hari) })
                            return t(`mm.rul.${r?.status ?? "belum_ada"}`)
                          })(),
                        },
                      ].map((x) => (
                        <div key={x.k} className="flex items-baseline justify-between gap-3">
                          <dt className="shrink-0 opacity-65">{t(x.k)}</dt>
                          <dd className="min-w-0 truncate text-right font-semibold">{x.v}</dd>
                        </div>
                      ))}
                    </dl>
                    <div className="flex-1" />
                    <div className="flex gap-2 pt-3">
                      <button type="button" onClick={() => setBukaDetail(true)} className="h-[42px] flex-1 rounded-full text-[13px] font-semibold outline-none transition-transform active:scale-[0.98] focus-visible:ring-2 focus-visible:ring-[oklch(0.24_0.06_135)]" style={{ background: C.ink, color: C.lime }}>
                        {t("mm.bukaDetail")}
                      </button>
                      {bisaUbah && (
                        <button type="button" onClick={() => setForm("ubah")} className="h-[42px] w-[84px] rounded-full text-[13px] font-semibold outline-none transition-colors hover:bg-[color-mix(in oklch, oklch(0.24 0.06 135) 8%, transparent)] focus-visible:ring-2 focus-visible:ring-[oklch(0.24_0.06_135)]" style={{ border: "1.5px solid color-mix(in oklch, oklch(0.24 0.06 135) 40%, transparent)", color: C.ink }}>
                          {t("mm.ubahData")}
                        </button>
                      )}
                    </div>
                  </>
                ) : (
                  <Sepi teks={t("mm.pilihDulu")} />
                )}
              </Kotak>

              {/* 6. Siklus hidup: 5 tahap, angka = jumlah mesin */}
              <Kotak judul={t("mm.siklus")} sub={t("mm.s.siklus")} className="lg:col-start-4 lg:row-start-2">
                <ul className="my-auto flex gap-[5px]">
                  {STATUS_SIKLUS.map((st) => {
                    const n = mesin.filter((m) => m.machine_status === st).length
                    const dipilih = fStatus === st
                    return (
                      <li key={st} className="min-w-0 flex-1">
                        <button
                          type="button"
                          onClick={() => setFStatus(dipilih ? "semua" : st)}
                          disabled={n === 0 && !dipilih}
                          aria-pressed={dipilih}
                          title={t(`mm.st.${st}`)}
                          className="flex w-full flex-col items-center gap-1.5 rounded-xl outline-none focus-visible:ring-2 disabled:cursor-default"
                        >
                          <span
                            className="flex h-[46px] w-full items-center justify-center rounded-xl font-mono text-[18px] font-semibold"
                            style={{ background: n > 0 ? C.lime : C.dalam, color: n > 0 ? C.ink : C.teks3, boxShadow: dipilih ? `0 0 0 2px ${C.kartu}, 0 0 0 3.5px ${C.teks}` : undefined }}
                          >
                            {n}
                          </span>
                          <span className="max-w-full truncate text-[9px]" style={{ color: n > 0 ? C.teks4 : C.teks3 }}>
                            {labelSiklus(st)}
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </Kotak>

              {/* 7. Stabilitas model: pergeseran data live (PSI) dibanding pola saat model dilatih */}
              <Kotak judul={t("mm.stab")} sub={t("mm.stab.sub")} className="sm:col-span-2 lg:col-span-1 lg:col-start-4 lg:row-span-2 lg:row-start-3">
                <StabilitasModel token={token} mesin={mesin} pilihId={pilihId} onPilih={pilihMesin} onSesiBerakhir={onSesiBerakhir} />
              </Kotak>

              {/* 8. Riwayat perubahan seluruh mesin */}
              <Kotak judul={t("mm.riwayat")} sub={t("mm.s.riwayat")} className="sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-start-4">
                {aktivitas.length ? (
                  <ul className="mt-1 flex min-h-0 flex-1 flex-col justify-evenly">
                    {aktivitas.map((h) => (
                      <li key={h.id} className="flex items-center gap-[10px]">
                        <span className="flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-full text-[10px] font-bold" style={{ background: warnaPengguna(h.oleh), color: C.ink }} title={h.oleh ?? "-"}>
                          {h.oleh ? h.oleh.slice(0, 2).toUpperCase() : "–"}
                        </span>
                        <span className="flex min-w-0 flex-1 flex-col">
                          <span className="truncate font-mono text-[11px] font-semibold leading-[13px]">
                            {h.kode} <span style={{ color: C.teks3 }}>· {labelField(h.field)}</span>
                          </span>
                          <span className="truncate text-[11px] leading-[13px]" style={{ color: C.teks2 }}>
                            {h.field === "dibuat" ? nilaiRiwayat(h.field, h.baru) : `${nilaiRiwayat(h.field, h.lama)} → ${nilaiRiwayat(h.field, h.baru)}`}
                          </span>
                        </span>
                        <span className="shrink-0 whitespace-nowrap font-mono text-[10px]" style={{ color: C.teks3 }}>
                          {lalu(h.waktu, locale)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Sepi teks={t("mm.riwayatKosong")} />
                )}
              </Kotak>

              {/* 9. Sumber data: jumlah sinyal per asal */}
              <Kotak judul={t("mm.sumber")} sub={t("mm.s.sumber")} className="sm:col-span-2 lg:col-span-1 lg:col-start-3 lg:row-start-4">
                {asalSinyal.length ? (
                  <ul className="mt-[10px] flex min-h-0 flex-1 flex-col justify-evenly gap-1.5">
                    {asalSinyal.slice(0, 3).map(([asal, n], i) => {
                      const w = [C.lime, C.teks2, C.teks3][i]
                      return (
                        <li key={asal} className="min-w-0">
                          <div className="flex items-baseline justify-between gap-2 text-[11px]">
                            <span className="flex min-w-0 items-center gap-1.5" style={{ color: C.teks4 }}>
                              <span className="h-[7px] w-[7px] shrink-0 rounded-full" style={{ background: w }} aria-hidden />
                              <span className="truncate">{t(`mm.asal.${asal}`)}</span>
                            </span>
                            <span className="shrink-0 font-mono text-[13px] font-semibold tabular-nums">{n.toLocaleString(locale)}</span>
                          </div>
                          <div className="mt-1">
                            <BatangIsi persen={Math.max(4, Math.round((n / totalSinyal) * 100))} warna={w} tinggi={5} />
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                ) : (
                  <Sepi teks={t("mm.sumberKosong")} />
                )}
              </Kotak>
            </div>

            {/* legenda warna */}
            <ul className="mt-4 flex flex-wrap gap-x-5 gap-y-1.5 text-[11px]" style={{ color: C.teks2 }}>
              {[
                { w: C.lime, k: "mm.leg.normal" },
                { w: C.amber, k: "mm.leg.perhatian" },
                { w: C.merah, k: "mm.leg.kritis" },
                { w: C.abu, k: "mm.leg.netral" },
              ].map((x) => (
                <li key={x.k} className="flex items-center gap-1.5">
                  <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: x.w }} aria-hidden />
                  {t(x.k)}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      {modal}
    </div>
  )
}

/* ---------- form tambah / ubah mesin ---------- */

type Isian = { k: string; v: string }
const kelasInput = "h-9 w-full rounded-lg border border-input bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"

function FormMesin({
  t,
  mode,
  mesin,
  detail,
  tipeSaran,
  onTutup,
  onSimpan,
}: {
  t: Terjemah
  mode: "tambah" | "ubah"
  mesin: MesinLengkap | null
  detail: DetailMesin | null
  tipeSaran: string[]
  onTutup: () => void
  onSimpan: (data: MesinBaruData, spesifikasi: Record<string, unknown>) => Promise<void>
}) {
  const [nilai, setNilai] = useState<MesinBaruData>({
    machine_code: mesin?.machine_code ?? "",
    machine_name: mesin?.machine_name ?? "",
    machine_type: mesin?.machine_type ?? "",
    machine_status: mesin?.machine_status ?? "aktif",
    plant: mesin?.plant ?? "",
    area: mesin?.area ?? "",
    line: mesin?.line ?? "",
    location: mesin?.location ?? "",
    serial_number: mesin?.serial_number ?? "",
    description: mesin?.description ?? "",
    installation_date: mesin?.installation_date ?? "",
  })
  const [spek, setSpek] = useState<Isian[]>(() => Object.entries(detail?.specification ?? {}).map(([k, v]) => ({ k, v: v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v) })))
  const [galat, setGalat] = useState("")
  const [menyimpan, setMenyimpan] = useState(false)
  const pertama = useRef<HTMLInputElement>(null)

  useEffect(() => {
    pertama.current?.focus()
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onTutup()
    document.addEventListener("keydown", esc)
    return () => document.removeEventListener("keydown", esc)
  }, [onTutup])

  const set = (k: keyof MesinBaruData) => (e: { target: { value: string } }) => setNilai((n) => ({ ...n, [k]: e.target.value }))

  const kirim = async () => {
    const kode = nilai.machine_code.trim()
    if (mode === "tambah" && (!kode || !nilai.machine_name.trim() || !nilai.machine_type.trim())) return setGalat(t("mm.form.wajib"))
    if (mode === "tambah" && kode.length < 2) return setGalat(t("mm.form.kodePendek"))
    const data: MesinBaruData = { ...nilai, machine_code: kode }
    for (const k of Object.keys(data) as (keyof MesinBaruData)[]) if (typeof data[k] === "string" && !data[k]!.trim() && !["machine_code", "machine_name", "machine_type"].includes(k)) delete data[k]
    const spesifikasi: Record<string, unknown> = {}
    for (const { k, v } of spek) if (k.trim() && v.trim()) spesifikasi[k.trim()] = /^-?\d+(\.\d+)?$/.test(v.trim()) ? Number(v.trim()) : v.trim()
    setMenyimpan(true)
    setGalat("")
    try {
      await onSimpan(data, spesifikasi)
    } catch (e) {
      setGalat(e instanceof Error ? e.message : String(e))
      setMenyimpan(false)
    }
  }

  const kolom = ({ label, k, tipe = "text", baca = false, daftar }: { label: string; k: keyof MesinBaruData; tipe?: string; baca?: boolean; daftar?: string }) => (
    <label className="block text-xs font-medium text-muted-foreground">
      {label}
      <input ref={k === "machine_code" || (mode === "ubah" && k === "machine_name") ? pertama : undefined} type={tipe} value={nilai[k] ?? ""} onChange={set(k)} readOnly={baca} list={daftar} className={cn(kelasInput, "mt-1 text-foreground", baca && "opacity-60")} />
    </label>
  )

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4" onMouseDown={(e) => e.target === e.currentTarget && onTutup()}>
      <div role="dialog" aria-modal="true" aria-label={mode === "tambah" ? t("mm.form.tambahJudul") : t("mm.form.ubahJudul", { kode: mesin?.machine_code ?? "" })} className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-[22px] border border-border bg-card p-6 text-card-foreground shadow-2xl">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">{mode === "tambah" ? t("mm.form.tambahJudul") : t("mm.form.ubahJudul", { kode: mesin?.machine_code ?? "" })}</h2>
          <button type="button" onClick={onTutup} aria-label={t("mm.form.batal")} className="text-muted-foreground hover:text-foreground">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
          {kolom({ label: t("mm.f.kode"), k: "machine_code", baca: mode === "ubah" })}
          {kolom({ label: t("mm.f.nama"), k: "machine_name" })}
          {kolom({ label: t("mm.f.tipe"), k: "machine_type", baca: mode === "ubah", daftar: "daftar-tipe-mesin" })}
          <label className="block text-xs font-medium text-muted-foreground">
            {t("mm.f.status")}
            <select value={nilai.machine_status} onChange={set("machine_status")} className={cn(kelasInput, "mt-1 text-foreground")}>
              {STATUS_SIKLUS.map((s) => (
                <option key={s} value={s}>
                  {t(`mm.st.${s}`)}
                </option>
              ))}
            </select>
          </label>
          {kolom({ label: t("mm.f.plant"), k: "plant" })}
          {kolom({ label: t("mm.f.area"), k: "area" })}
          {kolom({ label: t("mm.f.line"), k: "line" })}
          {kolom({ label: t("mm.f.lokasi"), k: "location" })}
          {kolom({ label: t("mm.f.serial"), k: "serial_number" })}
          {kolom({ label: t("mm.f.instalasi"), k: "installation_date", tipe: "date", baca: mode === "ubah" })}
        </div>
        <label className="mt-3 block text-xs font-medium text-muted-foreground">
          {t("mm.f.deskripsi")}
          <textarea value={nilai.description ?? ""} onChange={set("description")} rows={2} className={cn(kelasInput, "mt-1 h-auto py-2 text-foreground")} />
        </label>
        <datalist id="daftar-tipe-mesin">
          {tipeSaran.map((x) => (
            <option key={x} value={x} />
          ))}
        </datalist>

        {mode === "ubah" && (
          <fieldset className="mt-4">
            <legend className="text-xs font-medium text-muted-foreground">{t("mm.form.spesifikasi")}</legend>
            <div className="mt-2 space-y-2">
              {spek.map((r, i) => (
                <div key={i} className="flex gap-2">
                  <input value={r.k} placeholder={t("mm.form.namaIsian")} aria-label={t("mm.form.namaIsian")} onChange={(e) => setSpek((s) => s.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))} className={cn(kelasInput, "flex-1")} />
                  <input value={r.v} placeholder={t("mm.form.nilai")} aria-label={t("mm.form.nilai")} onChange={(e) => setSpek((s) => s.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))} className={cn(kelasInput, "flex-1")} />
                  <button type="button" aria-label={t("mm.form.hapus")} onClick={() => setSpek((s) => s.filter((_, j) => j !== i))} className="px-1 text-muted-foreground hover:text-foreground">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
            <button type="button" onClick={() => setSpek((s) => [...s, { k: "", v: "" }])} className="mt-2 flex items-center gap-1 text-xs font-medium text-primary hover:underline">
              <Plus className="h-3.5 w-3.5" />
              {t("mm.form.tambahIsian")}
            </button>
          </fieldset>
        )}

        {galat && (
          <p role="alert" className="mt-4 rounded-lg bg-destructive/15 px-3 py-2 text-sm text-destructive">
            {galat}
          </p>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onTutup} className="rounded-full px-4 py-2 text-sm text-muted-foreground hover:text-foreground">
            {t("mm.form.batal")}
          </button>
          <button type="button" onClick={kirim} disabled={menyimpan} className="rounded-full px-5 py-2 text-sm font-semibold outline-none transition-transform active:scale-[0.97] focus-visible:ring-2 disabled:opacity-60" style={{ background: LIME, color: INK }}>
            {menyimpan ? t("mm.form.menyimpan") : t("mm.form.simpan")}
          </button>
        </div>
      </div>
    </div>
  )
}