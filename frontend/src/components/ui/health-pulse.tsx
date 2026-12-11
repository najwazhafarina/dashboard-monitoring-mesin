"use client"

/**
 * Machine Health Pulse: gauge skor kondisi, grafik denyut, tren 24 jam, dan pilihan mesin.
 * Gaya grafik diambil dari template "Interactive Tech Stack Bento Grid" (21st.dev), yaitu kartu Server latency:
 * garis halus dengan bayangan, isi gradien, garis bantu putus-putus, titik di ujung yang berdenyut,
 * serta kursor bergaris dengan tooltip. Kartu memakai cangkang cahaya dari template yang sama (GlowShell): tepi, sorotan, dan kisi tipis
 * mengikuti kursor. Warna status mengikuti aksen dashboard: sehat = lime, waspada = oranye, kritis = merah.
 *
 * Data asli dari GET /api/machines/{id}/live:
 *  - angka besar dan gauge: skor.nilai (skor yang dihaluskan)
 *  - garis: skor.titik_mentah (skor sebelum dihaluskan), sumbu-y otomatis mengikuti 60 titik terakhir (rentang minimal 10 poin),
 *    angka sumbunya disembunyikan; nilai persisnya ada di tooltip
 *  - tren 24 jam: skor.tren (kosong bila riwayat belum cukup, tidak diisi angka karangan)
 *  - status dan batas: skor.status, batas_sehat, batas_waspada. Tidak ada kategori "Excellent" karena backend tidak mendefinisikannya.
 * Harus dipasang di dalam <RuangKpi> (memakai variabel warna dan animasi kartu KPI).
 */
import * as React from "react"
import { INK } from "@/components/ui/bento"
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, Info, Minus, XCircle } from "lucide-react"

import type { BarisMesin } from "@/components/ui/kondisi-mesin-donut"
import { GalatApi, ambilLive, type DataLive, type MesinRingkas } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

const JUMLAH_TITIK = 60 // titik terakhir yang digambar
const JEDA_MS = 2000 // jarak antar pengambilan data (backend menyarankan 1 sampai 2 detik, dengan parameter sejak)
const LIME_HEX = "#b4f24e" // aksen dashboard (setara oklch(0.89 0.2 128)), dalam hex karena kode ini menambahkan transparansi lewat hex
const WARNA = { sehat: LIME_HEX, waspada: "#f59e0b", kritis: "#ef4444" } as const // sehat = lime, waspada = oranye, kritis = merah
// Warna teks status di atas latar putih
const TEKS = { sehat: LIME_HEX, waspada: "#fbbf24", kritis: "#ef4444" } as const
// Warna cahaya kursor, "r, g, b" supaya bisa dipakai di dalam rgba()
const CAHAYA = { sehat: "180, 242, 78", waspada: "245, 158, 11", kritis: "239, 68, 68" } as const
const CAHAYA_NETRAL = "148, 163, 184"
// Variabel kartu KPI (tema terang) dipakai apa adanya; hanya warna "baik" dijadikan biru sidebar
const TEMA_KARTU = { "--good": LIME_HEX } as React.CSSProperties
const GRID_GAMBAR = "linear-gradient(rgba(255,255,255,0.06) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.06) 1px, transparent 1px)"
type Status = keyof typeof WARNA

const GALAT_UMUM = "__gagal__"
const statusDari = (s: string | undefined): Status => (s === "sehat" || s === "waspada" || s === "kritis" ? s : "waspada")

type Titik = { ms: number; mentah: number; halus: number | null }

/* ------------------------------------------------------------------ pembantu */

/** Menghitung naik dari angka sekarang ke angka baru setiap target berubah. */
function useTween(target: number, ms = 600) {
  const [v, setV] = React.useState(target)
  const dari = React.useRef(target)
  React.useEffect(() => {
    if (typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      dari.current = target
      setV(target)
      return
    }
    const mulai = performance.now()
    const a = dari.current
    let raf = 0
    const f = (t: number) => {
      const p = Math.min(1, (t - mulai) / ms)
      const e = 1 - Math.pow(1 - p, 3)
      dari.current = a + (target - a) * e
      setV(dari.current)
      if (p < 1) raf = requestAnimationFrame(f)
    }
    raf = requestAnimationFrame(f)
    return () => cancelAnimationFrame(raf)
  }, [target, ms])
  return v
}

/** Garis halus melewati titik-titik (kurva kubik, tanpa melampaui nilai titik). */
function jalurHalus(pts: { x: number; y: number }[]): string {
  return pts.reduce((d, p, i) => {
    if (i === 0) return `M ${p.x} ${p.y}`
    const prev = pts[i - 1]
    const mid = (prev.x + p.x) / 2
    return `${d} C ${mid} ${prev.y}, ${mid} ${p.y}, ${p.x} ${p.y}`
  }, "")
}

/** Rentang sumbu-y: mengikuti nilai terendah dan tertinggi, minimal 10 poin, tetap di dalam 0 sampai 100. */
function rentangY(vals: number[]): [number, number] {
  const mn = Math.min(...vals)
  const mx = Math.max(...vals)
  const span = Math.max(mx - mn, 10)
  const tengah = (mx + mn) / 2
  let lo = tengah - span / 2
  let hi = tengah + span / 2
  if (lo < 0) {
    hi -= lo
    lo = 0
  }
  if (hi > 100) {
    lo -= hi - 100
    hi = 100
  }
  return [Math.max(0, lo), Math.min(100, hi)]
}

function waktuLengkap(d: Date, locale: string) {
  const tgl = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", year: "numeric" }).format(d)
  const jam = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
  return locale.startsWith("ja") ? `${tgl} ${jam}` : `${jam}, ${tgl}`
}

/* ------------------------------------------------------------------ cangkang cahaya */
/**
 * Cangkang kartu dari template Bento: tepi redup, tepi terang, sorotan, dan kisi tipis yang mengikuti kursor.
 * Di layar sentuh, jari yang digeser di atas kartu juga menyalakannya. Isi kartu tidak ikut dirender ulang saat kursor bergerak.
 */
function GlowShell({ rgb, children }: { rgb: string; children: React.ReactNode }) {
  const [pos, setPos] = React.useState({ x: 0, y: 0 })
  const [aktif, setAktif] = React.useState(false)

  const ke = (cx: number, cy: number, el: HTMLElement) => {
    const r = el.getBoundingClientRect()
    setPos({ x: cx - r.left, y: cy - r.top })
  }
  const gerakMouse = (e: React.MouseEvent<HTMLDivElement>) => ke(e.clientX, e.clientY, e.currentTarget)
  const sentuh = (e: React.TouchEvent<HTMLDivElement>) => {
    const jari = e.touches[0]
    if (jari) {
      ke(jari.clientX, jari.clientY, e.currentTarget)
      setAktif(true)
    }
  }
  const topeng = `radial-gradient(220px circle at ${pos.x}px ${pos.y}px, black, transparent 75%)`

  return (
    <div
      onMouseMove={gerakMouse}
      onMouseEnter={() => setAktif(true)}
      onMouseLeave={() => setAktif(false)}
      onTouchStart={sentuh}
      onTouchMove={sentuh}
      onTouchEnd={() => setAktif(false)}
      onFocus={() => setAktif(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setAktif(false)
      }}
      className="relative min-w-0 rounded-[26px]"
      style={{ ...TEMA_KARTU, color: "var(--tx)", boxShadow: "var(--shadow)" }}
    >
      {/* tepi 1: border redup */}
      <div aria-hidden="true" className="absolute inset-0 rounded-[26px]" style={{ background: "var(--bd)" }} />

      {/* tepi 2: border terang yang mengikuti kursor */}
      <div
        aria-hidden="true"
        className={cn("absolute inset-0 rounded-[26px] transition-opacity duration-500", aktif ? "opacity-100" : "opacity-0")}
        style={{ background: `radial-gradient(240px circle at ${pos.x}px ${pos.y}px, rgba(${rgb}, 0.95), transparent 70%)` }}
      />

      {/* wajah kartu: sorotan dan kisi ada di dalamnya */}
      <div aria-hidden="true" className="absolute inset-px overflow-hidden rounded-[25px]" style={{ background: "var(--card)" }}>
        <div
          className={cn("absolute inset-0 transition-opacity duration-500", aktif ? "opacity-100" : "opacity-0")}
          style={{ background: `radial-gradient(380px circle at ${pos.x}px ${pos.y}px, rgba(${rgb}, 0.12), transparent 65%)` }}
        />
        <div
          className={cn("absolute inset-0 transition-opacity duration-500", aktif ? "opacity-100" : "opacity-0")}
          style={{ backgroundImage: GRID_GAMBAR, backgroundSize: "26px 26px", maskImage: topeng, WebkitMaskImage: topeng }}
        />
      </div>

      {/* isi */}
      <div className="relative z-10 flex h-full min-w-0 flex-col">{children}</div>
    </div>
  )
}

/* ------------------------------------------------------------------ gauge */
function Gauge({ nilai, warna }: { nilai: number | null; warna: string }) {
  const R = 52
  const C = 2 * Math.PI * R
  const SUDUT = 0.75 // busur 270 derajat, terbuka di bawah
  const p = Math.max(0, Math.min(100, nilai ?? 0)) / 100
  return (
    <svg viewBox="0 0 132 132" className="h-[132px] w-[132px]" aria-hidden="true">
      <g transform="rotate(135 66 66)">
        <circle cx="66" cy="66" r={R} fill="none" strokeWidth="11" strokeLinecap="round" strokeDasharray={`${C * SUDUT} ${C}`} style={{ stroke: "var(--bd)" }} />
        {nilai !== null && p > 0 && (
          <circle
            cx="66"
            cy="66"
            r={R}
            fill="none"
            strokeWidth="11"
            strokeLinecap="round"
            strokeDasharray={`${C * SUDUT * p} ${C}`}
            style={{ stroke: warna, filter: `drop-shadow(0 0 5px ${warna}66)`, transition: "stroke-dasharray .6s cubic-bezier(.3,.7,.2,1), stroke .3s" }}
          />
        )}
      </g>
    </svg>
  )
}

/* ------------------------------------------------------------------ grafik denyut */
/** Garis putus-putus batas skor (seperti KKM): batas sehat dan batas waspada, digambar mengikuti skala grafik. */
type GarisBatas = { nilai: number; label: string }

function Denyut({ titik, warna, locale, nf, label, tMentah, tHalus, batas }: { titik: Titik[]; warna: string; locale: string; nf: (n: number) => string; label: string; tMentah: string; tHalus: string; batas?: GarisBatas[] }) {
  const [hi, setHi] = React.useState<number | null>(null)
  const gid = "hp-" + React.useId().replace(/[^a-zA-Z0-9]/g, "")
  const n = titik.length
  // batas ikut dihitung dalam skala supaya garisnya selalu terlihat, juga saat skor jauh di bawahnya
  const [lo, atas] = rentangY([...titik.map((p) => p.mentah), ...(batas ?? []).map((b) => b.nilai)])
  const yBatas = (v: number) => 92 - ((v - lo) / (atas - lo || 1)) * 84
  // viewBox 0..100: ruang 8% di atas dan bawah supaya garis tidak menempel pinggir
  const pts = titik.map((p, i) => ({ x: n <= 1 ? 50 : (i / (n - 1)) * 100, y: 92 - ((p.mentah - lo) / (atas - lo || 1)) * 84 }))
  const garis = jalurHalus(pts)
  const area = `${garis} L 100 100 L 0 100 Z`
  const tampil = hi ?? n - 1

  const gerak = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const rasio = Math.min(1, Math.max(0, (e.clientX - r.left) / (r.width || 1)))
    setHi(Math.round(rasio * (n - 1)))
  }

  return (
    <div className="relative min-h-[150px] flex-1 cursor-crosshair touch-none select-none" onPointerMove={gerak} onPointerLeave={() => setHi(null)} role="img" aria-label={label}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full overflow-visible">
        <defs>
          <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={warna} stopOpacity="0.28" />
            <stop offset="100%" stopColor={warna} stopOpacity="0" />
          </linearGradient>
        </defs>
        {[25, 50, 75].map((y) => (
          <line key={y} x1="0" x2="100" y1={y} y2={y} strokeDasharray="3 4" vectorEffect="non-scaling-stroke" style={{ stroke: "var(--grid)" }} />
        ))}
        {(batas ?? []).map((b) => (
          <line key={b.nilai} x1="0" x2="100" y1={yBatas(b.nilai)} y2={yBatas(b.nilai)} strokeWidth="1.5" strokeDasharray="4 5" vectorEffect="non-scaling-stroke" style={{ stroke: "var(--tx3)" }} />
        ))}
        <path d={area} fill={`url(#${gid})`} />
        <path d={garis} fill="none" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" style={{ stroke: warna, filter: `drop-shadow(0 0 5px ${warna}88)` }} />
        {hi !== null && <line x1={pts[hi].x} x2={pts[hi].x} y1="0" y2="100" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" style={{ stroke: `${warna}80` }} />}
      </svg>

      {(batas ?? []).map((b) => (
        <span key={`b${b.nilai}`} aria-hidden="true" className="pointer-events-none absolute left-1 -translate-y-full font-mono text-[10px]" style={{ top: `${yBatas(b.nilai)}%`, color: "var(--tx3)" }}>
          {b.label}
        </span>
      ))}

      {/* titik yang sedang dibaca: ujung kanan, atau titik di bawah kursor */}
      <span aria-hidden="true" className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${pts[tampil].x}%`, top: `${pts[tampil].y}%` }}>
        {hi === null && <span className="kd-ping absolute inset-0 rounded-full" style={{ background: warna }} />}
        <span className="relative block h-3 w-3 rounded-full border-2 bg-[#0f1524]" style={{ borderColor: warna, boxShadow: `0 0 10px ${warna}aa` }} />
      </span>

      {hi !== null && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute top-1 w-[132px] rounded-[10px] border p-2.5 text-[12px]"
          style={{ left: `clamp(0px, calc(${pts[hi].x}% - 66px), calc(100% - 132px))`, background: "var(--card)", backdropFilter: "blur(12px)", borderColor: "var(--bd2)", boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)" }}
        >
          <div className="font-mono text-[11.5px]" style={{ color: "var(--tx3)" }}>
            {new Date(titik[hi].ms).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false })}
          </div>
          <div className="mt-1 flex items-center justify-between gap-2 font-mono font-semibold tabular-nums">
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full" style={{ background: warna }} />
              <span className="font-normal" style={{ color: "var(--tx2)" }}>{tMentah}</span>
            </span>
            {nf(titik[hi].mentah)}
          </div>
          {titik[hi].halus !== null && (
            <div className="mt-0.5 flex items-center justify-between gap-2 font-mono tabular-nums">
              <span className="pl-3.5" style={{ color: "var(--tx2)" }}>{tHalus}</span>
              {nf(titik[hi].halus as number)}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ kartu */
type Props = {
  token: string
  mesin: MesinRingkas[]
  onSesiBerakhir: () => void
  /** Teks label simulasi dari backend, jadi keterangan saat lencana Simulasi disentuh. */
  labelSimulasi?: string
  /** Prediksi model terbaru per mesin (sama dengan panel Kondisi mesin). Bila diisi, ditampilkan di bawah grafik sebagai pembanding skor sensor live. */
  prediksi?: BarisMesin[]
}

/** Warna titik dan teks untuk kondisi hasil prediksi model. */
const WARNA_PRED = { normal: LIME_HEX, perhatian: "#f59e0b", kritis: "#ef4444", tidak_tersedia: "#94a3b8" } as const
const TEKS_PRED = { normal: LIME_HEX, perhatian: "#fbbf24", kritis: "#ef4444", tidak_tersedia: "#94a3b8" } as const

export function HealthPulse({ token, mesin, onSesiBerakhir, labelSimulasi, prediksi }: Props) {
  const { t, locale } = useBahasa()
  const [kode, setKode] = React.useState<string | null>(null)
  const aktif = mesin.find((m) => m.machine_code === kode) ?? mesin[0]
  const aktifId = aktif?.machine_id
  const [meta, setMeta] = React.useState<DataLive | null>(null)
  const [titik, setTitik] = React.useState<Titik[]>([])
  const [galat, setGalat] = React.useState<string | null>(null)
  const [diterima, setDiterima] = React.useState<number | null>(null) // sementara, untuk diagnosa: jumlah titik pada respons terakhir
  const berakhir = React.useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  React.useEffect(() => {
    if (aktifId === undefined) return
    let batal = false
    let timer = 0
    let seri: Titik[] = []
    setMeta(null)
    setTitik([])
    setGalat(null)

    const ambil = async (awal: boolean) => {
      if (!awal && document.hidden) {
        timer = window.setTimeout(() => void ambil(false), JEDA_MS)
        return
      }
      try {
        const sejak = seri.length ? seri[seri.length - 1].ms : undefined
        const r = await ambilLive(token, aktifId, sejak === undefined ? { detik: 3600 } : { detik: 300, sejak })
        if (batal) return
        setMeta(r)
        setGalat(null)
        if (r.tersedia && r.skor) {
          const halus = new Map(r.skor.titik.map(([ms, v]) => [ms, v]))
          const mentahDariServer = r.skor.titik_mentah ?? r.skor.titik
          setDiterima(mentahDariServer.length)
          const batasMs = seri.length ? seri[seri.length - 1].ms : -Infinity
          const baru = mentahDariServer.filter(([ms]) => ms > batasMs).map(([ms, v]) => ({ ms, mentah: v, halus: halus.get(ms) ?? null }))
          if (baru.length) {
            seri = [...seri, ...baru].slice(-JUMLAH_TITIK)
            setTitik(seri)
          }
        }
      } catch (e) {
        if (batal) return
        console.error("[HealthPulse]", e)
        if (e instanceof GalatApi && e.status === 401) berakhir.current()
        else setGalat(e instanceof Error && e.message ? e.message : GALAT_UMUM)
      } finally {
        if (!batal) timer = window.setTimeout(() => void ambil(false), JEDA_MS)
      }
    }
    void ambil(true)
    return () => {
      batal = true
      window.clearTimeout(timer)
    }
  }, [token, aktifId])

  const nf1 = (n: number) => n.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const skor = meta?.skor
  const berhenti = meta?.status_mesin === "STOPPED"
  const ada = !!meta?.tersedia && !!skor && !berhenti // mesin berhenti: skor kesehatan tidak ditampilkan
  const status = statusDari(skor?.status)
  const warna = ada ? WARNA[status] : "#94a3b8"
  const nilai = ada ? skor!.nilai : null
  const angka = useTween(nilai ?? 0)
  const segar = meta?.kesegaran === "segar"
  const memuat = meta === null && galat === null
  const tren = skor?.tren ?? null
  const arahTren = tren ? (Math.abs(tren.nilai) < 0.05 ? "datar" : tren.nilai > 0 ? "naik" : "turun") : null

  // Prediksi model untuk mesin yang dipilih (sumber berbeda dari skor sensor live di atas)
  const pred = prediksi?.find((p) => p.kode === aktif?.machine_code)
  const kondPred = pred?.kondisi ?? "tidak_tersedia"
  const adaPred = !!pred && kondPred !== "tidak_tersedia"
  const namaKondPred = kondPred === "normal" ? t("kpi.normal") : kondPred === "perhatian" ? t("kpi.perhatian") : kondPred === "kritis" ? t("kpi.kritis") : ""
  const rincianPred = adaPred
    ? [
        pred!.skor !== null ? t("pulse.prediksiSkor", { n: nf1(pred!.skor) }) : "",
        pred!.rulHari !== null ? `${t("kpi.kolomRul")} ${t("kpi.hariN", { n: nf1(pred!.rulHari) })}` : "",
      ].filter(Boolean)
    : []

  const IkonStatus = status === "sehat" ? CheckCircle2 : status === "waspada" ? AlertTriangle : XCircle
  const angkaBatas = (x: number) => (Number.isInteger(x) ? String(x) : nf1(x))
  // Pesan untuk bilah di bawah grafik: rentang status bila data ada, selain itu alasan atau galat
  const pesanGalat = galat === GALAT_UMUM ? t("pulse.gagal") : galat
  const keterangan = ada
    ? status === "sehat"
      ? t("pulse.ketSehat", { batas: angkaBatas(skor!.batas_sehat) })
      : status === "waspada"
        ? t("pulse.ketWaspada", { bawah: angkaBatas(skor!.batas_waspada), atas: angkaBatas(skor!.batas_sehat) })
        : t("pulse.ketKritis", { batas: angkaBatas(skor!.batas_waspada) })
    : berhenti
      ? t("pulse.berhentiKet")
      : pesanGalat ?? (meta ? meta.alasan || t("pulse.tidakTersedia") : t("pulse.memuat"))

  return (
    <GlowShell rgb={ada ? CAHAYA[status] : CAHAYA_NETRAL}>
      {/* judul dan pilihan mesin */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-5 pt-4">
        <div className="mr-auto flex min-w-0 items-center gap-2">
          <Activity className="h-4 w-4 shrink-0" style={{ color: LIME_HEX }} aria-hidden="true" />
          <h3 className="truncate text-[13px] font-semibold">{t("pulse.judul")}</h3>
          <span title={t("pulse.info")} aria-label={t("pulse.info")} className="cursor-help" style={{ color: "var(--tx3)" }}>
            <Info className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
          <span title={labelSimulasi ?? t("pulse.simulasiTip")} className="cursor-help rounded-md bg-[#6d4aff]/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#a78bfa]">
            {t("badge.simulasi")}
          </span>
        </div>
        <div role="group" aria-label={t("pulse.pilihMesin")} className="flex items-center gap-0.5 rounded-full p-0.5" style={{ background: "var(--hv)", border: "1px solid var(--bd)" }}>
          {mesin.map((m) => {
            const on = m.machine_id === aktifId
            return (
              <button
                key={m.machine_id}
                type="button"
                aria-pressed={on}
                onClick={() => setKode(m.machine_code)}
                className="rounded-full px-3 py-1 text-[12px] font-semibold transition-colors"
                style={on ? { background: LIME_HEX, color: INK } : { color: "var(--tx2)" }}
              >
                {m.machine_code}
              </button>
            )
          })}
        </div>
      </div>

      <div className="flex flex-1 flex-wrap items-stretch gap-x-5 gap-y-4 px-5 pb-4 pt-3">
        {/* gauge */}
        <div className="flex w-[156px] shrink-0 flex-col items-center">
          <div className="mb-1 text-[11px] font-medium uppercase tracking-wide" style={{ color: "var(--tx3)" }}>{t("pulse.skorLive")}</div>
          <div className="relative">
            <Gauge nilai={nilai} warna={warna} />
            <div className="absolute inset-0 flex flex-col items-center justify-center">
              {nilai === null ? (
                <span className="text-[13px] font-medium" style={{ color: "var(--tx3)" }}>{memuat ? "…" : berhenti ? t("pulse.berhenti") : "N/A"}</span>
              ) : (
                <>
                  <span className="font-mono text-[34px] font-bold leading-none tracking-[-0.04em] tabular-nums">{Math.round(angka)}</span>
                  <span className="mt-1 font-mono text-[12px]" style={{ color: "var(--tx3)" }}>/ 100</span>
                </>
              )}
            </div>
          </div>
          {ada && (
            <span className="-mt-1 rounded-full px-3 py-0.5 text-[12px] font-semibold" style={{ background: warna, color: status === "sehat" ? INK : "#ffffff" }}>
              {t(`pulse.${status}`)}
            </span>
          )}
          {meta && (
            <span className="mt-2 flex items-center gap-1.5 text-[12px]" style={{ color: "var(--tx2)" }}>
              <span className="h-1.5 w-1.5 rounded-full" style={{ background: segar ? WARNA.sehat : "#f59e0b", boxShadow: `0 0 6px ${segar ? WARNA.sehat : "#f59e0b"}99` }} />
              {segar ? t("pulse.segar") : t("pulse.terlambat")}
            </span>
          )}
          {/* terakhir diperbarui dan tren, di bawah skor supaya grafik denyut lebih luas */}
          <div className="mt-4 flex w-full flex-col gap-3 border-t pt-3 text-center" style={{ borderColor: "var(--bd)" }}>
          <div>
            <div className="text-[12px]" style={{ color: "var(--tx3)" }}>{t("pulse.terakhir")}</div>
            <div className="mt-1 font-mono text-[13px] font-semibold tabular-nums">{meta?.waktu ? waktuLengkap(new Date(meta.waktu), locale) : "-"}</div>
          </div>
          <div>
            <div className="text-[12px]" style={{ color: "var(--tx3)" }}>{t("pulse.tren")}</div>
            {tren && arahTren ? (
              <div className="mt-1 flex items-center justify-center gap-1 font-mono text-[15px] font-bold tabular-nums" style={{ color: arahTren === "naik" ? "var(--good)" : arahTren === "turun" ? "var(--bad)" : "var(--tx2)" }}>
                {arahTren === "naik" ? <ArrowUpRight className="h-4 w-4" aria-hidden="true" /> : arahTren === "turun" ? <ArrowDownRight className="h-4 w-4" aria-hidden="true" /> : <Minus className="h-4 w-4" aria-hidden="true" />}
                {(tren.nilai > 0 ? "+" : "") + nf1(tren.nilai)}
              </div>
            ) : (
              <div className="mt-1 text-[12px] leading-snug" style={{ color: "var(--tx3)" }}>{t("pulse.trenKosong")}</div>
            )}
          </div>
          </div>
        </div>

        {/* grafik denyut dan keterangan */}
        <div className="flex min-w-[220px] flex-1 flex-col gap-3 sm:border-l sm:pl-5" style={{ borderColor: "var(--bd)" }}>
          {titik.length >= 2 ? (
            <Denyut titik={titik} warna={warna} locale={locale} nf={nf1} label={t("pulse.grafikAria")} tMentah={t("pulse.mentah")} tHalus={t("pulse.halus")} batas={skor ? [{ nilai: skor.batas_sehat, label: t("pulse.batasSehat", { n: angkaBatas(skor.batas_sehat) }) }, { nilai: skor.batas_waspada, label: t("pulse.batasWaspada", { n: angkaBatas(skor.batas_waspada) }) }] : undefined} />
          ) : (
            <div className="grid min-h-[150px] flex-1 place-items-center px-4 text-center text-[13px]" style={{ color: "var(--tx3)" }}>
              {ada ? (galat ? pesanGalat : t("pulse.memuat") + ` (titik: ${titik.length}, respons terakhir: ${diterima ?? "-"})`) : keterangan}
            </div>
          )}
          <div
            className="flex items-center gap-2 rounded-[10px] px-3 py-2 text-[12.5px] font-medium"
            style={{ background: ada ? (status === "kritis" ? warna : `${warna}1a`) : "var(--hv)", color: ada ? (status === "kritis" ? "#fff" : TEKS[status]) : "var(--tx2)" }}
          >
            {ada ? <IkonStatus className="h-4 w-4 shrink-0" aria-hidden="true" /> : <Info className="h-4 w-4 shrink-0" aria-hidden="true" />}
            <span className="min-w-0">{keterangan}</span>
          </div>
          {prediksi && (
            <div
              className="-mt-1 flex items-center gap-2 rounded-[10px] px-3 py-2 text-[12.5px]"
              style={{ background: "var(--hv)", color: "var(--tx2)" }}
              title={t("kpi.skorTip")}
            >
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: WARNA_PRED[kondPred] }} />
              <span className="min-w-0">
                <span className="font-semibold" style={{ color: "var(--tx)" }}>{t("pulse.prediksi")}:</span>{" "}
                {adaPred ? (
                  <>
                    <span className="font-semibold" style={{ color: TEKS_PRED[kondPred] }}>{namaKondPred}</span>
                    {rincianPred.length > 0 && <span className="font-mono tabular-nums">{" · " + rincianPred.join(" · ")}</span>}
                  </>
                ) : (
                  t("pulse.prediksiBelum")
                )}
              </span>
            </div>
          )}
        </div>

      </div>
    </GlowShell>
  )
}