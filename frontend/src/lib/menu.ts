import {
  Activity,
  BrainCircuit,
  Bell,
  Cpu,
  FileClock,
  LayoutDashboard,
  Package,
  Ruler,
  ShieldCheck,
  Wrench,
  type LucideIcon,
} from "lucide-react"

export type MenuItem = {
  id: string
  ikon: LucideIcon
  /** Izin (modul.aksi) dari backend yang membuat menu ini tampil. */
  izin: string
  /** Kunci teks untuk label kecil di samping nama menu (lihat lib/teks.ts). */
  badge?: string
}

export type MenuGroup = { judul: string; items: MenuItem[] }

/**
 * 10 modul dari Dokumen Spesifikasi Fitur Dashboard, dikelompokkan menjadi 5 kategori.
 * Nama menu diterjemahkan lewat kunci `menu.<id>`, judul kelompok lewat kunci pada `judul` (lib/teks.ts).
 */
export const MENU: MenuGroup[] = [
  { judul: "grup.utama", items: [{ id: "overview", ikon: LayoutDashboard, izin: "overview.lihat" }] },
  {
    judul: "grup.mesin",
    items: [
      { id: "machine", ikon: Cpu, izin: "machine.lihat" },
      { id: "monitoring", ikon: Activity, izin: "monitoring.lihat" },
      { id: "quality", ikon: Ruler, izin: "quality.lihat" },
    ],
  },
  {
    judul: "grup.prediksi",
    items: [
      { id: "prediction", ikon: BrainCircuit, izin: "prediction.lihat" },
      { id: "alert", ikon: Bell, izin: "alert.lihat" },
    ],
  },
  {
    judul: "grup.perawatan",
    items: [
      { id: "maintenance", ikon: Wrench, izin: "maintenance.lihat" },
      { id: "parts", ikon: Package, izin: "parts.lihat" },
    ],
  },
  {
    judul: "grup.analisis",
    items: [
      { id: "reports", ikon: FileClock, izin: "report.lihat" },
      { id: "admin", ikon: ShieldCheck, izin: "admin.lihat" },
    ],
  },
]

export const semuaMenu = MENU.flatMap((g) => g.items)