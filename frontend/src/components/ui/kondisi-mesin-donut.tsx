"use client"

/**
 * Panel Kondisi mesin: funnel chart sebaran jumlah mesin per status (Normal, Perlu Perhatian, Kritis),
 * diurutkan dari yang terbanyak, dengan nilai dan persentase dari total mesin di tiap bagian.
 * Di bawahnya ada daftar mesin dengan skor kesehatan dan RUL, yang paling kritis di atas dan diberi warna alarm.
 * Mengarahkan mouse ke bagian funnel atau ke sebuah mesin menyorot status yang sama di keduanya.
 * (Nama file dan komponen tetap KondisiMesinDonut supaya Overview tidak perlu diubah.)
 */
import * as React from "react"

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { FunnelChart } from "@/components/ui/funnel-chart"

export type KondisiMesin = "normal" | "perhatian" | "kritis" | "tidak_tersedia"

/** Satu mesin pada daftar. skor = skor kesehatan 0 sampai 100; rulHari = perkiraan sisa waktu (hari), null bila tidak dihitung. */
export type BarisMesin = {
  kode: string
  kondisi: KondisiMesin
  skor: number | null
  rulHari: number | null
  risiko: string | null
  peringatan: number
}

/** Segmen diagram, dengan kondisi yang diwakilinya (dipakai untuk menyorot baris mesin). */
export type SegmenKondisi = { value: number; color: string; label: string; kondisi: KondisiMesin }

export type LabelKondisi = {
  mesin: string
  skor: string
  rul: string
  skorTip: string
  rulTip: string
  hari: (n: number) => string
  rulTakBerlaku: string
  rulBelumAda: string
  risiko: string
  /** Nama tingkat risiko (RENDAH, SEDANG, TINGGI) dalam bahasa yang aktif. */
  namaRisiko?: (r: string) => string
  peringatan: (n: number) => string
}

const URUTAN: Record<KondisiMesin, number> = { kritis: 0, perhatian: 1, normal: 2, tidak_tersedia: 3 }
const TEKS: Record<KondisiMesin, string> = { normal: "#b4f24e", perhatian: "#fbbf24", kritis: "#ef4444", tidak_tersedia: "#94a3b8" }
// latar baris mesin: kritis merah muda dan perhatian kuning muda supaya mesin yang perlu diperiksa langsung terlihat
const LATAR: Record<KondisiMesin, string> = { normal: "transparent", perhatian: "transparent", kritis: "transparent", tidak_tersedia: "transparent" }

type Props = {
  title: string
  caption?: string
  /** Keterangan tambahan, ditampilkan sebagai tooltip caption (mis. "Data terakhir ..."). */
  status?: string
  /** Peringatan setelah caption (amber), mis. "Data sudah lama". */
  notice?: string
  /** Label total mesin (tidak ditampilkan di funnel, dipertahankan agar pemanggil tidak berubah). */
  totalLabel: string
  segmen: SegmenKondisi[]
  /** Daftar mesin dengan skor dan RUL. Kosong atau tidak diisi: hanya funnel. */
  mesin?: BarisMesin[]
  labels: LabelKondisi
  /** Pesan bila belum ada data untuk digambar. */
  emptyText?: string
  /** Format angka sesuai bahasa. */
  nf?: (n: number, desimal?: number) => string
  /** Dipanggil saat sebuah mesin diklik (mis. untuk membuka halaman detail). Bila tidak diisi, baris tidak bisa diklik. */
  onPilihMesin?: (kode: string) => void
}

export function KondisiMesinDonut({ title, caption, status, notice, segmen, mesin = [], labels, emptyText, nf = (n, d = 0) => n.toFixed(d), onPilihMesin }: Props) {
  const [sorot, setSorot] = React.useState<KondisiMesin | null>(null)
  const total = React.useMemo(() => segmen.reduce((s, x) => s + x.value, 0), [segmen])
  const kosong = total === 0

  // Funnel: hanya status yang punya mesin, dari yang terbanyak ke tersedikit
  const tahap = React.useMemo(
    () => [...segmen].filter((s) => s.value > 0).sort((a, b) => b.value - a.value),
    [segmen],
  )
  const maks = tahap[0]?.value ?? 1
  const indeksSorot = sorot === null ? null : tahap.findIndex((s) => s.kondisi === sorot)

  const warnaDari = (k: KondisiMesin) => segmen.find((x) => x.kondisi === k)?.color ?? "#94a3b8"
  const baris = React.useMemo(
    () => [...mesin].sort((a, b) => URUTAN[a.kondisi] - URUTAN[b.kondisi] || (a.skor ?? 101) - (b.skor ?? 101) || a.kode.localeCompare(b.kode)),
    [mesin],
  )

  return (
    <Card
      className="flex h-full w-full min-w-0 flex-col overflow-hidden"
      style={{ borderRadius: 16, background: "var(--card, #0f1524)", border: "1px solid var(--bd, rgba(0,0,0,.08))", boxShadow: "var(--shadow, 0 1px 2px rgba(0,0,0,.04), 0 6px 20px -8px rgba(0,0,0,.08))" }}
    >
      <CardHeader className="shrink-0 px-5 pb-1 pt-4">
        <CardTitle className="text-[15px] font-semibold tracking-[-0.02em]">{title}</CardTitle>
        <CardDescription className="text-[12.5px]" title={status}>
          {caption}
          {notice && <span style={{ color: "#fbbf24", fontWeight: 600 }}>{" · " + notice}</span>}
        </CardDescription>
      </CardHeader>

      {kosong ? (
        <CardContent className="grid flex-1 place-items-center text-center text-sm text-muted-foreground">{emptyText}</CardContent>
      ) : (
        <CardContent className="flex min-h-0 flex-1 flex-col gap-2 px-5 pb-4 pt-0">
          <div className="h-[104px] shrink-0">
            <FunnelChart
              className="h-full"
              style={{ aspectRatio: "auto" }}
              data={tahap.map((s, i) => ({
                label: s.label,
                value: s.value,
                displayValue: nf(s.value),
                color: s.color,
                // gradasi mengalir dari warna tahap ini ke warna tahap berikutnya; tahap terakhir dan tahap Critical tetap satu warna (merah penuh)
                gradient: [
                  { offset: "0%", color: s.color },
                  { offset: "100%", color: s.kondisi === "kritis" ? s.color : (tahap[i + 1]?.color ?? s.color) },
                ],
              }))}
              layers={3}
              gap={6}
              labelLayout="grouped"
              labelAlign="center"
              labelOrientation="vertical"
              hoveredIndex={indeksSorot !== null && indeksSorot >= 0 ? indeksSorot : null}
              onHoverChange={(i) => setSorot(i === null ? null : (tahap[i]?.kondisi ?? null))}
              // persentase dihitung dari total mesin (bukan dari status terbanyak)
              formatPercentage={(p) => `${Math.round((((p / 100) * maks) / total) * 100)}%`}
            />
          </div>

          {/* daftar mesin: yang kritis dan perlu perhatian di atas dan diberi warna, supaya jelas mesin mana yang harus diperiksa */}
          <div className="min-h-0 flex-1 overflow-y-auto border-t pt-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <div className="flex flex-col gap-1">
              {baris.map((m) => {
                const redup = sorot !== null && m.kondisi !== sorot
                const rulTeks = m.rulHari !== null ? labels.hari(m.rulHari) : "–"
                const rulCatatan = m.rulHari !== null ? labels.rulTip : m.kondisi === "tidak_tersedia" ? labels.rulTip : m.risiko === "RENDAH" ? labels.rulTakBerlaku : labels.rulBelumAda
                const tip = [m.kode, m.risiko ? `${labels.risiko}: ${labels.namaRisiko ? labels.namaRisiko(m.risiko) : m.risiko}` : null, m.peringatan > 0 ? labels.peringatan(m.peringatan) : null].filter(Boolean).join(" · ")
                return (
                  <button
                    type="button"
                    key={m.kode}
                    title={tip}
                    className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition-opacity ${onPilihMesin ? "cursor-pointer" : "cursor-default"}`}
                    style={{ opacity: redup ? 0.4 : 1, background: LATAR[m.kondisi] }}
                    onMouseEnter={() => setSorot(m.kondisi)}
                    onMouseLeave={() => setSorot(null)}
                    onClick={onPilihMesin ? () => onPilihMesin(m.kode) : undefined}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: warnaDari(m.kondisi) }} />
                      <span className="truncate font-semibold text-foreground">{m.kode}</span>
                    </span>
                    <span className="flex shrink-0 items-center gap-2 text-muted-foreground">
                      <span title={labels.skorTip}>
                        {labels.skor} <strong className="tabular-nums" style={{ color: m.skor === null ? undefined : TEKS[m.kondisi] }}>{m.skor === null ? "–" : nf(m.skor, 1)}</strong>
                      </span>
                      <span title={rulCatatan}>
                        {labels.rul} <strong className="tabular-nums" style={{ color: m.rulHari !== null ? TEKS[m.kondisi] : undefined }}>{rulTeks}</strong>
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>
          </div>
        </CardContent>
      )}
    </Card>
  )
}