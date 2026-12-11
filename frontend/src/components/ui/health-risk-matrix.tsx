"use client"

/**
 * Health vs Risk Matrix: bubble chart. Satu titik = satu mesin.
 * Sumbu X = Health Index (0 sampai 100), sumbu Y = tingkat risiko prediksi (Rendah, Sedang, Tinggi),
 * ukuran titik = jumlah alert aktif. Dibagi empat kuadran supaya mesin yang skor kesehatannya
 * tidak sejalan dengan risikonya (health tinggi tapi risiko tinggi) langsung kelihatan.
 * Mesin yang belum punya prediksi tidak digambar, jumlahnya ditulis di bawah grafik.
 */
import { useEffect, useMemo, useRef, useState } from "react"
import { CartesianGrid, ReferenceArea, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts"

import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, type DataOverview } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { ambilOverviewSemua } from "@/lib/overview-semua"

/** Health Index di bawah angka ini dianggap rendah. Ubah di sini kalau batas bisnisnya berbeda. */
const BATAS_HEALTH = 70
/** Risiko SEDANG dan TINGGI dianggap risiko tinggi (sama dengan daftar "perlu diperiksa" di backend). */
const BATAS_RISIKO = 1.5
const SEGAR_ULANG_MS = 60_000

type Risiko = "RENDAH" | "SEDANG" | "TINGGI"
type Zona = "baik" | "investigasi" | "perhatian" | "cek"

type Titik = { id: number; kode: string; nama: string; health: number; y: number; risiko: Risiko; alert: number; zona: Zona }

const WARNA: Record<Zona, string> = {
  // sama dengan palet dashboard: biru donut Normal, kuning donut Perhatian, oranye kartu Mesin berisiko, merah donut Kritis
  baik: "#b4f24e",
  cek: "#f59e0b",
  investigasi: "#f97316",
  perhatian: "#ef4444",
}

const NILAI_RISIKO: Record<Risiko, number> = { RENDAH: 1, SEDANG: 2, TINGGI: 3 }

function zonaDari(health: number, risiko: Risiko): Zona {
  const sehat = health >= BATAS_HEALTH
  const berisiko = risiko !== "RENDAH"
  if (sehat) return berisiko ? "investigasi" : "baik"
  return berisiko ? "perhatian" : "cek"
}

/** Tiga tingkat risiko saja, jadi titik akan menumpuk di tiga garis. Geser sedikit secara tetap (berdasarkan id mesin) agar terbaca. */
function geser(id: number): number {
  return (((id * 37) % 100) / 100 - 0.5) * 0.4
}

function ubah(d: DataOverview): { titik: Titik[]; belum: number } {
  const daftar = d.kesehatan_mesin ?? []
  const titik: Titik[] = []
  let belum = 0
  for (const m of daftar) {
    if (m.health_index == null || m.risk_level == null) {
      belum += 1
      continue
    }
    const id = m.machine_id ?? 0
    titik.push({
      id,
      kode: m.machine_code,
      nama: m.machine_name ?? m.machine_code,
      health: m.health_index,
      y: NILAI_RISIKO[m.risk_level] + geser(id),
      risiko: m.risk_level,
      alert: m.peringatan_terbuka ?? 0,
      zona: zonaDari(m.health_index, m.risk_level),
    })
  }
  return { titik, belum }
}

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Mesin yang sedang dipilih di filter Overview; diberi lingkaran penanda. Kosong = tidak ada. */
  machineId?: number
}

export function HealthRiskMatrix({ token, onSesiBerakhir, machineId }: Props) {
  const { t, locale } = useBahasa()
  const [data, setData] = useState<DataOverview | null>(null)
  const [galat, setGalat] = useState<string | null>(null)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  // Selalu mengambil SEMUA mesin (tanpa filter), karena matriks perlu membandingkan mesin satu dengan yang lain. Permintaannya dibagi dengan Pareto Downtime.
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

  const { titik, belum } = useMemo(() => (data ? ubah(data) : { titik: [] as Titik[], belum: 0 }), [data])
  const alertMaks = Math.max(1, ...titik.map((p) => p.alert))
  const nf = (n: number) => new Intl.NumberFormat(locale).format(n)
  const namaZona: Record<Zona, string> = {
    baik: t("hrm.zona.baik"),
    investigasi: t("hrm.zona.investigasi"),
    perhatian: t("hrm.zona.perhatian"),
    cek: t("hrm.zona.cek"),
  }

  return (
    <div
      className="flex h-full min-w-0 flex-col overflow-hidden"
      style={{
        borderRadius: 16,
        background: "var(--card)",
        border: "1px solid var(--bd)",
        boxShadow: "var(--shadow)",
        color: "var(--tx)",
      }}
    >
      <div className="shrink-0 px-5 pt-[18px]">
        <div className="text-[15px] font-semibold tracking-[-0.02em]">{t("hrm.judul")}</div>
        <div className="mt-0.5 text-[12px]" style={{ color: "var(--tx3)" }}>{t("hrm.sub")}</div>
      </div>

      <div className="min-h-0 flex-1 px-2 pb-1 pt-2">
        {data ? (
          titik.length === 0 ? (
            <div className="grid h-full place-items-center px-6 text-center text-[13px]" style={{ color: "var(--tx3)" }}>{t("hrm.kosong")}</div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 8, right: 14, bottom: 14, left: 0 }}>
                <CartesianGrid stroke="var(--grid)" strokeDasharray="3 3" />
                {/* Dua kuadran yang perlu ditindaklanjuti diberi warna tipis: investigasi (kanan atas) dan perhatian (kiri atas) */}
                <ReferenceArea x1={BATAS_HEALTH} x2={100} y1={BATAS_RISIKO} y2={3.5} fill={WARNA.investigasi} fillOpacity={0.08} stroke="none" />
                <ReferenceArea x1={0} x2={BATAS_HEALTH} y1={BATAS_RISIKO} y2={3.5} fill={WARNA.perhatian} fillOpacity={0.08} stroke="none" />
                <ReferenceLine x={BATAS_HEALTH} stroke="var(--bd2)" strokeDasharray="4 4" />
                <ReferenceLine y={BATAS_RISIKO} stroke="var(--bd2)" strokeDasharray="4 4" />
                <XAxis
                  type="number"
                  dataKey="health"
                  name="Health"
                  domain={[0, 100]}
                  ticks={[0, 25, 50, 75, 100]}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--tx3)", fontSize: 11 }}
                  label={{ value: t("hrm.health"), position: "insideBottom", offset: -8, fill: "var(--tx3)", fontSize: 11 }}
                />
                <YAxis
                  type="number"
                  dataKey="y"
                  name="Risk"
                  domain={[0.5, 3.5]}
                  ticks={[1, 2, 3]}
                  width={52}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--tx3)", fontSize: 11 }}
                  tickFormatter={(v: number) => t(`pnl.risk.${v === 1 ? "RENDAH" : v === 2 ? "SEDANG" : "TINGGI"}`)}
                />
                <ZAxis type="number" dataKey="alert" domain={[0, alertMaks]} range={[36, 150]} name="Alert" />
                <Tooltip
                  cursor={{ strokeDasharray: "3 3", stroke: "var(--bd2)" }}
                  content={(p: unknown) => {
                    const { active, payload } = p as { active?: boolean; payload?: { payload: Titik }[] }
                    const d = active && payload?.length ? payload[0].payload : null
                    if (!d) return null
                    return (
                      <div className="w-[170px] rounded-[10px] border p-2.5 text-[12px]" style={{ background: "var(--card)", borderColor: "var(--bd2)", boxShadow: "0 12px 30px -10px rgba(0,0,0,.35)" }}>
                        <div className="flex items-center gap-1.5 font-semibold">
                          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: WARNA[d.zona] }} />
                          <span className="truncate">{d.kode}</span>
                        </div>
                        <div className="mt-0.5 truncate" style={{ color: "var(--tx3)" }}>{d.nama}</div>
                        <div className="mt-1.5 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
                          <span style={{ color: "var(--tx2)" }}>{t("hrm.health")}</span>
                          <span className="font-mono tabular-nums">{nf(Math.round(d.health * 10) / 10)}</span>
                          <span style={{ color: "var(--tx2)" }}>{t("hrm.risk")}</span>
                          <span className="font-mono">{t(`pnl.risk.${d.risiko}`)}</span>
                          <span style={{ color: "var(--tx2)" }}>{t("hrm.alert")}</span>
                          <span className="font-mono tabular-nums">{nf(d.alert)}</span>
                        </div>
                        <div className="mt-1.5 font-medium" style={{ color: WARNA[d.zona] }}>{namaZona[d.zona]}</div>
                      </div>
                    )
                  }}
                />
                <Scatter
                  data={titik}
                  isAnimationActive={false}
                  shape={(p: unknown) => {
                    const { cx, cy, size, payload } = p as { cx: number; cy: number; size: number; payload: Titik }
                    const r = Math.sqrt((size || 36) / Math.PI)
                    const dipilih = machineId !== undefined && payload.id === machineId
                    return (
                      <g>
                        {dipilih && <circle cx={cx} cy={cy} r={r + 3} fill="none" stroke="var(--tx)" strokeWidth={1.25} />}
                        <circle cx={cx} cy={cy} r={r} fill={WARNA[payload.zona]} stroke="var(--card)" strokeWidth={1.5} />
                      </g>
                    )
                  }}
                />
              </ScatterChart>
            </ResponsiveContainer>
          )
        ) : galat ? (
          <div className="p-3 text-sm" style={{ color: "var(--tx3)" }}>
            <p>{t("hrm.gagal")}</p>
            <p className="mt-1 font-mono text-xs">{galat}</p>
          </div>
        ) : (
          <Skeleton className="h-full rounded-[12px]" />
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 px-5 pb-3 text-[11px]" style={{ color: "var(--tx3)" }}>
        {(["baik", "cek", "investigasi", "perhatian"] as Zona[]).map((z) => (
          <span key={z} className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full" style={{ background: WARNA[z] }} />
            {namaZona[z]}
          </span>
        ))}
        <span className="ml-auto">{t("hrm.ukuran")}{belum > 0 ? ` · ${t("hrm.belumPrediksi", { n: belum })}` : ""}</span>
      </div>
    </div>
  )
}

export default HealthRiskMatrix