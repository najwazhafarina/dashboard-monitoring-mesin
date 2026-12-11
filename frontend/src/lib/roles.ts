import type { DropdownItem } from "@/components/ui/animated-dropdown"

/** Kode role sama dengan role_name di backend. */
export const ROLE_ITEMS: DropdownItem[] = [
  { name: "Administrator", value: "admin" },
  { name: "Supervisor", value: "supervisor" },
  { name: "Maintenance Planner", value: "planner" },
  { name: "Technician", value: "teknisi" },
  { name: "Viewer", value: "viewer" },
]

export const namaRole = (kode: string | null | undefined) => ROLE_ITEMS.find((r) => r.value === kode)?.name ?? kode ?? "-"

/** Versi terjemahan: nama role mengikuti bahasa yang dipilih (kode role tetap sama dengan backend). */
type T = (kunci: string) => string
export const roleItems = (t: T): DropdownItem[] => ROLE_ITEMS.map((r) => ({ ...r, name: t(`role.${r.value}`) }))
export const namaRoleT = (kode: string | null | undefined, t: T) =>
  ROLE_ITEMS.some((r) => r.value === kode) ? t(`role.${kode}`) : (kode ?? "-")
