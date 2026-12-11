import { useEffect, useMemo, useRef, useState } from "react"

import { LIME, useMounted, useReducedMotion } from "@/components/ui/bento"
import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, ambilIklimRuangan, type IklimRuangan, type SinyalRuangan } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"

/**
 * Isi kotak "Suhu ruangan", versi tenang: angka besar sebagai pusat, sparkline tipis tanpa sumbu di atas pita normal yang samar,
 * ringkasan rentang 24 jam sebagai teks, dan kelembapan cukup satu baris angka.
 * Sengaja tanpa area gradasi, pola bergaris, atau deretan batang (itu bahasa visual kotak Health Index dan Stabilitas model),
 * dan hanya memakai warna saat keluar pita normal, supaya kotak ini tidak menambah keramaian halaman.
 * Datanya milik mesin terpilih (sinyal room_temp_c dan room_humidity_pct). Dibungkus <Kotak> oleh halaman Manajemen Mesin.
 */

const W = 240
const H = 64
const AMBER = "#f59e0b"
const MERAH = "#ef4444"
const TEKS = "#e7ecf5"
const TEKS2 = "rgba(231,236,245,.66)"
const TEKS3 = "rgba(231,236,245,.44)"
const GARIS_NETRAL = "rgba(231,236,245,.72)"
const JEDA_MS = 60_000

type Ada = Extract<SinyalRuangan, { tersedia: true }>

const warnaStatus = (s: Ada["status"]) => (s === "di_luar" ? MERAH : s === "perhatian" ? AMBER : LIME)
const satuan = (u: string | null | undefined, bawaan: string) => (u === "C" ? "°C" : u === "persen" ? "%" : (u ?? bawaan))

function halus(pts: ReadonlyArray<readonly [number, number]>) {
  return pts
    .map(([x, y], i) => {
      if (i === 0) return `M ${x.toFixed(1)} ${y.toFixed(1)}`
      const [px, py] = pts[i - 1]
      const m = (px + x) / 2
      return `C ${m.toFixed(1)} ${py.toFixed(1)}, ${m.toFixed(1)} ${y.toFixed(1)}, ${x.toFixed(1)} ${y.toFixed(1)}`
    })
    .join(" ")
}

/** Tampilan murni dari data (tanpa mengambil data), dipakai SuhuRuangan dan pratinjau. */
export function TampilanSuhu({ data, kunci }: { data: IklimRuangan; kunci?: string | number }) {
  const { t, locale } = useBahasa()
  const mounted = useMounted()
  const reduced = useReducedMotion()
  const [hover, setHover] = useState<number | null>(null)
  const suhu = data.suhu.tersedia ? data.suhu : null
  const lembap = data.kelembapan.tersedia ? data.kelembapan : null

  const geo = useMemo(() => {
    if (!suhu || suhu.deret.length < 2) return null
    const nilai = suhu.deret.map(([, v]) => v)
    let lo = Math.min(...nilai, suhu.normal?.[0] ?? Infinity)
    let hi = Math.max(...nilai, suhu.normal?.[1] ?? -Infinity)
    const pad = Math.max((hi - lo) * 0.12, 0.1)
    lo -= pad
    hi += pad
    const x0 = suhu.deret[0][0]
    const x1 = suhu.deret[suhu.deret.length - 1][0]
    const x = (ms: number) => ((ms - x0) / (x1 - x0 || 1)) * W
    const y = (v: number) => H - 4 - ((v - lo) / (hi - lo || 1)) * (H - 8)
    const pts = suhu.deret.map(([ms, v]) => [x(ms), y(v)] as const)
    return { pts, y, garis: halus(pts) }
  }, [suhu])

  if (!suhu) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.suhu.kosong")}</p>

  const nf = (v: number, d = 1) => v.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })
  const jam = (ms: number) => new Date(ms).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
  const w = warnaStatus(suhu.status)
  const normal = !suhu.status || suhu.status === "normal"
  const labelStatus = suhu.status === "di_luar" ? t("mm.suhu.diLuar") : suhu.status === "perhatian" ? t("mm.suhu.perhatian") : t("mm.suhu.normal")
  const u = satuan(suhu.unit, "°C")
  const titik = hover !== null && suhu.deret[hover] ? suhu.deret[hover] : null
  const idx = titik ? hover! : suhu.deret.length - 1

  const onGerak = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width))
    setHover(Math.round(f * (suhu.deret.length - 1)))
  }

  const lembapNormal = !lembap?.status || lembap.status === "normal"

  return (
    <div className="mt-3 flex min-h-0 flex-1 flex-col">
      <div className="flex items-start justify-between gap-2">
        <p className="font-mono text-[34px] font-semibold leading-none tracking-[-0.03em] tabular-nums" aria-live="polite">
          {nf(titik ? titik[1] : suhu.nilai)}
          <span className="ml-1 text-[15px] font-medium" style={{ color: TEKS2 }}>{u}</span>
        </p>
        {suhu.status && (
          <span className="flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 font-mono text-[10px] font-semibold" style={{ background: `color-mix(in oklch, ${w} 16%, transparent)`, color: w }} role="status">
            <i className="h-1.5 w-1.5 rounded-full" style={{ background: w }} />
            {labelStatus}
          </span>
        )}
      </div>

      {geo && (
        <div
          className="relative mt-3 min-h-[52px] flex-1 touch-pan-y"
          onPointerMove={onGerak}
          onPointerLeave={() => setHover(null)}
          role="img"
          aria-label={`${t("mm.suhu")}: ${nf(suhu.nilai)} ${u}`}
          title={suhu.normal ? t("mm.suhu.rentang", { a: `${nf(suhu.normal[0])}${u}`, b: `${nf(suhu.normal[1])}${u}` }) : undefined}
        >
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden>
            {suhu.normal && <rect x={0} width={W} y={geo.y(suhu.normal[1])} height={Math.max(1, geo.y(suhu.normal[0]) - geo.y(suhu.normal[1]))} rx={3} fill="rgba(255,255,255,.045)" />}
            <path
              key={kunci}
              d={geo.garis}
              fill="none"
              stroke={normal ? GARIS_NETRAL : w}
              strokeWidth={1.75}
              strokeLinecap="round"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
              pathLength={1}
              style={{ strokeDasharray: 1, strokeDashoffset: mounted || reduced ? 0 : 1, transition: reduced ? "none" : "stroke-dashoffset 1100ms cubic-bezier(0.22,1,0.36,1)" }}
            />
          </svg>
          {titik && <span aria-hidden className="pointer-events-none absolute inset-y-0 w-px -translate-x-1/2" style={{ left: `${(geo.pts[idx][0] / W) * 100}%`, background: "rgba(255,255,255,.16)" }} />}
          <span
            aria-hidden
            className="pointer-events-none absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{ left: `${(geo.pts[idx][0] / W) * 100}%`, top: `${(geo.pts[idx][1] / H) * 100}%`, background: w, boxShadow: "0 0 0 2.5px #0f1524" }}
          />
        </div>
      )}

      <p className="mt-2 font-mono text-[11px] tabular-nums" style={{ color: TEKS3 }}>
        {titik ? jam(titik[0]) : t("mm.suhu.ringkas", { n: data.jam, a: nf(suhu.min), b: nf(suhu.maks), u })}
      </p>

      {lembap && (
        <div className="mt-3 flex items-baseline justify-between border-t pt-2.5 text-[12px]" style={{ borderColor: "rgba(255,255,255,.07)" }}>
          <span style={{ color: TEKS2 }}>{t("mm.suhu.kelembapan")}</span>
          <span className="font-mono font-semibold tabular-nums" style={{ color: lembapNormal ? TEKS : warnaStatus(lembap.status) }}>
            {nf(lembap.nilai, 0)}
            {satuan(lembap.unit, "%")}
          </span>
        </div>
      )}
    </div>
  )
}

type Props = { token: string; mesinId: number | null; tipe: string | null; onSesiBerakhir: () => void }

export function SuhuRuangan({ token, mesinId, tipe, onSesiBerakhir }: Props) {
  const { t } = useBahasa()
  const [data, setData] = useState<IklimRuangan | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [gagal, setGagal] = useState(false)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir
  // Suhu ruangan milik jenis mesin, jadi pindah antar mesin sejenis tidak perlu memuat ulang: cukup ganti saat jenisnya berubah.
  const idRef = useRef(mesinId)
  idRef.current = mesinId

  useEffect(() => {
    const id = idRef.current
    if (id === null) return
    let batal = false
    let timer = 0
    setData(null)
    setMemuat(true)
    const ambil = () =>
      ambilIklimRuangan(token, id, 24)
        .then((d) => {
          if (batal) return
          setData(d)
          setGagal(false)
        })
        .catch((e) => {
          if (batal) return
          if (e instanceof GalatApi && e.status === 401) berakhir.current()
          setGagal(true)
        })
        .finally(() => {
          if (batal) return
          setMemuat(false)
          timer = window.setTimeout(ambil, JEDA_MS)
        })
    ambil()
    return () => {
      batal = true
      window.clearTimeout(timer)
    }
  }, [token, tipe])

  if (mesinId === null) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.suhu.kosong")}</p>
  if (memuat && !data) {
    return (
      <div className="mt-3 flex min-h-0 flex-1 flex-col gap-3">
        <Skeleton className="h-9 w-1/2 rounded-xl" />
        <Skeleton className="min-h-[52px] flex-1 rounded-2xl" />
      </div>
    )
  }
  if (gagal && !data) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.suhu.galat")}</p>
  if (!data) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.suhu.kosong")}</p>
  return <TampilanSuhu data={data} kunci={tipe ?? undefined} />
}