"use client"

/**
 * Panel-panel di bawah kartu KPI halaman Overview (spesifikasi 4.1):
 * Alert aktif, Prediksi (mesin perlu diperiksa), Maintenance (ringkasan, jadwal terdekat, lewat tenggat),
 * Aktivitas terbaru, Ketersediaan per mesin (termasuk jam operasi, jam berhenti, dan downtime tercatat),
 * dan Status koneksi data per mesin.
 * Semua angka datang dari props (data asli backend /api/overview). Tanpa data: tampilkan keterangan, bukan angka palsu.
 * Gaya mengikuti kartu KPI (variabel warna .kd dari RuangKpi), jadi komponen ini harus berada di dalam <RuangKpi>.
 */
import * as React from "react"

import type { DataOverview } from "@/lib/api"
import { useBahasa } from "@/lib/bahasa"
import { cn } from "@/lib/utils"

const MONO = "'JetBrains Mono','SF Mono',ui-monospace,monospace"
const TINGGI_LIST = "max-h-[236px]"

/* ---------- warna ---------- */

const SEV: Record<string, { warna: string; urut: number }> = {
  kritis: { warna: "#dc2626", urut: 0 },
  tinggi: { warna: "#ef4444", urut: 1 },
  sedang: { warna: "#f59e0b", urut: 2 },
  rendah: { warna: "#a78bfa", urut: 3 },
  informasi: { warna: "#94a3b8", urut: 4 },
}
const RISIKO: Record<string, { warna: string; urut: number }> = {
  TINGGI: { warna: "#ef4444", urut: 0 },
  SEDANG: { warna: "#f59e0b", urut: 1 },
  RENDAH: { warna: "#22c55e", urut: 2 },
}
const PEMELIHARAAN: { kunci: "diajukan" | "dijadwalkan" | "dikerjakan" | "selesai" | "batal"; warna: string }[] = [
  { kunci: "diajukan", warna: "#6d4aff" },
  { kunci: "dijadwalkan", warna: "#a78bfa" },
  { kunci: "dikerjakan", warna: "#f59e0b" },
  { kunci: "selesai", warna: "#22c55e" },
  { kunci: "batal", warna: "#cbd5e1" },
]

/* ---------- pembantu ---------- */

function waktuPendek(iso: string | null | undefined, locale: string) {
  if (!iso) return "-"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const tgl = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(d)
  return `${tgl}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
}

function manusia(s: string | null | undefined) {
  const x = (s ?? "").replace(/_/g, " ").trim()
  return x ? x.charAt(0).toUpperCase() + x.slice(1) : "-"
}

/** Skor prediksi bisa 0 sampai 1 (probabilitas) atau 0 sampai 100. Keduanya dijadikan persen 0 sampai 100. */
function keSkorPersen(v: number) {
  return Math.max(0, Math.min(100, v <= 1 ? v * 100 : v))
}

/* ---------- kerangka ---------- */

function Panel({ judul, sub, kanan, children, className }: { judul: string; sub?: string; kanan?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section
      className={cn("kd-in flex min-w-0 flex-col rounded-[14px] p-4", className)}
      style={{ background: "var(--card)", border: "1px solid var(--bd)", boxShadow: "var(--shadow)" }}
    >
      <header className="mb-3 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="truncate text-[13px] font-semibold" style={{ color: "var(--tx)" }}>
            {judul}
          </h3>
          {sub && (
            <p className="mt-0.5 truncate text-[11px]" style={{ color: "var(--tx3)" }}>
              {sub}
            </p>
          )}
        </div>
        {kanan}
      </header>
      {children}
    </section>
  )
}

function Hitungan({ n, warna, teks }: { n: number | null; warna?: string; teks?: string }) {
  return (
    <span
      className="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums"
      style={{ background: warna ? `${warna}1a` : "var(--hv)", color: warna ?? "var(--tx2)" }}
    >
      {teks ?? (n === null ? "N/A" : n)}
    </span>
  )
}

function Kosong({ teks }: { teks: string }) {
  return (
    <div className="flex flex-1 items-center justify-center rounded-lg py-8 text-center text-xs" style={{ color: "var(--tx3)", background: "var(--hv)" }}>
      {teks}
    </div>
  )
}

function Titik({ warna }: { warna: string }) {
  return <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: warna }} />
}

/** Satu batang bertumpuk dengan legenda angka di bawahnya. Total nol: batang abu-abu. */
function BatangTumpuk({ segmen }: { segmen: { label: string; value: number; warna: string; teks?: string }[] }) {
  const total = segmen.reduce((a, s) => a + s.value, 0)
  return (
    <div>
      <div className="flex h-2 w-full overflow-hidden rounded-full" style={{ background: "var(--hv)" }} role="img" aria-label={segmen.map((s) => `${s.label} ${s.value}`).join(", ")}>
        {total > 0 &&
          segmen
            .filter((s) => s.value > 0)
            .map((s) => (
              <div key={s.label} style={{ width: `${(s.value / total) * 100}%`, background: s.warna }} className="h-full first:rounded-l-full last:rounded-r-full" />
            ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
        {segmen.map((s) => (
          <li key={s.label} className="flex items-center gap-1.5 text-[11px]" style={{ color: "var(--tx2)" }}>
            <Titik warna={s.warna} />
            {s.label}
            <span className="font-semibold tabular-nums" style={{ color: "var(--tx)" }}>
              {s.teks ?? s.value}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Batang horizontal tipis berisi nilai 0 sampai 100. */
function BatangTipis({ persen, warna }: { persen: number; warna: string }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full" style={{ background: "var(--hv)" }}>
      <div className="h-full rounded-full" style={{ width: `${Math.max(2, Math.min(100, persen))}%`, background: warna }} />
    </div>
  )
}

function Lencana({ teks, warna }: { teks: string; warna: string }) {
  return (
    <span className="inline-flex shrink-0 items-center rounded px-1.5 py-px text-[10px] font-semibold uppercase tracking-wide" style={{ background: `${warna}1a`, color: warna }}>
      {teks}
    </span>
  )
}

const baris = "flex items-center gap-2 border-t py-1.5 first:border-t-0"

/* ---------- 1. alert aktif ---------- */

function PanelAlert({ data }: { data: DataOverview }) {
  const { t, locale } = useBahasa()
  const a = data.alert_aktif
  if (!a) return <Panel judul={t("pnl.alert")} sub={t("pnl.alertSub")} kanan={<Hitungan n={null} />}><Kosong teks={t("kpi.belumAda")} /></Panel>

  const urut = (s: string) => SEV[s]?.urut ?? 9
  const segmen = Object.entries(a.per_tingkat)
    .sort((x, y) => urut(x[0]) - urut(y[0]))
    .map(([k, v]) => ({ label: t(`pnl.sev.${k}`) === `pnl.sev.${k}` ? manusia(k) : t(`pnl.sev.${k}`), value: v, warna: SEV[k]?.warna ?? "#94a3b8" }))
  const total = segmen.reduce((s, x) => s + x.value, 0)
  const daftar = [...a.daftar].sort((x, y) => urut(x.severity) - urut(y.severity) || (y.created_at ?? "").localeCompare(x.created_at ?? "")).slice(0, 8)

  return (
    <Panel judul={t("pnl.alert")} sub={t("pnl.alertSub")} kanan={<Hitungan n={total} warna={total > 0 ? "#ef4444" : undefined} />}>
      {total === 0 ? (
        <Kosong teks={t("kpi.alertKosong")} />
      ) : (
        <>
          <BatangTumpuk segmen={segmen} />
          <ul className={cn("mt-3 overflow-y-auto pr-1", TINGGI_LIST)}>
            {daftar.map((x) => (
              <li key={x.alert_id} className={baris}>
                <Titik warna={SEV[x.severity]?.warna ?? "#94a3b8"} />
                <span className="w-[68px] shrink-0 truncate text-xs font-medium" style={{ fontFamily: MONO }}>
                  {x.machine_code}
                </span>
                <span className="min-w-0 flex-1 truncate text-[11px]" style={{ color: "var(--tx2)" }}>
                  {t(`pnl.sev.${x.severity}`) === `pnl.sev.${x.severity}` ? manusia(x.severity) : t(`pnl.sev.${x.severity}`)} · {t(`pnl.st.${x.alert_status}`) === `pnl.st.${x.alert_status}` ? manusia(x.alert_status) : t(`pnl.st.${x.alert_status}`)}
                </span>
                <span className="shrink-0 text-[11px] tabular-nums" style={{ color: "var(--tx3)" }}>
                  {waktuPendek(x.created_at, locale)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  )
}

/* ---------- 2. prediksi: mesin yang perlu diperiksa ---------- */

function PanelPrediksi({ data }: { data: DataOverview }) {
  const { t } = useBahasa()
  const r = data.ringkasan_prediksi
  if (!r) return <Panel judul={t("pnl.prediksi")} sub={t("pnl.prediksiSub")} kanan={<Hitungan n={null} />}><Kosong teks={t("kpi.belumAda")} /></Panel>

  const segmen = (["RENDAH", "SEDANG", "TINGGI"] as const).map((k) => ({ label: t(`pnl.risk.${k}`), value: r.per_risiko[k] ?? 0, warna: RISIKO[k].warna }))
  const hi = new Map((data.kesehatan_mesin ?? []).map((m) => [m.machine_code, m.health_index ?? null]))
  const daftar = [...r.perlu_diperiksa].sort((x, y) => (RISIKO[x.risk_level]?.urut ?? 9) - (RISIKO[y.risk_level]?.urut ?? 9) || y.prediction_score - x.prediction_score)

  return (
    <Panel judul={t("pnl.prediksi")} sub={t("pnl.prediksiSub", { n: r.jumlah_prediksi })} kanan={<Hitungan n={daftar.length} warna={daftar.length > 0 ? "#f97316" : undefined} />}>
      <BatangTumpuk segmen={segmen} />
      {daftar.length === 0 ? (
        <div className="mt-3 flex flex-1">
          <Kosong teks={r.jumlah_prediksi === 0 ? t("kpi.risikoBelum") : t("pnl.semuaAman")} />
        </div>
      ) : (
        <ul className={cn("mt-3 overflow-y-auto pr-1", TINGGI_LIST)}>
          {daftar.map((x) => {
            const warna = RISIKO[x.risk_level]?.warna ?? "#94a3b8"
            const skor = keSkorPersen(x.prediction_score)
            const kes = hi.get(x.machine_code)
            return (
              <li key={x.machine_code} className="border-t py-2 first:border-t-0">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-medium" style={{ fontFamily: MONO }}>
                    {x.machine_code}
                  </span>
                  <Lencana teks={t(`pnl.risk.${x.risk_level}`)} warna={warna} />
                  <span className="ml-auto text-[11px] tabular-nums" style={{ color: "var(--tx2)" }}>
                    {t("pnl.skor")} <b style={{ color: "var(--tx)" }}>{skor.toFixed(0)}%</b>
                    {kes !== null && kes !== undefined && (
                      <>
                        {" · "}
                        {t("pnl.kesehatan")} <b style={{ color: "var(--tx)" }}>{Math.round(kes)}</b>
                      </>
                    )}
                  </span>
                </div>
                <div className="mt-1.5">
                  <BatangTipis persen={skor} warna={warna} />
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </Panel>
  )
}

/* ---------- 3. maintenance ---------- */

type BarisJadwal = { maintenance_id: number; machine_code: string; maintenance_type: string; scheduled_at: string | null; maintenance_status: string }

function DaftarJadwal({ judul, warna, items, kosong, locale, t }: { judul: string; warna: string; items: BarisJadwal[]; kosong: string; locale: string; t: (k: string) => string }) {
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold" style={{ color: "var(--tx2)" }}>
        <Titik warna={warna} />
        {judul}
        <span className="tabular-nums" style={{ color: "var(--tx3)" }}>
          {items.length}
        </span>
      </div>
      {items.length === 0 ? (
        <p className="py-1.5 text-[11px]" style={{ color: "var(--tx3)" }}>
          {kosong}
        </p>
      ) : (
        <ul>
          {items.slice(0, 3).map((x) => (
            <li key={x.maintenance_id} className={baris}>
              <span className="w-[68px] shrink-0 truncate text-xs font-medium" style={{ fontFamily: MONO }}>
                {x.machine_code}
              </span>
              <span className="min-w-0 flex-1 truncate text-[11px]" style={{ color: "var(--tx2)" }}>
                {t(`pnl.jenis.${x.maintenance_type}`) === `pnl.jenis.${x.maintenance_type}` ? manusia(x.maintenance_type) : t(`pnl.jenis.${x.maintenance_type}`)}
              </span>
              <span className="shrink-0 text-[11px] tabular-nums" style={{ color: "var(--tx3)" }}>
                {waktuPendek(x.scheduled_at, locale)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function PanelPemeliharaan({ data }: { data: DataOverview }) {
  const { t, locale } = useBahasa()
  const r = data.ringkasan_pemeliharaan
  const mendatang = data.pemeliharaan_mendatang ?? []
  const lewat = data.pemeliharaan_lewat_tenggat ?? []
  const jmlLewat = data.jumlah_lewat_tenggat ?? lewat.length
  if (!r) return <Panel judul={t("pnl.pemeliharaan")} sub={t("pnl.pemeliharaanSub")} kanan={<Hitungan n={null} />}><Kosong teks={t("kpi.belumAda")} /></Panel>

  const segmen = PEMELIHARAAN.map((p) => ({ label: t(`pnl.pem.${p.kunci}`), value: r[p.kunci] ?? 0, warna: p.warna }))
  const total = segmen.reduce((s, x) => s + x.value, 0)

  return (
    <Panel judul={t("pnl.pemeliharaan")} sub={t("pnl.pemeliharaanSub")} kanan={<Hitungan n={jmlLewat} warna={jmlLewat > 0 ? "#f59e0b" : undefined} />}>
      {total === 0 ? (
        <Kosong teks={t("pnl.pemeliharaanKosong")} />
      ) : (
        <>
          <BatangTumpuk segmen={segmen} />
          <div className="mt-3 flex flex-col gap-2.5">
            <DaftarJadwal judul={t("pnl.lewat")} warna="#f59e0b" items={lewat} kosong={t("kpi.terlambatKosong")} locale={locale} t={t} />
            <DaftarJadwal judul={t("pnl.mendatang")} warna="#b4f24e" items={mendatang} kosong={t("pnl.mendatangKosong")} locale={locale} t={t} />
          </div>
        </>
      )}
    </Panel>
  )
}

/* ---------- 4. aktivitas terbaru ---------- */

function PanelAktivitas({ data }: { data: DataOverview }) {
  const { t, locale } = useBahasa()
  const a = data.aktivitas_terbaru
  /** Nama kode dari backend (aksi, modul, entitas) dalam bahasa aktif; kode yang belum ada terjemahannya ditampilkan apa adanya. */
  const nama = (awal: string, v: string | null | undefined) => {
    const k = `${awal}.${v}`
    const h = t(k)
    return v && h !== k ? h : manusia(v)
  }
  const daftar = (a ?? []).slice(0, 8)
  return (
    <Panel judul={t("pnl.aktivitas")} sub={t("pnl.aktivitasSub")} className="h-full">
      {!a || daftar.length === 0 ? (
        <Kosong teks={t("pnl.aktivitasKosong")} />
      ) : (
        <ol className="relative ml-1 border-l pl-4" style={{ borderColor: "var(--bd2)" }}>
          {daftar.map((x, i) => (
            <li key={`${x.created_at}-${i}`} className="relative pb-2.5 last:pb-0">
              <span className="absolute -left-[21px] top-1 h-2 w-2 rounded-full border-2 bg-[#0f1524]" style={{ borderColor: "#b4f24e" }} />
              <div className="flex items-baseline justify-between gap-2">
                <p className="min-w-0 truncate text-xs" style={{ color: "var(--tx)" }}>
                  <b className="font-semibold">{x.username ?? t("pnl.sistem")}</b>
                  <span style={{ color: "var(--tx2)" }}> · {nama("pnl.act", x.action)}</span>
                </p>
                <span className="shrink-0 text-[11px] tabular-nums" style={{ color: "var(--tx3)" }}>
                  {waktuPendek(x.created_at, locale)}
                </span>
              </div>
              <p className="truncate text-[11px]" style={{ color: "var(--tx3)" }}>
                {x.machine_code ? <span style={{ fontFamily: MONO }}>{x.machine_code} · </span> : null}
                {nama("pnl.mod", x.module)}
                {x.entity ? ` · ${nama("pnl.ent", x.entity)}${x.entity_id !== null && x.entity_id !== undefined ? ` #${x.entity_id}` : ""}` : ""}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  )
}

/* ---------- 5. ketersediaan per mesin ---------- */

function warnaKetersediaan(p: number) {
  return p >= 95 ? "#22c55e" : p >= 85 ? "#f59e0b" : "#ef4444"
}

function PanelKetersediaan({ data }: { data: DataOverview }) {
  const { t, locale } = useBahasa()
  const k = data.ketersediaan_mesin
  const dt = data.downtime_tercatat
  const nf = (n: number) => n.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const jam = (n: number) => t("pnl.jam", { n: nf(n) })
  const daftar = [...(k?.per_mesin ?? [])].sort((x, y) => x.ketersediaan_persen - y.ketersediaan_persen)
  const ada = !!k && k.tersedia && daftar.length > 0
  return (
    <Panel judul={t("pnl.ketersediaan")} sub={t("pnl.ketersediaanSub")} className="h-full">
      {!ada || !k ? (
        <Kosong teks={k?.alasan ?? t("kpi.belumAda")} />
      ) : (
        <>
          <div className="mb-2.5 flex items-baseline gap-1.5">
            <span className="text-2xl font-semibold tabular-nums" style={{ color: "var(--tx)" }}>
              {k.rata_rata_persen !== undefined ? `${nf(k.rata_rata_persen)}%` : "N/A"}
            </span>
            <span className="text-[11px]" style={{ color: "var(--tx3)" }}>
              {t("pnl.rataRata")}
            </span>
          </div>
          {k.jam_operasi_total !== undefined && k.jam_berhenti_total !== undefined && (
            <div title={t("pnl.perkiraanJam")}>
              <BatangTumpuk
                segmen={[
                  { label: t("pnl.jamOperasi"), value: k.jam_operasi_total, warna: "#22c55e", teks: jam(k.jam_operasi_total) },
                  { label: t("pnl.jamBerhenti"), value: k.jam_berhenti_total, warna: "#ef4444", teks: jam(k.jam_berhenti_total) },
                ]}
              />
            </div>
          )}
          <p className="mt-2 rounded-lg px-2.5 py-1.5 text-[11px]" style={{ background: "var(--hv)", color: "var(--tx2)" }}>
            <b style={{ color: "var(--tx)" }}>{t("pnl.downtime")}</b>
            {": "}
            {!dt || dt.jumlah === 0
              ? t("pnl.downtimeKosong")
              : `${t("pnl.downtimeRinci", { n: dt.jumlah, h: nf(dt.total_jam) })}${dt.berlangsung > 0 ? ` (${t("pnl.downtimeBuka", { n: dt.berlangsung })})` : ""}`}
          </p>
          <ul className="mt-3 flex flex-col gap-2.5">
            {daftar.map((x) => (
              <li key={x.machine_code}>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="font-medium" style={{ fontFamily: MONO }}>
                    {x.machine_code}
                  </span>
                  <span className="tabular-nums" style={{ color: "var(--tx2)" }}>
                    {nf(x.ketersediaan_persen)}%
                  </span>
                </div>
                <BatangTipis persen={x.ketersediaan_persen} warna={warnaKetersediaan(x.ketersediaan_persen)} />
                {x.jam_operasi !== undefined && x.jam_berhenti !== undefined && (
                  <p className="mt-1 text-[10px] tabular-nums" style={{ color: "var(--tx3)" }}>
                    {t("pnl.jamOperasi")} {jam(x.jam_operasi)} · {t("pnl.jamBerhenti")} {jam(x.jam_berhenti)}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  )
}

/* ---------- 6. status koneksi data per mesin ---------- */

const WARNA_KESEGARAN: Record<string, string> = { segar: "#22c55e", terlambat: "#f59e0b", tidak_tersedia: "#ef4444" }

function PanelKoneksi({ data }: { data: DataOverview }) {
  const { t, locale } = useBahasa()
  const daftar = [...(data.kesehatan_mesin ?? [])].sort((x, y) => x.machine_code.localeCompare(y.machine_code))
  const segar = daftar.filter((m) => m.kesegaran_data === "segar").length
  return (
    <Panel
      judul={t("pnl.koneksi")}
      sub={t("pnl.koneksiSub")}
      className="h-full"
      kanan={daftar.length > 0 ? <Hitungan n={null} teks={`${segar}/${daftar.length}`} warna={segar === daftar.length ? "#22c55e" : "#f59e0b"} /> : undefined}
    >
      {daftar.length === 0 ? (
        <Kosong teks={t("pnl.koneksiKosong")} />
      ) : (
        <ul>
          {daftar.map((m) => {
            const ks = m.kesegaran_data ?? "tidak_tersedia"
            const warna = WARNA_KESEGARAN[ks] ?? "#94a3b8"
            const labelKs = t(`pnl.kes.${ks}`) === `pnl.kes.${ks}` ? manusia(ks) : t(`pnl.kes.${ks}`)
            return (
              <li key={m.machine_code} className="border-t py-2 first:border-t-0">
                <div className="flex items-center gap-2">
                  <Titik warna={warna} />
                  <span className="text-xs font-medium" style={{ fontFamily: MONO }}>
                    {m.machine_code}
                  </span>
                  {m.machine_status && (
                    <span className="truncate text-[11px]" style={{ color: "var(--tx3)" }}>
                      {manusia(m.machine_status)}
                    </span>
                  )}
                  <span className="ml-auto">
                    <Lencana teks={labelKs} warna={warna} />
                  </span>
                </div>
                <p className="mt-0.5 pl-3.5 text-[11px] tabular-nums" style={{ color: "var(--tx3)" }}>
                  {t("pnl.dataTerakhir")}: {m.waktu_data_terakhir ? waktuPendek(m.waktu_data_terakhir, locale) : t("kpi.belumAda")}
                </p>
              </li>
            )
          })}
        </ul>
      )}
    </Panel>
  )
}

/* ---------- gabungan ---------- */

/** Dua baris panel: (Alert, Prediksi, Maintenance) lalu (Aktivitas terbaru, Ketersediaan, Status koneksi data). Letakkan di dalam <RuangKpi>. */
export function PanelOverview({ data }: { data: DataOverview }) {
  return (
    <div className="mt-4 flex flex-col gap-4">
      <div className="grid items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3">
        <PanelAlert data={data} />
        <PanelPrediksi data={data} />
        <PanelPemeliharaan data={data} />
      </div>
      <div className="grid items-stretch gap-4 md:grid-cols-2 xl:grid-cols-[1.3fr_1fr_1fr]">
        <PanelAktivitas data={data} />
        <PanelKetersediaan data={data} />
        <PanelKoneksi data={data} />
      </div>
    </div>
  )
}