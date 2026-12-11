"use client"

/**
 * Pareto Downtime: mesin mana yang paling banyak menyumbang downtime?
 * Bar = total downtime per mesin (terbesar di kiri), garis = persentase kumulatif (sumbu kanan 0 sampai 100%).
 * Bar yang muncul setelah kumulatif melewati batas (80%) diredupkan, jadi "ekor panjang" tetap kelihatan sebagai ekor.
 * Bentuk grafik mengikuti template Pareto Chart; util template (cn, plot, tooltip, legend) diganti fungsi lokal di file ini
 * dan warnanya memakai variabel kartu dashboard (--card, --tx, --bd, --grid), bukan token Tailwind 4 milik template.
 */
import { useEffect, useMemo, useRef, useState } from "react"

import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { PERIODE_HARI, ambilOverviewSemua } from "@/lib/overview-semua"
import type { DataOverview } from "@/lib/api"

const SEGAR_ULANG_MS = 60_000
/** Kumulatif yang menandai "sedikit mesin penyumbang terbesar". */
const BATAS_KUMULATIF = 0.8

const W = 480
const H = 226
const PAD = { top: 12, bottom: 28 }
const KANAN = 34
const BAR = "#6d4aff"
const REDUP = "color-mix(in srgb, #6d4aff 28%, var(--card))"

type Bar = { id: number; kode: string; jam: number; jumlah: number; porsi: number; kumulatif: number; vital: boolean }

/** Langkah sumbu yang rapi (1, 2, 2.5, 5 x 10^n) dengan sekitar `n` garis bantu. */
function skalaRapi(maks: number, n = 4): number[] {
  const m = maks > 0 ? maks : 1
  const kasar = m / n
  const pangkat = Math.pow(10, Math.floor(Math.log10(kasar)))
  const langkah = ([1, 2, 2.5, 5, 10].find((f) => f * pangkat >= kasar) ?? 10) * pangkat
  const atas = Math.ceil(m / langkah) * langkah
  const hasil: number[] = []
  for (let v = 0; v <= atas + langkah / 1000; v += langkah) hasil.push(Math.round(v * 1000) / 1000)
  return hasil
}

function susun(d: DataOverview): Bar[] {
  const daftar = (d.downtime_tercatat?.per_mesin ?? []).filter((m) => Number.isFinite(m.jam) && m.jam > 0).sort((a, b) => b.jam - a.jam)
  const total = daftar.reduce((s, m) => s + m.jam, 0) || 1
  let jalan = 0
  return daftar.map((m) => {
    const sebelum = jalan / total
    jalan += m.jam
    return { id: m.machine_id, kode: m.machine_code, jam: m.jam, jumlah: m.jumlah, porsi: m.jam / total, kumulatif: jalan / total, vital: sebelum < BATAS_KUMULATIF }
  })
}

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Mesin yang dipilih di filter Overview; batangnya diberi garis tepi. */
  machineId?: number
}

export function DowntimePareto({ token, onSesiBerakhir, machineId }: Props) {
  const { t, locale } = useBahasa()
  const [data, setData] = useState<DataOverview | null>(null)
  const [galat, setGalat] = useState<string | null>(null)
  const [aktif, setAktif] = useState<number | null>(null)
  const [tergambar, setTergambar] = useState(false)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  useEffect(() => {
    let batal = false
    const muat = () =>
      ambilOverviewSemua(token)
        .then((d) => {
          if (batal) return
          setData(d)
          setGalat(null)
        })
        .catch((e) => {
          if (batal) return
          if (e instanceof GalatApi && e.status === 401) berakhir.current()
          else setGalat(e instanceof GalatApi ? `${e.status || "tanpa respons"}: ${e.message}` : String(e))
        })
    muat()
    const id = setInterval(muat, SEGAR_ULANG_MS)
    return () => {
      batal = true
      clearInterval(id)
    }
  }, [token])

  useEffect(() => {
    const id = requestAnimationFrame(() => setTergambar(true))
    return () => cancelAnimationFrame(id)
  }, [])

  const bars = useMemo(() => (data ? susun(data) : []), [data])
  const nf = (n: number, d = 1) => new Intl.NumberFormat(locale, { maximumFractionDigits: d }).format(n)
  const jam = (v: number) => `${nf(v)}${t("par.jam")}`
  const persen = (v: number) => `${Math.round(v * 100)}%`

  const ticks = useMemo(() => skalaRapi(bars[0]?.jam ?? 1), [bars])
  const maksSumbu = ticks[ticks.length - 1] || 1
  const kiri = Math.max(34, Math.max(...ticks.map((v) => jam(v).length)) * 6 + 14)
  const plot = { x: kiri, y: PAD.top, w: W - kiri - KANAN, h: H - PAD.top - PAD.bottom }
  const toY = (v: number) => plot.y + plot.h - (v / maksSumbu) * plot.h
  const toPersenY = (v: number) => plot.y + plot.h - v * plot.h
  const band = plot.w / Math.max(1, bars.length)
  const pusat = (i: number) => plot.x + band * (i + 0.5)
  const lebarBar = Math.min(40, band * 0.64)
  const maksHuruf = Math.max(3, Math.floor(band / 5.4))
  const potong = (s: string) => (s.length > maksHuruf ? `${s.slice(0, maksHuruf - 1)}…` : s)

  const jumlahVital = bars.filter((b) => b.vital).length
  const total = bars.reduce((s, b) => s + b.jam, 0)
  const sekarang = aktif === null ? null : bars[aktif] ?? null
  const garis = bars.map((b, i) => `${pusat(i)},${toPersenY(b.kumulatif)}`).join(" ")

  const ujung = (i: number) => (i < 0 ? 0 : i >= bars.length ? bars.length - 1 : i)
  const tombol = (e: React.KeyboardEvent) => {
    if (!bars.length) return
    if (e.key === "ArrowRight") setAktif((a) => ujung((a ?? -1) + 1))
    else if (e.key === "ArrowLeft") setAktif((a) => ujung((a ?? bars.length) - 1))
    else if (e.key === "Home") setAktif(0)
    else if (e.key === "End") setAktif(bars.length - 1)
    else if (e.key === "Escape") setAktif(null)
    else return
    e.preventDefault()
  }

  return (
    <div
      className="flex h-full min-w-0 flex-col overflow-hidden"
      style={{ borderRadius: 16, background: "var(--card)", border: "1px solid var(--bd)", boxShadow: "var(--shadow)", color: "var(--tx)" }}
    >
      <div className="shrink-0 px-5 pt-[18px]">
        <div className="text-[15px] font-semibold tracking-[-0.02em]">{t("par.judul")}</div>
        <div className="mt-0.5 text-[12px]" style={{ color: "var(--tx3)" }}>
          {bars.length > 0
            ? t("par.insight", { k: jumlahVital, n: bars.length, p: Math.round(bars[jumlahVital - 1].kumulatif * 100) })
            : t("par.sub")}
        </div>
      </div>

      <div className="relative min-h-0 flex-1 px-3 pb-1 pt-2">
        {data ? (
          bars.length === 0 ? (
            <div className="grid h-full place-items-center px-6 text-center text-[13px]" style={{ color: "var(--tx3)" }}>
              {data.downtime_tercatat?.per_mesin ? t("par.kosong", { n: PERIODE_HARI }) : t("par.backendLama")}
            </div>
          ) : (
            <>
              <svg
                role="img"
                aria-label={t("par.aria", { k: jumlahVital, n: bars.length, p: persen(BATAS_KUMULATIF) })}
                viewBox={`0 0 ${W} ${H}`}
                className="h-full w-full outline-offset-2"
                tabIndex={0}
                onKeyDown={tombol}
                onBlur={() => setAktif(null)}
                onPointerMove={(e) => {
                  const r = e.currentTarget.getBoundingClientRect()
                  const x = ((e.clientX - r.left) / r.width) * W
                  const i = Math.floor((x - plot.x) / band)
                  setAktif(i >= 0 && i < bars.length ? i : null)
                }}
                onPointerLeave={() => setAktif(null)}
              >
                {ticks.map((v) => (
                  <g key={v}>
                    <line x1={plot.x} x2={plot.x + plot.w} y1={toY(v)} y2={toY(v)} stroke="var(--grid)" strokeWidth={1} />
                    <text x={plot.x - 8} y={toY(v)} textAnchor="end" dominantBaseline="middle" fontSize={10} style={{ fill: "var(--tx3)" }} className="tabular-nums">
                      {jam(v)}
                    </text>
                  </g>
                ))}
                {[0, 0.25, 0.5, 0.75, 1].map((v) => (
                  <text key={`p${v}`} x={plot.x + plot.w + 8} y={toPersenY(v)} dominantBaseline="middle" fontSize={10} style={{ fill: "var(--tx3)" }} className="tabular-nums">
                    {persen(v)}
                  </text>
                ))}

                {bars.map((b, i) => (
                  <g key={b.id} opacity={aktif !== null && aktif !== i ? 0.6 : 1}>
                    {aktif === i && <rect x={plot.x + band * i} y={plot.y} width={band} height={plot.h} style={{ fill: "var(--hv)" }} />}
                    <rect
                      x={pusat(i) - lebarBar / 2}
                      y={toY(b.jam)}
                      width={lebarBar}
                      height={Math.max(0, plot.y + plot.h - toY(b.jam))}
                      rx={3}
                      fill={b.vital ? BAR : REDUP}
                      stroke={machineId !== undefined && b.id === machineId ? "var(--tx)" : "none"}
                      strokeWidth={1.5}
                      style={{
                        transformBox: "fill-box",
                        transformOrigin: "bottom",
                        transform: tergambar ? "scaleY(1)" : "scaleY(0)",
                        transition: "transform .5s cubic-bezier(.2,.8,.2,1)",
                        transitionDelay: tergambar ? `${Math.min(i * 40, 400)}ms` : "0ms",
                      }}
                    />
                    <text x={pusat(i)} y={H - 10} textAnchor="middle" fontSize={10} style={{ fill: aktif === i ? "var(--tx)" : "var(--tx3)" }}>
                      {potong(b.kode)}
                    </text>
                  </g>
                ))}

                <line x1={plot.x} x2={plot.x + plot.w} y1={toPersenY(BATAS_KUMULATIF)} y2={toPersenY(BATAS_KUMULATIF)} stroke="var(--bd2)" strokeWidth={1} strokeDasharray="4 4" />
                <text x={plot.x + plot.w - 4} y={toPersenY(BATAS_KUMULATIF) - 5} textAnchor="end" fontSize={9} fontWeight={700} style={{ fill: "var(--tx2)" }}>
                  {persen(BATAS_KUMULATIF)}
                </text>

                <g style={{ opacity: tergambar ? 1 : 0, transition: "opacity .4s .3s" }}>
                  <polyline points={garis} fill="none" stroke="var(--tx)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                  {bars.map((b, i) => (
                    <circle key={b.id} cx={pusat(i)} cy={toPersenY(b.kumulatif)} r={aktif === i ? 4.5 : 3} strokeWidth={2} style={{ fill: "var(--card)", stroke: "var(--tx)" }} />
                  ))}
                </g>
              </svg>

              {sekarang && (
                <div
                  className="pointer-events-none absolute z-10 w-[150px] rounded-[10px] border p-2.5 text-[12px]"
                  style={{
                    left: `${(pusat(aktif as number) / W) * 100}%`,
                    top: `${(toY(sekarang.jam) / H) * 100}%`,
                    transform: `translate(${pusat(aktif as number) / W > 0.6 ? "-105%" : "5%"}, -50%)`,
                    background: "var(--card)",
                    borderColor: "var(--bd2)",
                    boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)",
                  }}
                >
                  <div className="flex items-center gap-1.5 font-semibold">
                    <span className="h-2 w-2 shrink-0 rounded-[2px]" style={{ background: sekarang.vital ? BAR : REDUP }} />
                    <span className="truncate">{sekarang.kode}</span>
                  </div>
                  <div className="mt-1.5 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
                    <span style={{ color: "var(--tx2)" }}>{t("par.downtime")}</span>
                    <span className="font-mono tabular-nums">{jam(sekarang.jam)}</span>
                    <span style={{ color: "var(--tx2)" }}>{t("par.porsi")}</span>
                    <span className="font-mono tabular-nums">{persen(sekarang.porsi)}</span>
                    <span style={{ color: "var(--tx2)" }}>{t("par.kumulatif")}</span>
                    <span className="font-mono tabular-nums">{persen(sekarang.kumulatif)}</span>
                    <span style={{ color: "var(--tx2)" }}>{t("par.kejadian")}</span>
                    <span className="font-mono tabular-nums">{nf(sekarang.jumlah, 0)}</span>
                  </div>
                </div>
              )}
            </>
          )
        ) : galat ? (
          <div className="p-3 text-sm" style={{ color: "var(--tx3)" }}>
            <p>{t("par.gagal")}</p>
            <p className="mt-1 font-mono text-xs">{galat}</p>
          </div>
        ) : (
          <Skeleton className="h-full rounded-[12px]" />
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 px-5 pb-3 text-[11px]" style={{ color: "var(--tx3)" }}>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-[2px]" style={{ background: BAR }} />
          {t("par.dalam", { p: persen(BATAS_KUMULATIF) })}
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-[2px]" style={{ background: REDUP }} />
          {t("par.luar")}
        </span>
        <span className="flex items-center gap-1">
          <span className="h-0.5 w-3 rounded" style={{ background: "var(--tx)" }} />
          {t("par.kumulatif")}
        </span>
        <span className="ml-auto">{bars.length > 0 ? t("par.total", { n: PERIODE_HARI, jam: jam(total) }) : t("par.periode", { n: PERIODE_HARI })}</span>
      </div>
    </div>
  )
}

export default DowntimePareto