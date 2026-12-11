"use client"

/**
 * Bento: kerangka dan kotak-kotak halaman Ringkasan.
 * Satu aturan desain untuk semuanya: sudut 26px, jarak dalam 20px, judul 13px redup, angka monospasi,
 * satu aksen lime (sehat dan titik fokus) ditambah warna status amber dan merah.
 * Bentuk grafiknya beragam (strip, tumpukan kartu, gauge, bar bersegmen, timeline, daftar), tapi memakai bahasa visual yang sama.
 * Warna dasar (--card, --bd, --tx, ...) datang dari pembungkus RuangKpi (kelas .kd).
 */
import { CalendarClock, Wrench } from "lucide-react"
import { useEffect, useMemo, useState, type ReactNode } from "react"

import { useBahasa } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

export const LIME = "oklch(0.89 0.2 128)"
export const INK = "oklch(0.24 0.06 135)"
const AMBER = "#f59e0b"
const MERAH = "#ef4444"
const ABU = "#64748b"
const EASE = "cubic-bezier(0.22, 1, 0.36, 1)"
const PEGAS = "cubic-bezier(0.34, 1.35, 0.64, 1)"
const HARI_MS = 86_400_000

export type Kondisi = "normal" | "perhatian" | "kritis" | "tidak_tersedia"

/** Warna tiap kondisi mesin. Normal memakai lime (hijau = sehat). */
export const WARNA_KONDISI: Record<Kondisi, string> = { normal: LIME, perhatian: AMBER, kritis: MERAH, tidak_tersedia: ABU }

/* ---------- pembantu ---------- */

export function useReducedMotion() {
  const [r, setR] = useState(false)
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)")
    const u = () => setR(mq.matches)
    u()
    mq.addEventListener("change", u)
    return () => mq.removeEventListener("change", u)
  }, [])
  return r
}

export function useMounted() {
  const [on, setOn] = useState(false)
  useEffect(() => {
    const id = requestAnimationFrame(() => setOn(true))
    return () => cancelAnimationFrame(id)
  }, [])
  return on
}

export function useCountUp(target: number, enabled: boolean, durasi = 1100) {
  const [v, setV] = useState(enabled ? 0 : target)
  useEffect(() => {
    if (!enabled) {
      setV(target)
      return
    }
    let raf = 0
    const t0 = performance.now()
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / durasi)
      setV(target * (1 - Math.pow(1 - p, 4)))
      if (p < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [target, enabled, durasi])
  return v
}

/** Waktu dari backend adalah UTC; yang tanpa zona waktu dianggap UTC. */
function waktuMs(s: string): number {
  const iso = s.replace(" ", "T")
  return Date.parse(/(z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : `${iso}Z`)
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

/* ---------- kerangka ---------- */

/** Pembungkus semua kotak. solid = kotak fokus berlatar lime penuh. */
export function Tile({ judul, aksi, className, solid, children }: { judul?: ReactNode; aksi?: ReactNode; className?: string; solid?: boolean; children: ReactNode }) {
  return (
    <section
      className={cn("relative flex min-w-0 flex-col overflow-hidden rounded-[26px] border p-5", className)}
      style={solid ? { background: LIME, color: INK, borderColor: "transparent" } : { background: "var(--card)", color: "var(--tx)", borderColor: "var(--bd)" }}
    >
      {(judul || aksi) && (
        <header className="mb-4 flex items-center justify-between gap-3">
          {judul && (
            <h3 className="text-[13px] font-medium" style={{ color: solid ? `color-mix(in oklch, ${INK} 75%, transparent)` : "var(--tx2)" }}>
              {judul}
            </h3>
          )}
          {aksi}
        </header>
      )}
      {children}
    </section>
  )
}

function Pills({ value, options, onChange, label }: { value: string; options: { key: string; label: string }[]; onChange: (k: string) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-full border p-0.5" style={{ borderColor: "var(--bd2)" }}>
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          role="radio"
          aria-checked={o.key === value}
          onClick={() => onChange(o.key)}
          className="rounded-full px-2.5 py-1 font-mono text-[11px] font-medium outline-none transition-colors focus-visible:ring-2"
          style={o.key === value ? { background: "var(--tx)", color: "var(--card)" } : { color: "var(--tx3)" }}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

function Kosong({ teks }: { teks: string }) {
  return (
    <p className="my-auto text-center text-[13px]" style={{ color: "var(--tx3)" }}>
      {teks}
    </p>
  )
}

/* ---------- 1. Kondisi armada: angka besar + strip harian ---------- */

export type MetrikHero = {
  key: string
  label: string
  nilai: number | null
  /** Persen (true) atau jumlah. */
  persen: boolean
  deltaText?: string
  tone: "baik" | "buruk" | "netral"
  arah: "up" | "down" | "none"
  tren: { tanggal: string; nilai: number | null }[]
}

function labelTanggal(s: string, locale: string) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s)
  if (!m) return s
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])))
}

export function HeroArmada({ className, judul, normal, total, rinci, metrik, pilihLabel }: { className?: string; judul: string; normal: number | null; total: number | null; rinci?: string; metrik: MetrikHero[]; pilihLabel: string }) {
  const { t, locale } = useBahasa()
  const reduced = useReducedMotion()
  const mounted = useMounted()
  const [pilih, setPilih] = useState(metrik[0]?.key ?? "")
  const [hover, setHover] = useState<number | null>(null)
  const aktif = metrik.find((m) => m.key === pilih) ?? metrik[0]
  const angka = useCountUp(normal ?? 0, !reduced)
  const nf = (n: number, d = 0) => n.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })

  const nilai = aktif ? aktif.tren.map((p) => p.nilai) : []
  const ada = nilai.filter((v): v is number => v !== null)
  const mn = ada.length ? Math.min(...ada) : 0
  const mx = ada.length ? Math.max(...ada) : 1
  const warnaDelta = aktif?.tone === "baik" ? LIME : aktif?.tone === "buruk" ? MERAH : "var(--tx3)"

  return (
    <Tile
      className={className}
      judul={judul}
      aksi={metrik.length > 1 ? <Pills label={pilihLabel} value={aktif?.key ?? ""} options={metrik.map((m) => ({ key: m.key, label: m.label }))} onChange={setPilih} /> : undefined}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <p className="font-mono text-[44px] font-semibold leading-none tracking-[-0.04em] tabular-nums">
            {normal === null ? "N/A" : nf(Math.round(angka))}
            {normal !== null && total !== null && (
              <span className="text-[22px]" style={{ color: "var(--tx3)" }}>
                {" "}
                / {nf(total)}
              </span>
            )}
          </p>
          <p className="mt-1.5 text-[13px]" style={{ color: "var(--tx2)" }}>
            {t("bn.mesinNormal")}
          </p>
          {rinci && (
            <p className="mt-0.5 text-[12px]" style={{ color: "var(--tx3)" }}>
              {rinci}
            </p>
          )}
        </div>
        {aktif && (
          <div className="text-right">
            <p className="text-[12px]" style={{ color: "var(--tx2)" }}>
              {aktif.label}
            </p>
            <p className="font-mono text-[28px] font-semibold leading-tight tabular-nums">{aktif.nilai === null ? "N/A" : `${nf(aktif.nilai, aktif.persen ? 1 : 0)}${aktif.persen ? "%" : ""}`}</p>
            {aktif.deltaText && (
              <p className="font-mono text-[12px] tabular-nums" style={{ color: warnaDelta }}>
                {aktif.arah === "up" ? "▲ " : aktif.arah === "down" ? "▼ " : ""}
                {aktif.deltaText}
              </p>
            )}
          </div>
        )}
      </div>

      <div className="mt-5 flex flex-1 flex-col justify-end">
        {ada.length ? (
          <>
            <div className="flex items-end gap-[3px]" style={{ height: 64 }} onPointerLeave={() => setHover(null)}>
              {nilai.map((v, i) => {
                const h = v === null ? 6 : 18 + ((v - mn) / (mx - mn || 1)) * 82
                return (
                  <button
                    key={i}
                    type="button"
                    onPointerEnter={() => setHover(i)}
                    onFocus={() => setHover(i)}
                    onBlur={() => setHover(null)}
                    aria-label={`${labelTanggal(aktif.tren[i].tanggal, locale)}: ${v === null ? "N/A" : nf(v, aktif.persen ? 1 : 0)}`}
                    className="flex-1 rounded-[4px] outline-none focus-visible:ring-2"
                    style={{
                      height: mounted ? `${h}%` : "6%",
                      background: LIME,
                      opacity: v === null ? 0.12 : hover === null ? 0.45 + ((v - mn) / (mx - mn || 1)) * 0.55 : hover === i ? 1 : 0.22,
                      transition: reduced ? "none" : `height 900ms ${EASE} ${i * 14}ms, opacity 200ms ease`,
                    }}
                  />
                )
              })}
            </div>
            <div className="mt-2 flex items-center justify-between font-mono text-[11px]" style={{ color: "var(--tx3)" }}>
              <span>{labelTanggal(aktif.tren[0].tanggal, locale)}</span>
              <span aria-live="polite" style={{ color: "var(--tx)" }}>
                {hover !== null ? `${labelTanggal(aktif.tren[hover].tanggal, locale)} · ${nilai[hover] === null ? "N/A" : nf(nilai[hover] as number, aktif.persen ? 1 : 0) + (aktif.persen ? "%" : "")}` : t("bn.harian")}
              </span>
              <span>{t("bn.hariIni")}</span>
            </div>
          </>
        ) : (
          <Kosong teks={t("kpi.belumAda")} />
        )}
      </div>
    </Tile>
  )
}

/* ---------- 2. Mesin: tumpukan kartu, klik untuk membawa ke depan ---------- */

export type KartuMesin = { kode: string; kondisi: Kondisi; skor: number | null; rulHari: number | null; risiko: string | null; peringatan: number }

const URUT_PARAH: Record<Kondisi, number> = { tidak_tersedia: 0, normal: 1, perhatian: 2, kritis: 3 }
export const WAJAH: Record<Kondisi, { latar: string; tinta: string }> = {
  normal: { latar: `linear-gradient(135deg, ${LIME}, oklch(0.74 0.17 165))`, tinta: INK },
  perhatian: { latar: "linear-gradient(135deg, #fbbf24, #f97316)", tinta: "#3b1d00" },
  kritis: { latar: "linear-gradient(135deg, #f87171, #dc2626)", tinta: "#ffffff" },
  tidak_tersedia: { latar: "linear-gradient(135deg, #94a3b8, #64748b)", tinta: "#0f172a" },
}

export function TumpukanMesin({ className, judul, mesin, kondisiLabel }: { className?: string; judul: string; mesin: KartuMesin[]; kondisiLabel: (k: Kondisi) => string }) {
  const { t, locale } = useBahasa()
  const reduced = useReducedMotion()
  const mounted = useMounted()
  const kunci = mesin.map((m) => m.kode).join("|")
  // urutan belakang ke depan: yang paling parah ada di depan
  const awal = useMemo(() => [...mesin].sort((a, b) => URUT_PARAH[a.kondisi] - URUT_PARAH[b.kondisi]).map((m) => m.kode), [kunci]) // eslint-disable-line react-hooks/exhaustive-deps
  const [urutan, setUrutan] = useState(awal)
  useEffect(() => setUrutan(awal), [awal])

  const KARTU = 92
  const INTIP = 30
  const dalam = Math.max(0, urutan.length - 1)
  const nf = (n: number, d = 0) => n.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })

  return (
    <Tile
      className={className}
      judul={
        <span>
          {judul} <sup className="font-mono text-[10px]">{mesin.length}</sup>
        </span>
      }
    >
      {mesin.length === 0 ? (
        <Kosong teks={t("kpi.belumAda")} />
      ) : (
        <div className="relative mt-auto" style={{ height: dalam * INTIP + KARTU }}>
          {urutan.map((kode, pos) => {
            const m = mesin.find((x) => x.kode === kode)
            if (!m) return null
            const dariDepan = urutan.length - 1 - pos
            const depan = dariDepan === 0
            const wajah = WAJAH[m.kondisi]
            return (
              <button
                key={kode}
                type="button"
                onClick={() => !depan && setUrutan((o) => [...o.filter((x) => x !== kode), kode])}
                aria-pressed={depan}
                aria-label={t("bn.bawaDepan", { mesin: kode })}
                className="absolute inset-x-0 block rounded-[16px] px-3.5 pb-3 pt-2 text-left outline-none focus-visible:ring-2"
                style={{
                  top: mounted ? (dalam - dariDepan) * INTIP : 24,
                  height: KARTU,
                  zIndex: pos + 1,
                  transform: `scale(${1 - dariDepan * 0.045})`,
                  transformOrigin: "top center",
                  opacity: mounted ? 1 : 0,
                  background: wajah.latar,
                  color: wajah.tinta,
                  cursor: depan ? "default" : "pointer",
                  boxShadow: "0 -8px 22px -12px rgba(0,0,0,.7), inset 0 1px 0 rgba(255,255,255,.35)",
                  transition: reduced ? "none" : `top 600ms ${PEGAS}, transform 600ms ${PEGAS}, opacity 500ms ease ${pos * 80}ms`,
                }}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate text-[13px] font-bold tracking-tight">{kode}</span>
                  <span className="shrink-0 font-mono text-[12px] font-semibold tabular-nums">{m.skor === null ? "N/A" : nf(m.skor, 1)}</span>
                </span>
                <span className="mt-3 flex items-end justify-between gap-2 text-[11px] font-medium">
                  <span>{kondisiLabel(m.kondisi)}</span>
                  <span className="font-mono tabular-nums">{m.rulHari === null ? t("bn.rulKosong") : t("kpi.hariN", { n: nf(m.rulHari, 1) })}</span>
                </span>
              </button>
            )
          })}
        </div>
      )}
    </Tile>
  )
}

/* ---------- 3. Sisa umur: gauge setengah lingkaran ---------- */

/** Skala penuh gauge, dalam hari. */
const SKALA_RUL = 30

export function GaugeRul({ className, judul, rulHari, kode, risiko, onJadwalkan }: { className?: string; judul: string; rulHari: number | null; kode?: string; risiko?: string; onJadwalkan?: () => void }) {
  const { t, locale } = useBahasa()
  const R = 62
  const panjang = Math.PI * R
  const p = rulHari === null ? 0 : clamp(rulHari / SKALA_RUL, 0, 1)
  const warna = rulHari === null ? ABU : rulHari < 7 ? MERAH : rulHari < 14 ? AMBER : LIME
  const sudut = -90 + p * 180
  const mounted = useMounted()

  return (
    <Tile className={className} judul={judul}>
      {rulHari === null ? (
        <Kosong teks={t("bn.rulBelumAda")} />
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center">
          <svg viewBox="0 0 150 86" className="w-full max-w-[210px]" aria-hidden="true">
            <path d="M 13 78 A 62 62 0 0 1 137 78" fill="none" strokeWidth="10" strokeLinecap="round" style={{ stroke: "var(--hv)" }} />
            <path
              d="M 13 78 A 62 62 0 0 1 137 78"
              fill="none"
              strokeWidth="10"
              strokeLinecap="round"
              strokeDasharray={panjang}
              style={{ stroke: warna, strokeDashoffset: panjang * (1 - (mounted ? p : 0)), transition: `stroke-dashoffset 900ms ${EASE}` }}
            />
            <g style={{ transform: `rotate(${mounted ? sudut : -90}deg)`, transformOrigin: "75px 78px", transition: `transform 900ms ${EASE}` }}>
              <line x1="75" y1="78" x2="75" y2="30" strokeWidth="2.5" strokeLinecap="round" style={{ stroke: "var(--tx)" }} />
            </g>
            <circle cx="75" cy="78" r="5" style={{ fill: "var(--tx)" }} />
          </svg>
          <p className="mt-2 font-mono text-[26px] font-semibold leading-none tabular-nums">
            {rulHari.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} <span className="text-sm" style={{ color: "var(--tx3)" }}>{t("bn.hari")}</span>
          </p>
          <p className="mt-1.5 text-center font-mono text-[11px]" style={{ color: "var(--tx3)" }}>
            {[kode, risiko].filter(Boolean).join(" · ")}
          </p>
        </div>
      )}
      {onJadwalkan && rulHari !== null && rulHari < 14 && (
        <button type="button" onClick={onJadwalkan} className="mt-3 self-center rounded-full px-4 py-1.5 text-[12px] font-semibold" style={{ background: LIME, color: INK }}>
          {t("bn.jadwalkan")}
        </button>
      )}
    </Tile>
  )
}

/* ---------- 4. Komposisi kondisi: bar bersegmen ---------- */

export type SegmenBar = { label: string; value: number; kondisi: Kondisi }

export function KomposisiKondisi({ className, judul, segmen }: { className?: string; judul: string; segmen: SegmenBar[] }) {
  const { t, locale } = useBahasa()
  const mounted = useMounted()
  const [hover, setHover] = useState<number | null>(null)
  const ada = segmen.filter((s) => s.value > 0)
  const total = ada.reduce((a, s) => a + s.value, 0)

  return (
    <Tile className={className} judul={judul}>
      {total === 0 ? (
        <Kosong teks={t("kpi.belumAda")} />
      ) : (
        <>
          <div className="flex h-9 gap-1" onPointerLeave={() => setHover(null)}>
            {ada.map((s, i) => (
              <span
                key={s.kondisi}
                onPointerEnter={() => setHover(i)}
                className="rounded-[8px]"
                style={{
                  flexBasis: mounted ? `${(s.value / total) * 100}%` : `${100 / ada.length}%`,
                  background: WARNA_KONDISI[s.kondisi],
                  opacity: hover === null || hover === i ? 1 : 0.3,
                  transition: `flex-basis 1000ms ${EASE} ${200 + i * 60}ms, opacity 200ms ease`,
                }}
                aria-hidden="true"
              />
            ))}
          </div>
          <ul className="mt-4 flex flex-col gap-2">
            {ada.map((s, i) => (
              <li key={s.kondisi} className="flex items-center justify-between gap-2 text-[12px]" onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
                <span className="flex min-w-0 items-center gap-2">
                  <span className="size-2 shrink-0 rounded-full" style={{ background: WARNA_KONDISI[s.kondisi] }} aria-hidden="true" />
                  <span className="truncate">{s.label}</span>
                </span>
                <span className="shrink-0 font-mono tabular-nums" style={{ color: "var(--tx2)" }}>
                  {s.value} · {((s.value / total) * 100).toLocaleString(locale, { maximumFractionDigits: 0 })}%
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Tile>
  )
}

/* ---------- OEE ---------- */

export function KartuOee({ className, data }: { className?: string; data?: { oee: number; availability: number; performance: number; quality: number } | null }) {
  const { t, locale } = useBahasa()
  const f = (n: number) => `${n.toLocaleString(locale, { maximumFractionDigits: 1 })}%`
  return (
    <Tile className={className} judul="OEE">
      {!data ? (
        <Kosong teks={t("kpi.belumAda")} />
      ) : (
        <>
          <p className="text-[40px] font-semibold leading-none tabular-nums">{f(data.oee)}</p>
          <ul className="mt-4 flex flex-col gap-2">
            {([["Availability", data.availability], ["Performance", data.performance], ["Quality", data.quality]] as const).map(([label, nilai]) => (
              <li key={label} className="text-[12px]">
                <div className="flex justify-between gap-2">
                  <span>{label}</span>
                  <span className="tabular-nums" style={{ color: "var(--tx2)" }}>{f(nilai)}</span>
                </div>
                <div className="mt-1 h-1 rounded-full" style={{ background: "var(--bd2)" }}>
                  <div className="h-1 rounded-full" style={{ width: `${nilai}%`, background: WARNA_KONDISI.normal }} />
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </Tile>
  )
}

/* ---------- 5. Beban kerja: tiga angka yang menuntut perhatian ---------- */

export type BarisBeban = { label: string; nilai: string; caption: string; warna: string }

export function BebanKerja({ className, judul, baris }: { className?: string; judul: string; baris: BarisBeban[] }) {
  return (
    <Tile className={className} judul={judul}>
      <ul className="flex flex-1 flex-col justify-between gap-3">
        {baris.map((b) => (
          <li key={b.label} className="flex items-center gap-3">
            <span className="h-8 w-1 shrink-0 rounded-full" style={{ background: b.warna }} aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13px] font-medium">{b.label}</p>
              <p className="truncate text-[11px]" style={{ color: "var(--tx3)" }}>
                {b.caption}
              </p>
            </div>
            <p className="font-mono text-[22px] font-semibold tabular-nums">{b.nilai}</p>
          </li>
        ))}
      </ul>
    </Tile>
  )
}

/* ---------- 6. Downtime: timeline status per mesin, 7 hari ---------- */

export type SegmenDowntime = { machine_code: string; mulai: string; selesai: string | null }
const HARI_TIMELINE = 7

export function DowntimeTimeline({
  className,
  judul,
  kodeMesin,
  segmen,
  total30,
}: {
  className?: string
  judul: string
  kodeMesin: string[]
  segmen: SegmenDowntime[] | undefined
  total30?: { jam: number; jumlah: number }
}) {
  const { t, locale } = useBahasa()
  const [info, setInfo] = useState<string | null>(null)
  const nf = (n: number, d = 0) => n.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })

  const hitung = useMemo(() => {
    const sekarang = Date.now()
    const awal = sekarang - HARI_TIMELINE * HARI_MS
    const rentang = sekarang - awal
    const potong = (segmen ?? [])
      .map((s) => {
        const a = Math.max(waktuMs(s.mulai), awal)
        const b = Math.min(s.selesai ? waktuMs(s.selesai) : sekarang, sekarang)
        return { kode: s.machine_code, a, b, jalan: s.selesai === null }
      })
      .filter((s) => Number.isFinite(s.a) && Number.isFinite(s.b) && s.b > s.a)
    const kode = Array.from(new Set([...kodeMesin, ...potong.map((p) => p.kode)]))
    const jam = (k: string) => potong.filter((p) => p.kode === k).reduce((acc, p) => acc + (p.b - p.a) / 3_600_000, 0)
    return { sekarang, awal, rentang, potong, kode, jam, total: potong.reduce((acc, p) => acc + (p.b - p.a) / 3_600_000, 0), berjalan: potong.filter((p) => p.jalan).length }
  }, [segmen, kodeMesin])

  const wkt = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  const hari = new Intl.DateTimeFormat(locale, { weekday: "short" })
  const sumbu = Array.from({ length: HARI_TIMELINE }, (_, i) => (i === HARI_TIMELINE - 1 ? t("bn.hariIni") : hari.format(new Date(hitung.awal + i * HARI_MS))))

  return (
    <Tile className={className} judul={judul}>
      {segmen === undefined ? (
        <Kosong teks={t("bn.dtBackendLama")} />
      ) : (
        <>
          <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-1">
            <p className="font-mono text-[32px] font-semibold leading-none tracking-[-0.03em] tabular-nums">
              {nf(hitung.total, 1)} <span className="text-[14px]" style={{ color: "var(--tx3)" }}>{t("bn.jam")}</span>
            </p>
            <p className="text-[12px]" style={{ color: "var(--tx3)" }}>
              {t("bn.dtSub", { k: hitung.potong.length, b: hitung.berjalan })}
              {total30 ? ` · ${t("bn.dt30", { jam: nf(total30.jam, 1) })}` : ""}
            </p>
          </div>

          <div className="mt-5 flex flex-1 flex-col justify-center gap-2.5" onPointerLeave={() => setInfo(null)}>
            {hitung.kode.map((k) => (
              <div key={k} className="flex items-center gap-3">
                <span className="w-[76px] shrink-0 truncate font-mono text-[11px]" style={{ color: "var(--tx2)" }}>
                  {k}
                </span>
                <div className="relative h-3 flex-1 rounded-full" style={{ background: "var(--hv)" }}>
                  {hitung.potong
                    .filter((p) => p.kode === k)
                    .map((p, i) => (
                      <span
                        key={i}
                        onPointerEnter={() => setInfo(`${k} · ${wkt.format(p.a)} → ${p.jalan ? t("bn.dtBerjalan") : wkt.format(p.b)}`)}
                        className={cn("absolute inset-y-0 rounded-full", p.jalan && "animate-pulse motion-reduce:animate-none")}
                        style={{ left: `${((p.a - hitung.awal) / hitung.rentang) * 100}%`, width: `${Math.max(1.2, ((p.b - p.a) / hitung.rentang) * 100)}%`, background: MERAH }}
                      />
                    ))}
                </div>
                <span className="w-12 shrink-0 text-right font-mono text-[11px] tabular-nums" style={{ color: "var(--tx3)" }}>
                  {nf(hitung.jam(k), 1)} {t("bn.jamSingkat")}
                </span>
              </div>
            ))}
          </div>

          <div className="mt-3 flex items-center gap-3">
            <span className="w-[76px] shrink-0" />
            <div className="flex flex-1 justify-between font-mono text-[10px]" style={{ color: "var(--tx3)" }} aria-hidden="true">
              {sumbu.map((s, i) => (
                <span key={i}>{s}</span>
              ))}
            </div>
            <span className="w-12 shrink-0" />
          </div>
          <p className="mt-2 min-h-[16px] text-center font-mono text-[11px]" aria-live="polite" style={{ color: info ? "var(--tx)" : "var(--tx3)" }}>
            {info ?? (hitung.potong.length === 0 ? t("bn.dtKosong") : t("bn.dtPetunjuk"))}
          </p>
        </>
      )}
    </Tile>
  )
}

/* ---------- 7. Perawatan mendatang: daftar jadwal ---------- */

export type JadwalRawat = { maintenance_id: number; machine_code: string; maintenance_type: string; scheduled_at: string | null }

export function JadwalPerawatan({ className, judul, jadwal, terlambat }: { className?: string; judul: string; jadwal: JadwalRawat[] | undefined; terlambat: number | null }) {
  const { t, locale } = useBahasa()
  const mounted = useMounted()
  const wkt = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  const daftar = (jadwal ?? []).slice(0, 4)

  return (
    <Tile
      className={className}
      judul={judul}
      aksi={
        terlambat ? (
          <span className="rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold" style={{ background: "color-mix(in oklch, #ef4444 18%, transparent)", color: MERAH }}>
            {t("bn.terlambatN", { n: terlambat })}
          </span>
        ) : undefined
      }
    >
      {daftar.length === 0 ? (
        <Kosong teks={t("bn.jadwalKosong")} />
      ) : (
        <ul className="-mx-2 -my-1">
          {daftar.map((j, i) => {
            const ms = j.scheduled_at ? waktuMs(j.scheduled_at) : NaN
            const sisa = Number.isFinite(ms) ? Math.floor((ms - Date.now()) / HARI_MS) : null
            return (
              <li
                key={j.maintenance_id}
                className="flex items-center gap-3 rounded-2xl px-2 py-2 transition-colors hover:bg-[var(--hv)]"
                style={{ opacity: mounted ? 1 : 0, transform: mounted ? "none" : "translateY(6px)", transition: `opacity 500ms ease ${200 + i * 70}ms, transform 500ms ${EASE} ${200 + i * 70}ms` }}
              >
                <span className="grid size-9 shrink-0 place-items-center rounded-xl" style={{ background: "var(--hv)" }}>
                  <Wrench className="h-4 w-4" aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[13px] font-medium">{j.maintenance_type}</p>
                  <p className="truncate font-mono text-[11px]" style={{ color: "var(--tx3)" }}>
                    {j.machine_code}
                    {Number.isFinite(ms) ? ` · ${wkt.format(ms)}` : ""}
                  </p>
                </div>
                {sisa !== null && (
                  <p className="flex shrink-0 items-center gap-1 font-mono text-[11px] font-semibold" style={{ color: sisa <= 0 ? LIME : "var(--tx2)" }}>
                    <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
                    {sisa <= 0 ? t("bn.hariIni") : t("bn.hariLagi", { n: sisa })}
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </Tile>
  )
}