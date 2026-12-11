"use client"

/**
 * Alert Aging & Severity: alert yang belum selesai sudah terbuka berapa lama, dan seberapa parah?
 * Batang bertumpuk bergaya template Category Bar Chart: satu baris per kelompok umur (> 24 jam, 8-24 jam, 1-8 jam, < 1 jam),
 * tiap baris dibagi per kelompok keparahan. Lebar batang = jumlah alert dibanding SEMUA alert aktif, jadi baris bisa dibandingkan.
 * Tingkat di database ada lima, dikelompokkan jadi tiga: tinggi + kritis, sedang, dan rendah + informasi
 * (tinggi + kritis sama dengan hitungan "mendesak" di kartu Alert aktif).
 *
 * Nama file dan ekspor AlertAgingRadar dipertahankan supaya Overview tidak perlu diubah. Sebelumnya grafik ini radar,
 * yang berbentuk garis lurus saat semua alert ada di satu kelompok umur.
 * Tooltip memakai CSS (hover dan fokus keyboard), jadi tidak butuh paket tambahan.
 */
import { useEffect, useMemo, useRef, useState } from "react"
import { motion, useReducedMotion } from "framer-motion"

import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, ambilOverview, type DataOverview } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { PERIODE_HARI, ambilOverviewSemua } from "@/lib/overview-semua"

const SEGAR_ULANG_MS = 60_000

/** Navy, kuning, hijau: dari palet dashboard, tanpa oranye/merah yang sudah dipakai grafik lain. */
const WARNA = { mendesak: "#6d4aff", sedang: "#f59e0b", rendah: "#14b8a6" } as const
type Kelompok = keyof typeof WARNA
const KELOMPOK: Record<Kelompok, string[]> = { mendesak: ["kritis", "tinggi"], sedang: ["sedang"], rendah: ["rendah", "informasi"] }
const URUT: Kelompok[] = ["mendesak", "sedang", "rendah"]
/** Dari yang paling lama (baris atas) ke yang paling baru. */
const UMUR = [
  ["gt24", "alr.gt24"],
  ["j8_24", "alr.j8_24"],
  ["j1_8", "alr.j1_8"],
  ["lt1", "alr.lt1"],
] as const

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Mesin yang dipilih di filter Overview; kosong = semua mesin. */
  machineId?: number
}

export function AlertAgingRadar({ token, onSesiBerakhir, machineId }: Props) {
  const { t, locale } = useBahasa()
  const kurangGerak = useReducedMotion()
  const [data, setData] = useState<DataOverview | null>(null)
  const [galat, setGalat] = useState<string | null>(null)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  useEffect(() => {
    let batal = false
    setData(null)
    const muat = () =>
      (machineId === undefined ? ambilOverviewSemua(token) : ambilOverview(token, { hari: PERIODE_HARI, machineId }))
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
  }, [token, machineId])

  const umur = data?.alert_aktif?.umur
  const nf = (n: number) => new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(n)

  const label: Record<Kelompok, string> = { mendesak: t("alr.mendesak"), sedang: t("alr.sedang"), rendah: t("alr.rendah") }

  const { baris, jumlah, total } = useMemo(() => {
    const jml: Record<Kelompok, number> = { mendesak: 0, sedang: 0, rendah: 0 }
    const rows = UMUR.map(([kunci, teksUmur]) => {
      const sel = umur?.[kunci] ?? {}
      const per: Record<Kelompok, number> = { mendesak: 0, sedang: 0, rendah: 0 }
      let sub = 0
      for (const k of URUT) {
        const n = KELOMPOK[k].reduce((s, sev) => s + (sel[sev] ?? 0), 0)
        per[k] = n
        jml[k] += n
        sub += n
      }
      return { kunci, nama: t(teksUmur), per, sub }
    })
    return { baris: rows, jumlah: jml, total: jml.mendesak + jml.sedang + jml.rendah }
  }, [umur, t])

  return (
    <div
      className="flex h-full min-w-0 flex-col overflow-hidden"
      style={{ borderRadius: 16, background: "var(--card)", border: "1px solid var(--bd)", boxShadow: "var(--shadow)", color: "var(--tx)" }}
    >
      <div className="shrink-0 px-5 pt-[18px]">
        <div className="text-[15px] font-semibold tracking-[-0.02em]">{t("alr.judul")}</div>
        <div className="mt-0.5 text-[12px]" style={{ color: "var(--tx3)" }}>{t("alr.sub")}</div>
      </div>

      {data ? (
        !umur ? (
          <div className="grid min-h-0 flex-1 place-items-center px-6 text-center text-[13px]" style={{ color: "var(--tx3)" }}>{t("alr.backendLama")}</div>
        ) : total === 0 ? (
          <div className="grid min-h-0 flex-1 place-items-center px-6 text-center text-[13px]" style={{ color: "var(--tx3)" }}>{t("alr.kosong")}</div>
        ) : (
          <>
            <div className="flex shrink-0 flex-wrap items-baseline gap-x-3 gap-y-1 px-5 pt-3">
              <span className="font-mono text-[30px] font-medium leading-none tracking-[-0.04em] tabular-nums">{nf(total)}</span>
              <span className="text-[13px]" style={{ color: "var(--tx3)" }}>{t("kpi.alert")}</span>
              <span className="text-[12px]" style={{ color: "var(--tx2)" }}>{t("kpi.alertRinci", { n: nf(jumlah.mendesak) })}</span>
            </div>

            <div role="group" aria-label={t("alr.aria", { n: total })} className="flex min-h-0 flex-1 flex-col justify-center gap-3 px-5 py-3">
              {baris.map((r) => (
                <div key={r.kunci} className="flex items-center gap-3">
                  <span className="w-[58px] shrink-0 text-[12px]" style={{ color: "var(--tx2)" }}>{r.nama}</span>
                  <div className="flex h-[30px] min-w-0 flex-1 gap-[2px] rounded-[6px]" style={{ background: "var(--hv)" }}>
                    {URUT.filter((k) => r.per[k] > 0).map((k) => {
                      const pct = (r.per[k] / total) * 100
                      const teks = `${r.nama}, ${label[k]}: ${nf(r.per[k])} (${Math.round(pct)}%)`
                      return (
                        <div
                          key={k}
                          role="img"
                          aria-label={teks}
                          tabIndex={0}
                          className="group relative h-full rounded-[5px] outline-offset-2 focus-visible:outline focus-visible:outline-2"
                          style={{ width: `${pct}%`, minWidth: 6, outlineColor: WARNA[k] }}
                        >
                          <motion.div
                            className="h-full rounded-[5px]"
                            style={{ background: WARNA[k], transformOrigin: "left" }}
                            initial={{ scaleX: kurangGerak ? 1 : 0 }}
                            animate={{ scaleX: 1 }}
                            transition={{ duration: kurangGerak ? 0 : 0.6, ease: [0.65, 0, 0.35, 1] }}
                          />
                          <div
                            role="tooltip"
                            className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1.5 hidden -translate-x-1/2 whitespace-nowrap rounded-lg border px-2.5 py-1 text-[11.5px] group-hover:block group-focus-visible:block"
                            style={{ background: "var(--card)", borderColor: "var(--bd2)", boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)", color: "var(--tx)" }}
                          >
                            <span style={{ color: "var(--tx3)" }}>{r.nama} · {label[k]}</span>{" "}
                            <span className="font-mono font-medium tabular-nums">{nf(r.per[k])} ({Math.round(pct)}%)</span>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                  <span className="w-6 shrink-0 text-right font-mono text-[12px] tabular-nums" style={{ color: r.sub > 0 ? "var(--tx)" : "var(--tx3)" }}>{nf(r.sub)}</span>
                </div>
              ))}
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 px-5 pb-3 text-[11px]" style={{ color: "var(--tx3)" }}>
              {URUT.map((k) => (
                <span key={k} className="flex items-center gap-1">
                  <span className="h-2 w-2 rounded-[2px]" style={{ background: WARNA[k] }} />
                  {label[k]}
                  <span className="font-mono tabular-nums" style={{ color: "var(--tx2)" }}>
                    {nf(jumlah[k])} ({Math.round((jumlah[k] / total) * 100)}%)
                  </span>
                </span>
              ))}
            </div>
          </>
        )
      ) : galat ? (
        <div className="p-3 text-sm" style={{ color: "var(--tx3)" }}>
          <p>{t("alr.gagal")}</p>
          <p className="mt-1 font-mono text-xs">{galat}</p>
        </div>
      ) : (
        <div className="min-h-0 flex-1 px-3 pb-3 pt-1">
          <Skeleton className="h-full rounded-[12px]" />
        </div>
      )}
    </div>
  )
}

export default AlertAgingRadar