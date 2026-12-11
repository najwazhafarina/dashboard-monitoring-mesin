import { useEffect, useRef, useState, type ReactNode } from "react"

import ContributionSkyline from "@/components/ui/contribution-skyline"
import { RuangKpi } from "@/components/ui/kpi-kreator"
import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, ambilKalenderAlert, type DataKalenderAlert } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Kosong = semua mesin. */
  machineId?: number
  /** "alert" = alert yang dibuat per hari (bawaan), "downtime" = catatan downtime yang dimulai per hari. */
  jenis?: "alert" | "downtime"
  /** Isi kolom kiri (30%) pada baris yang sama dengan kalender. Kolom tengah (30%) sengaja dikosongkan dulu. */
  kiri?: ReactNode
  /** Isi kolom tengah (30%). */
  tengah?: ReactNode
}

/** Palet biru: sedikit ke banyak. Mode terang dari biru muda ke biru tua, mode gelap dari biru tua ke biru terang. */
const PALET = {
  light: ["#e3f7b0", "#c3ee6b", "#8fc22a", "#4d6a12"],
  dark: ["#25330f", "#587a1a", "#8fc22a", "#c9f56b"],
}

/** Kalender alert tidak berubah cepat (satuannya hari), jadi cukup disegarkan tiap 5 menit. */
const SEGAR_ULANG_MS = 5 * 60_000

/** Alert Calendar: heatmap jumlah alert per hari selama setahun, dengan tombol 2D/3D dari template Contribution Skyline. */
export default function AlertCalendar({ token, onSesiBerakhir, machineId, jenis = "alert", kiri, tengah }: Props) {
  const { t, locale } = useBahasa()
  const [data, setData] = useState<DataKalenderAlert | null>(null)
  const [galat, setGalat] = useState<string | null>(null)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  useEffect(() => {
    let batal = false
    const muat = () =>
      ambilKalenderAlert(token, { machineId, jenis })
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
  }, [token, machineId, jenis])

  const judul = t("kal.nama")

  return (
    <section className="mt-4">
      {/* Kartu 40% lebar dan setinggi grafik lain (350px, radius 16px). Kartu ditaruh di sisi kanan, sisi kiri sengaja dikosongkan dulu; di layar sempit kartu memenuhi lebar. */}
      <RuangKpi>
        <div className="grid gap-4 lg:grid-cols-[30fr_30fr_40fr]">
          {kiri && <div className="h-[350px] min-w-0 lg:col-start-1">{kiri}</div>}
          {tengah && <div className="h-[350px] min-w-0 lg:col-start-2">{tengah}</div>}
          <div className="h-[350px] min-w-0 lg:col-start-3">
            {data ? (
              <ContributionSkyline
                fit
                // radius, warna latar, dan garis tepi disamakan dengan kartu grafik lain
                className="!rounded-[16px] [--color-background:var(--card)] [--color-border:var(--bd)]"
                // data harus selalu array (walau kosong): kalau undefined, template membuat tahun contoh acak.
                data={data.hari}
                endDate={data.akhir}
                palette={PALET}
                unit={t("kal.satuan")}
                unitPlural={t("kal.satuanJamak")}
                teks={{
                  totalSetahun: t("kal.totalSetahun"), hariTersibuk: t("kal.hariTersibuk"), rentetanTerpanjang: t("kal.rentetanTerpanjang"), rentetanSaatIni: t("kal.rentetanSaatIni"),
                  hari: t("kal.hari"), hariJamak: t("kal.hariJamak"), tanpa: t("kal.tanpa"),
                  tingkat: [t("kal.tingkat1"), t("kal.tingkat2"), t("kal.tingkat3"), t("kal.tingkat4")],
                  pada: t("kal.pada"), tglTip: t("kal.tglTip"), petunjukKalender: t("kal.petunjukKalender"), petunjukPutar: t("kal.petunjukPutar"),
                  sedikit: t("kal.sedikit"), banyak: t("kal.banyak"), tampilan: t("kal.tampilan"), datar: t("kal.datar"), tiga: t("kal.tiga"),
                  bentuk2d: t("kal.bentuk2d"), bentuk3d: t("kal.bentuk3d"), sorot: t("kal.sorot"), ringkasAria: t("kal.ringkasAria"),
                }}
                locale={locale}
                // judul ada di dalam kartu: nama kalender di atas, ringkasan totalnya di bawah
                title={
                  <>
                    <span className="block text-[15px] font-semibold">{judul}</span>
                    <span className="mt-0.5 block text-[12px]" style={{ color: "var(--color-muted-foreground)" }}>
                      <span className="font-semibold tabular-nums" style={{ color: "var(--color-foreground)" }}>{new Intl.NumberFormat(locale).format(data.total)}</span> {t("kal.judul")}
                    </span>
                  </>
                }
              />
            ) : galat ? (
              <div className="text-sm text-muted-foreground">
                <p>{t("kal.gagalMuat")}</p>
                <p className="mt-1 font-mono text-xs">{galat}</p>
              </div>
            ) : (
              <Skeleton className="h-full rounded-[16px]" />
            )}
          </div>
        </div>
      </RuangKpi>
    </section>
  )
}