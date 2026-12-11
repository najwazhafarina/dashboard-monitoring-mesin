import { useCallback, useEffect, useRef, useState } from "react"

import { BebanKerja, DowntimeTimeline, GaugeRul, HeroArmada, JadwalPerawatan, KartuOee, TumpukanMesin, WARNA_KONDISI, type Kondisi, type MetrikHero } from "@/components/ui/bento"
import { type BarisMesin, type KondisiMesin, type SegmenKondisi } from "@/components/ui/kondisi-mesin-donut"
import { RuangKpi, type NadaKpi } from "@/components/ui/kpi-kreator"
import { HealthPulse } from "@/components/ui/health-pulse"
import { PriorityAction } from "@/components/ui/priority-action"
import { MorphSelect } from "@/components/ui/morph-select"
import { PageHeader } from "@/components/ui/page-header"
import { Skeleton } from "@/components/ui/skeleton"
import { GalatApi, ambilOverview, daftarMesin, type DataOverview, type KartuKpi as DataKartu, type MesinRingkas } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

type Props = {
  token: string
  onSesiBerakhir: () => void
  /** Izin pengguna dan fungsi pembuka modul, dipakai tombol di kartu Priority Action. */
  izin?: string[]
  onBuka?: (menu: string) => void
}

/** KPI dan grafik selalu memakai 30 hari terakhir (tidak ada pilihan periode). */
const HARI_KPI = 30
const SEGAR_ULANG_MS = 60_000

/** Bagian atas halaman Overview: judul, status Live, pilihan mesin, dan enam kartu KPI. */
export default function Overview({ token, onSesiBerakhir, izin, onBuka }: Props) {
  const { t } = useBahasa()
  const [live, setLive] = useState(false)
  const [memuat, setMemuat] = useState(true)
  const [diperbarui, setDiperbarui] = useState<Date | null>(null)
  const [mesin, setMesin] = useState<MesinRingkas[]>([])
  const [mesinId, setMesinId] = useState("semua")
  const [data, setData] = useState<DataOverview | null>(null)
  const [gagal, setGagal] = useState(false)
  const berakhir = useRef(onSesiBerakhir)
  berakhir.current = onSesiBerakhir

  const muat = useCallback(async () => {
    setMemuat(true)
    try {
      const machineId = mesinId === "semua" ? undefined : Number(mesinId)
      const d = await ambilOverview(token, { hari: HARI_KPI, machineId })
      setData(d)
      setGagal(false)
      setDiperbarui(new Date())
      setLive(true)
    } catch (e) {
      if (e instanceof GalatApi && e.status === 401) berakhir.current()
      else {
        setLive(false)
        setGagal(true)
      }
    } finally {
      setMemuat(false)
    }
  }, [token, mesinId])

  useEffect(() => {
    muat()
    const id = setInterval(muat, SEGAR_ULANG_MS)
    return () => clearInterval(id)
  }, [muat])

  useEffect(() => {
    daftarMesin(token)
      .then(setMesin)
      .catch(() => setMesin([]))
  }, [token])

  return (
    <div className="px-6 pb-6 pt-2">
      <PageHeader halaman={t("menu.overview")} judul={t("ov.judul")} sub={t("ov.sub")} status={{ live, diperbarui, memuat, onMuat: muat }}>
        <MorphSelect
          judul={t("ov.judulMesin")}
          value={mesinId}
          onChange={setMesinId}
          pilihan={[
            { value: "semua", label: t("ov.semuaMesin") },
            ...mesin.map((m) => ({ value: String(m.machine_id), label: m.machine_code })),
          ]}
        />
      </PageHeader>

      <BentoRingkasan data={data} gagal={gagal} token={token} mesin={mesin} mesinId={mesinId === "semua" ? undefined : Number(mesinId)} izin={izin} onBuka={onBuka} onSesiBerakhir={onSesiBerakhir} />
    </div>
  )
}

type Polaritas = "naikBaik" | "naikBuruk" | "netral"

/** Selisih dibanding periode sebelumnya jadi teks, arah panah, dan nada warna (baik/buruk bergantung pada arti kenaikan kartunya). */
function hitungDelta(k: DataKartu, pol: Polaritas, persen: boolean, t: (kunci: string, p?: Record<string, string | number>) => string, nf: (n: number, d: number) => string) {
  let trend: "up" | "down" | "none" = "none"
  let tone: NadaKpi = "netral"
  let deltaText: string | undefined
  const ub = k.perubahan
  if (k.nilai !== null && ub && pol !== "netral") {
    const satuan = ub.satuan === "mesin" ? t("kpi.mesin") : t("kpi.poin")
    if (Math.abs(ub.nilai) < 0.005) deltaText = t("kpi.tetap")
    else {
      trend = ub.nilai > 0 ? "up" : "down"
      tone = ub.nilai > 0 === (pol === "naikBaik") ? "baik" : "buruk"
      deltaText = `${nf(Math.abs(ub.nilai), persen ? 1 : 0)} ${satuan}`
    }
  }
  return { trend, tone, deltaText }
}

type Terjemah = (kunci: string, p?: Record<string, string | number>) => string

/** Segmen donut (jumlah mesin per status) dan daftar mesin dengan skor kesehatan dan RUL, dari prediksi terbaru tiap mesin. Ikut filter mesin di atas. */
function turunkanKondisi(k: NonNullable<DataOverview["kpi"]>["kartu"], data: DataOverview, t: Terjemah): { segmen: SegmenKondisi[]; mesin: BarisMesin[] } {
  return {
    segmen: [
      { label: t("kpi.normal"), value: k.normal.nilai ?? 0, color: "#b4f24e", kondisi: "normal" },
      { label: t("kpi.perhatian"), value: k.perhatian.nilai ?? 0, color: "#f59e0b", kondisi: "perhatian" },
      { label: t("kpi.kritis"), value: k.kritis.nilai ?? 0, color: "#ef4444", kondisi: "kritis" },
      ...(k.total_mesin.tidak_tersedia ? [{ label: t("kpi.statusBelum"), value: k.total_mesin.tidak_tersedia, color: "#94a3b8", kondisi: "tidak_tersedia" as KondisiMesin }] : []),
    ],
    mesin: (data.kesehatan_mesin ?? []).map((m) => ({
      kode: m.machine_code,
      kondisi: m.kondisi ?? "tidak_tersedia",
      skor: m.health_index ?? null,
      rulHari: m.rul_hari ?? null,
      risiko: m.risk_level,
      peringatan: m.peringatan_terbuka ?? 0,
    })),
  }
}

/* ---------- susunan bento: sembilan kotak ---------- */

const nadaHero = (n: NadaKpi): "baik" | "buruk" | "netral" => (n === "baik" ? "baik" : n === "buruk" ? "buruk" : "netral")

function BentoRingkasan({ data, gagal, token, mesin, mesinId, izin, onBuka, onSesiBerakhir }: { data: DataOverview | null; gagal: boolean; token: string; mesin: MesinRingkas[]; mesinId?: number; izin?: string[]; onBuka?: (menu: string) => void; onSesiBerakhir: () => void }) {
  const { t, locale } = useBahasa()
  const nf = (n: number, d: number) => n.toLocaleString(locale, { minimumFractionDigits: d, maximumFractionDigits: d })

  if (!data?.kpi) {
    // data belum ada, atau backend lama yang belum punya blok kpi: tampilkan pesan, jangan error
    return gagal || data ? (
      <p className="mt-6 text-sm text-muted-foreground">{t("kpi.gagalMuat")}</p>
    ) : (
      <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <Skeleton key={i} className={cn("h-[220px] rounded-[26px]", i === 0 && "sm:col-span-2")} />
        ))}
      </div>
    )
  }

  const k = data.kpi.kartu
  const total = k.total_mesin.nilai
  const { mesin: mesinKondisi } = turunkanKondisi(k, data, t)

  /* Kondisi armada: mesin normal, rincian, dan dua deret harian (Availability dan Quality Rate) */
  const rinci = [t("kpi.kondisiRinci", { p: nf(k.perhatian.nilai ?? 0, 0), k: nf(k.kritis.nilai ?? 0, 0) }), k.total_mesin.tidak_tersedia ? t("kpi.belumDiprediksi", { n: k.total_mesin.tidak_tersedia }) : ""].filter(Boolean).join(" · ")
  const dAvail = hitungDelta(k.availability, "naikBaik", true, t, nf)
  const dQual = hitungDelta(k.quality_rate, "naikBaik", true, t, nf)
  const metrik: MetrikHero[] = [
    { key: "availability", label: t("kpi.availability"), nilai: k.availability.nilai, persen: true, deltaText: dAvail.deltaText, tone: nadaHero(dAvail.tone), arah: dAvail.trend, tren: k.availability.nilai !== null ? (k.availability.tren ?? []) : [] },
    { key: "quality", label: t("kpi.quality"), nilai: k.quality_rate.nilai, persen: true, deltaText: dQual.deltaText, tone: nadaHero(dQual.tone), arah: dQual.trend, tren: k.quality_rate.nilai !== null ? (k.quality_rate.tren ?? []) : [] },
  ]

  /* Sisa umur: RUL terpendek di antara mesin yang punya perkiraan */
  const adaRul = mesinKondisi.filter((m) => m.rulHari !== null)
  const terdekat = adaRul.length ? adaRul.reduce((a, b) => ((a.rulHari as number) <= (b.rulHari as number) ? a : b)) : null

  /* Beban kerja: alert aktif, mesin berisiko, pekerjaan terlambat (aturan hitung sama dengan kartu KPI sebelumnya) */
  const perTingkat = data.alert_aktif?.per_tingkat
  const jmlAlert = perTingkat ? Object.values(perTingkat).reduce((a, b) => a + b, 0) : null
  const mendesak = perTingkat ? (perTingkat.tinggi ?? 0) + (perTingkat.kritis ?? 0) : 0
  const diprediksi = data.kesehatan_mesin ? data.kesehatan_mesin.filter((m) => m.risk_level !== null).length : 0
  const perlu = data.ringkasan_prediksi?.perlu_diperiksa ?? []
  const tinggi = perlu.filter((m) => m.risk_level === "TINGGI").length
  const daftarLewat = data.pemeliharaan_lewat_tenggat
  const jmlLewat = data.jumlah_lewat_tenggat ?? daftarLewat?.length ?? null
  const lewatTerpotong = data.jumlah_lewat_tenggat === undefined && (daftarLewat?.length ?? 0) >= 10
  const terbuka = (data.ringkasan_pemeliharaan?.dijadwalkan ?? 0) + (data.ringkasan_pemeliharaan?.dikerjakan ?? 0)

  const dt = data.downtime_tercatat
  const kondisiLabel = (c: Kondisi) => t(c === "normal" ? "kpi.normal" : c === "perhatian" ? "kpi.perhatian" : c === "kritis" ? "kpi.kritis" : "kpi.statusBelum")

  return (
    <RuangKpi className="mt-6">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <HeroArmada className="sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-start-1" judul={t("bn.armada")} normal={k.normal.nilai} total={total} rinci={rinci} metrik={metrik} pilihLabel={t("kpi.pilihMetrik")} />
        <TumpukanMesin className="lg:col-start-3 lg:row-start-1" judul={t("bn.mesin")} mesin={mesinKondisi} kondisiLabel={kondisiLabel} />
        <GaugeRul className="lg:col-start-4 lg:row-start-1" judul={t("bn.sisaUmur")} rulHari={terdekat?.rulHari ?? null} kode={terdekat?.kode} risiko={terdekat?.risiko ? t(`pnl.risk.${terdekat.risiko}`) : undefined} onJadwalkan={onBuka && izin?.includes("maintenance.lihat") ? () => onBuka("maintenance") : undefined} />

        {/* Health Pulse mengisi dua baris di kiri */}
        <div className="min-w-0 sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-span-2 lg:row-start-2 [&>*]:h-full">
          <HealthPulse token={token} mesin={mesin} onSesiBerakhir={onSesiBerakhir} labelSimulasi={data.label_simulasi} prediksi={mesinKondisi} />
        </div>
        <KartuOee className="lg:col-start-3 lg:row-start-2" data={data.kpi.oee} />
        {/* Priority Action: satu-satunya kotak berlatar solid, jadi titik fokus halaman */}
        <div className="min-h-[300px] min-w-0 lg:col-start-4 lg:row-span-2 lg:row-start-2">
          <PriorityAction solid token={token} onSesiBerakhir={onSesiBerakhir} machineId={mesinId} data={data} gagal={gagal} izin={izin} onBuka={onBuka} />
        </div>
        <BebanKerja
          className="lg:col-start-3 lg:row-start-3"
          judul={t("bn.beban")}
          baris={[
            { label: t("kpi.alert"), nilai: jmlAlert === null ? "N/A" : String(jmlAlert), caption: jmlAlert === null ? t("kpi.belumAda") : jmlAlert === 0 ? t("kpi.alertKosong") : t("kpi.alertRinci", { n: mendesak }), warna: WARNA_KONDISI.kritis },
            { label: t("kpi.risiko"), nilai: diprediksi > 0 ? String(perlu.length) : "N/A", caption: diprediksi > 0 ? t("kpi.risikoRinci", { h: tinggi, s: perlu.length - tinggi, n: diprediksi }) : t("kpi.risikoBelum"), warna: "#f97316" },
            { label: t("kpi.terlambat"), nilai: jmlLewat === null ? "N/A" : `${jmlLewat}${lewatTerpotong ? "+" : ""}`, caption: jmlLewat === null ? t("kpi.belumAda") : terbuka === 0 ? t("kpi.terlambatKosong") : t("kpi.terlambatRinci", { n: terbuka }), warna: WARNA_KONDISI.perhatian },
          ]}
        />

        <DowntimeTimeline className="sm:col-span-2 lg:col-span-2 lg:col-start-1 lg:row-start-4" judul={t("bn.downtime")} kodeMesin={(data.kesehatan_mesin ?? []).map((m) => m.machine_code)} segmen={dt?.garis_waktu} total30={dt ? { jam: dt.total_jam, jumlah: dt.jumlah } : undefined} />
        <JadwalPerawatan className="sm:col-span-2 lg:col-span-2 lg:col-start-3 lg:row-start-4" judul={t("bn.jadwal")} jadwal={data.pemeliharaan_mendatang} terlambat={jmlLewat} />
      </div>
    </RuangKpi>
  )
}