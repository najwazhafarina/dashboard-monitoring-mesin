import { useEffect, useId, useMemo, useRef, useState } from "react"

import { LIME, useMounted, useReducedMotion } from "@/components/ui/bento"
import { PilihMesin, type OpsiMesin } from "@/components/ui/pilih-mesin"
import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, ambilProyeksiHealth, type MesinLengkap, type ProyeksiHealth, type ProyeksiMesin } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"

/**
 * Tren Health Index: riwayat (garis solid) dan proyeksi (garis putus-putus dengan pita 80%) untuk SATU mesin.
 * Hanya mesin terpilih yang digambar supaya grafik tidak padat; mesin dipilih lewat dropdown di kiri atas.
 * Isi dropdown menampilkan skor terakhir dan warna status tiap mesin, jadi perbandingan cepat tetap ada tanpa garis tambahan.
 */

const W = 640
const H = 220
const EASE = "cubic-bezier(0.22, 1, 0.36, 1)"
const TEKS = "#e7ecf5"
const TEKS2 = "rgba(231,236,245,.66)"
const TEKS3 = "rgba(231,236,245,.44)"
const AMBER = "#f59e0b"
const MERAH = "#ef4444"
const RENTANG = [
  { hari: 7, ke: 3, kunci: "mm.hf.7" },
  { hari: 30, ke: 7, kunci: "mm.hf.30" },
  { hari: 90, ke: 14, kunci: "mm.hf.90" },
] as const

type Titik = { ms: number; nilai: number; bawah?: number; atas?: number; proyeksi: boolean }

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

/** Titik riwayat lalu proyeksi satu mesin; proyeksi disambung dari titik riwayat terakhir supaya garisnya tidak putus. */
function gabung(m: ProyeksiMesin): { riwayat: Titik[]; proyeksi: Titik[] } {
  const riwayat: Titik[] = m.riwayat.map(([ms, nilai]) => ({ ms, nilai, proyeksi: false }))
  const proyeksi: Titik[] = m.proyeksi.map(([ms, nilai, bawah, atas]) => ({ ms, nilai, bawah, atas, proyeksi: true }))
  return { riwayat, proyeksi }
}

function PilRentang({ nilai, onUbah, label }: { nilai: number; onUbah: (h: number) => void; label: string }) {
  const { t } = useBahasa()
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex shrink-0 rounded-full p-0.5" style={{ border: "1px solid rgba(255,255,255,.12)" }}>
      {RENTANG.map((r) => {
        const aktif = r.hari === nilai
        return (
          <button
            key={r.hari}
            type="button"
            role="radio"
            aria-checked={aktif}
            onClick={() => onUbah(r.hari)}
            className="rounded-full px-2.5 py-1 font-mono text-[11px] font-medium outline-none transition-colors focus-visible:ring-2"
            style={aktif ? { background: TEKS, color: "#0f1524" } : { color: TEKS2 }}
          >
            {t(r.kunci)}
          </button>
        )
      })}
    </div>
  )
}

type Props = {
  token: string
  mesin: MesinLengkap[]
  /** ID mesin yang ditampilkan (hasil pencarian dan filter di halaman); kosong = semua. */
  tampilkan?: number[]
  pilihId: number | null
  onPilih: (id: number) => void
  onSesiBerakhir: () => void
}

export function HealthForecast({ token, mesin, tampilkan, pilihId, onPilih, onSesiBerakhir }: Props) {
  const { t, locale } = useBahasa()
  const uid = useId().replace(/:/g, "")
  const mounted = useMounted()
  const reduced = useReducedMotion()
  const [hari, setHari] = useState<number>(30)
  const [data, setData] = useState<ProyeksiHealth | null>(null)
  const [memuat, setMemuat] = useState(true)
  const [gagal, setGagal] = useState(false)
  const [hover, setHover] = useState<number | null>(null)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  useEffect(() => {
    let batal = false
    setMemuat(true)
    const ke = RENTANG.find((r) => r.hari === hari)?.ke ?? 7
    ambilProyeksiHealth(token, hari, ke)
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
      .finally(() => !batal && setMemuat(false))
    return () => {
      batal = true
    }
  }, [token, hari])

  const kunciTampil = tampilkan?.join(",")
  const daftar = useMemo(() => (data?.mesin ?? []).filter((m) => !tampilkan || tampilkan.includes(m.machine_id)), [data, kunciTampil]) // eslint-disable-line react-hooks/exhaustive-deps
  const aktif = daftar.find((m) => m.machine_id === pilihId) ?? daftar[0]

  const seri = useMemo(() => daftar.map((m) => ({ m, ...gabung(m) })), [daftar])
  const adaTitik = seri.some((s) => s.riwayat.length > 0)

  // domain sumbu dihitung dari mesin terpilih saja (bila mesin itu belum punya titik, dari semua mesin supaya sumbu tetap ada).
  // Batas Waspada selalu ikut terlihat, supaya mesin yang sehat tidak tampak "jatuh" hanya karena sumbunya diperbesar.
  const dom = useMemo(() => {
    const sumber = seri.filter((s) => s.m.machine_id === aktif?.machine_id && s.riwayat.length + s.proyeksi.length > 0)
    let x0 = Infinity
    let x1 = -Infinity
    let lo = Infinity
    let hi = -Infinity
    for (const s of sumber.length ? sumber : seri) {
      for (const p of [...s.riwayat, ...s.proyeksi]) {
        x0 = Math.min(x0, p.ms)
        x1 = Math.max(x1, p.ms)
        lo = Math.min(lo, p.bawah ?? p.nilai)
        hi = Math.max(hi, p.atas ?? p.nilai)
      }
    }
    if (!Number.isFinite(x0)) return null
    if (data) lo = Math.min(lo, data.batas.waspada - 5)
    lo = Math.max(0, Math.floor((lo - 4) / 5) * 5)
    hi = Math.min(100, Math.ceil((hi + 2) / 5) * 5)
    if (hi - lo < 20) lo = Math.max(0, hi - 20)
    return { x0, x1: x1 === x0 ? x0 + 1 : x1, lo, hi }
  }, [seri, aktif?.machine_id, data])

  if (memuat && !data) {
    return (
      <div className="mt-3 flex min-h-0 flex-1 flex-col gap-3">
        <Skeleton className="h-9 w-2/3 rounded-xl" />
        <Skeleton className="min-h-[180px] flex-1 rounded-2xl" />
      </div>
    )
  }
  if (gagal && !data) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.hf.galat")}</p>
  if (data && tampilkan && !daftar.length) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.kosong")}</p>
  if (!data || !dom || !adaTitik || !aktif) return <p className="m-auto text-center text-[13px]" style={{ color: TEKS3 }}>{t("mm.hf.kosong")}</p>

  const x = (ms: number) => ((ms - dom.x0) / (dom.x1 - dom.x0)) * W
  const y = (v: number) => H - 14 - ((v - dom.lo) / (dom.hi - dom.lo || 1)) * (H - 30)
  const jalur = (ts: Titik[]) => halus(ts.map((p) => [x(p.ms), y(p.nilai)] as const))
  const nf = (v: number, d = 0) => v.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })

  const sAktif = seri.find((s) => s.m.machine_id === aktif.machine_id)!
  const ujungRiwayat = sAktif.riwayat[sAktif.riwayat.length - 1]
  const sambung = ujungRiwayat && sAktif.proyeksi.length ? [ujungRiwayat, ...sAktif.proyeksi] : sAktif.proyeksi
  const semua = [...sAktif.riwayat, ...sAktif.proyeksi]
  const xSekarang = data.terbaru_ms !== null ? x(data.terbaru_ms) : null

  // kursor: titik terdekat pada garis mesin terpilih
  const idx = hover ?? Math.max(0, sAktif.riwayat.length - 1)
  const titik = semua[Math.min(idx, semua.length - 1)]
  const pada = (ms: number) => new Date(ms).toLocaleDateString(locale, { day: "numeric", month: "short" })

  const onGerak = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!semua.length) return
    const r = e.currentTarget.getBoundingClientRect()
    const ms = dom.x0 + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (dom.x1 - dom.x0)
    let terbaik = 0
    for (let i = 1; i < semua.length; i++) if (Math.abs(semua[i].ms - ms) < Math.abs(semua[terbaik].ms - ms)) terbaik = i
    setHover(terbaik)
  }

  // pil arah: dari kemiringan dan perkiraan menuju batas Waspada
  const lereng = aktif.kemiringan_per_hari ?? 0
  const sudahDi = aktif.tersedia && (aktif.terakhir?.nilai ?? 100) < data.batas.waspada
  let pil: { teks: string; warna: string } | null = null
  if (aktif.tersedia) {
    if (sudahDi) pil = { teks: t("mm.hf.sudahDi"), warna: MERAH }
    else if (aktif.menuju_batas) pil = { teks: t("mm.hf.menuju", { n: nf(aktif.menuju_batas.hari, 1) }), warna: MERAH }
    else if (lereng <= -0.3) pil = { teks: t("mm.hf.turun", { n: nf(Math.abs(lereng), 1) }), warna: AMBER }
    else if (lereng >= 0.3) pil = { teks: t("mm.hf.naik", { n: nf(lereng, 1) }), warna: LIME }
    else pil = { teks: t("mm.hf.stabil"), warna: LIME }
  }

  const warnaStatus = (v: number | null) => (v == null ? "#94a3b8" : v >= data.batas.sehat ? LIME : v >= data.batas.waspada ? AMBER : MERAH)
  const opsi: OpsiMesin[] = daftar.map((m) => {
    const ml = mesin.find((x) => x.machine_id === m.machine_id)
    const nilai = m.terakhir?.nilai ?? ml?.kondisi?.health_index ?? null
    return { id: m.machine_id, kode: m.machine_code, nama: ml?.machine_name, nilai, warna: warnaStatus(nilai) }
  })

  const kiri = `${(x(titik?.ms ?? dom.x0) / W) * 100}%`
  const label = Array.from({ length: 5 }, (_, i) => pada(dom.x0 + ((dom.x1 - dom.x0) * i) / 4))

  return (
    <div className="mt-3 flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2">
        <PilihMesin opsi={opsi} aktifId={aktif.machine_id} onPilih={onPilih} label={t("mm.hf.pilih")} nf={(v) => nf(v)} />
        <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
          {pil && (
            <span className="rounded-full px-2.5 py-1 font-mono text-[11px] font-semibold tabular-nums" style={{ background: `color-mix(in oklch, ${pil.warna} 18%, transparent)`, color: pil.warna }}>
              {pil.teks}
            </span>
          )}
          <PilRentang nilai={hari} onUbah={setHari} label={t("mm.hf.rentang")} />
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-end gap-x-6 gap-y-2">
        <div>
          <p className="flex items-center gap-2 text-[12px]" style={{ color: TEKS2 }}>
            <span className="h-[3px] w-4 rounded-full" style={{ background: LIME }} aria-hidden />
            {t("mm.hf.riwayat")}
            {titik && <span className="font-mono text-[11px]" style={{ color: TEKS3 }}>· {pada(titik.ms)}{titik.proyeksi ? ` · ${t("mm.hf.proyeksi").toLowerCase()}` : ""}</span>}
          </p>
          <p className="mt-1 font-mono text-[22px] font-semibold tabular-nums" aria-live="polite">
            {titik ? nf(titik.nilai, 1) : "–"}
          </p>
        </div>
        {sAktif.proyeksi.length > 0 && (
          <div>
            <p className="flex items-center gap-2 text-[12px]" style={{ color: TEKS2 }}>
              <span className="h-0 w-4 border-t-2 border-dashed" style={{ borderColor: LIME }} aria-hidden />
              {t("mm.hf.proyeksi")} · {pada(sAktif.proyeksi[sAktif.proyeksi.length - 1].ms)}
            </p>
            <p className="mt-1 font-mono text-[22px] font-semibold tabular-nums" style={{ color: TEKS2 }}>
              {nf(sAktif.proyeksi[sAktif.proyeksi.length - 1].nilai, 1)}
            </p>
          </div>
        )}
      </div>

      <div className="relative mt-3 min-h-[170px] flex-1 touch-pan-y" onPointerMove={onGerak} onPointerLeave={() => setHover(null)} role="img" aria-label={`${t("mm.hf.judul")}: ${aktif.machine_code}`}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden>
          <defs>
            <linearGradient id={`${uid}-f`} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" style={{ stopColor: LIME, stopOpacity: 0.28 }} />
              <stop offset="1" style={{ stopColor: LIME, stopOpacity: 0 }} />
            </linearGradient>
          </defs>
          {[0.25, 0.5, 0.75].map((f) => (
            <line key={f} x1={0} x2={W} y1={H * f} y2={H * f} vectorEffect="non-scaling-stroke" strokeDasharray="1 5" stroke="rgba(255,255,255,.1)" />
          ))}
          {[data.batas.sehat, data.batas.waspada]
            .filter((b) => b > dom.lo && b < dom.hi)
            .map((b) => (
              <line key={b} x1={0} x2={W} y1={y(b)} y2={y(b)} vectorEffect="non-scaling-stroke" strokeDasharray="2 4" stroke={b === data.batas.waspada ? "rgba(245,158,11,.45)" : "rgba(255,255,255,.22)"} />
            ))}
          {xSekarang !== null && sAktif.proyeksi.length > 0 && <line x1={xSekarang} x2={xSekarang} y1={0} y2={H} vectorEffect="non-scaling-stroke" strokeDasharray="3 4" stroke="rgba(255,255,255,.28)" />}


          {/* pita 80% proyeksi mesin terpilih */}
          {sAktif.proyeksi.length > 0 && (
            <path
              d={`${halus([[x(ujungRiwayat?.ms ?? sAktif.proyeksi[0].ms), y(ujungRiwayat?.nilai ?? sAktif.proyeksi[0].nilai)], ...sAktif.proyeksi.map((p) => [x(p.ms), y(p.atas ?? p.nilai)] as const)])} ${[...sAktif.proyeksi]
                .reverse()
                .map((p) => `L ${x(p.ms).toFixed(1)} ${y(p.bawah ?? p.nilai).toFixed(1)}`)
                .join(" ")} L ${x(ujungRiwayat?.ms ?? sAktif.proyeksi[0].ms).toFixed(1)} ${y(ujungRiwayat?.nilai ?? sAktif.proyeksi[0].nilai).toFixed(1)} Z`}
              fill={LIME}
              style={{ fillOpacity: mounted ? 0.14 : 0, transition: reduced ? "none" : "fill-opacity 900ms ease 700ms" }}
            />
          )}
          {sAktif.riwayat.length > 1 && (
            <path d={`${jalur(sAktif.riwayat)} L ${x(sAktif.riwayat[sAktif.riwayat.length - 1].ms).toFixed(1)} ${H} L ${x(sAktif.riwayat[0].ms).toFixed(1)} ${H} Z`} fill={`url(#${uid}-f)`} style={{ opacity: mounted ? 1 : 0, transition: reduced ? "none" : "opacity 900ms ease 400ms" }} />
          )}
          {sambung.length > 1 && sAktif.proyeksi.length > 0 && (
            <path d={jalur(sambung)} fill="none" strokeWidth={2.5} strokeLinecap="round" strokeDasharray="6 6" vectorEffect="non-scaling-stroke" stroke={LIME} style={{ opacity: mounted ? 1 : 0, transition: reduced ? "none" : "opacity 700ms ease 900ms" }} />
          )}
          {sAktif.riwayat.length > 1 && (
            <path
              key={`${hari}-${aktif.machine_id}`}
              d={jalur(sAktif.riwayat)}
              fill="none"
              strokeWidth={2.5}
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
              pathLength={1}
              stroke={LIME}
              style={{ strokeDasharray: 1, strokeDashoffset: mounted || reduced ? 0 : 1, transition: reduced ? "none" : `stroke-dashoffset 1300ms ${EASE}` }}
            />
          )}
        </svg>

        {/* label batas Sehat dan Waspada di tepi kanan */}
        {[
          { v: data.batas.sehat, k: "mm.hf.sehat", w: TEKS3 },
          { v: data.batas.waspada, k: "mm.hf.waspada", w: AMBER },
        ]
          .filter((b) => b.v > dom.lo && b.v < dom.hi)
          .map((b) => (
            <span key={b.v} aria-hidden className="pointer-events-none absolute right-0 -translate-y-full pr-0.5 font-mono text-[9px]" style={{ top: `${(y(b.v) / H) * 100}%`, color: b.w }}>
              {b.v} {t(b.k)}
            </span>
          ))}

        {titik && (
          <>
            <span aria-hidden className="pointer-events-none absolute inset-y-0 w-px -translate-x-1/2" style={{ left: kiri, background: "rgba(255,255,255,.18)", opacity: hover !== null ? 1 : 0 }} />
            <span aria-hidden className="pointer-events-none absolute size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: kiri, top: `${(y(titik.nilai) / H) * 100}%`, background: LIME, border: "3px solid #0f1524" }} />
          </>
        )}
        {!aktif.tersedia && (
          <p className="pointer-events-none absolute inset-x-6 top-3 text-center text-[11px]" style={{ color: TEKS2 }}>
            {t("mm.hf.kurang", { kode: aktif.machine_code })}
          </p>
        )}
      </div>

      <div className="mt-2 flex justify-between font-mono text-[11px]" style={{ color: TEKS3 }} aria-hidden>
        {label.map((l, i) => (
          <span key={i}>{l}</span>
        ))}
      </div>

      <p className="mt-2 text-[10px]" style={{ color: TEKS3 }}>
        {t("mm.hf.catatan")}
      </p>
    </div>
  )
}