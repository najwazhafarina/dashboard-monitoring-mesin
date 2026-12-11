import { tSekarang } from "@/lib/bahasa"
/**
 * Klien API. Isi frontend/.env dengan  VITE_API_URL=http://localhost:8000  lalu restart `npm run dev`.
 * Tanpa itu, pengajuan akun berjalan dalam mode contoh (hanya simulasi) dan fitur lain menampilkan pesan bahwa backend belum terhubung.
 */
const API_URL = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "")

export class GalatApi extends Error {
  status: number
  constructor(pesan: string, status: number) {
    super(pesan)
    this.status = status
  }
}

/** Pesan galat dari backend berbahasa Indonesia. Yang dikenal diterjemahkan ke bahasa aktif, selebihnya ditampilkan apa adanya. */
const PETA_GALAT: Record<string, string> = {
  "Username/email atau kata sandi salah": "api.loginSalah",
  "Akun menunggu persetujuan Administrator.": "api.menunggu",
  "Email sudah terdaftar. Silakan Sign in.": "api.emailTerdaftar",
  "Pengajuan dengan email ini masih menunggu persetujuan Administrator.": "api.pengajuanPending",
  "Role yang diajukan tidak dikenal": "api.roleTidakDikenal",
  "Role tidak dikenal": "api.roleTidakDikenal",
  "Pengajuan tidak ditemukan": "api.pengajuanTidakAda",
  "Email sudah dipakai akun lain": "api.emailDipakai",
}

function terjemahkanDetail(detail: string): string {
  const kunci = PETA_GALAT[detail]
  if (kunci) return tSekarang(kunci)
  const ditolak = /^Pengajuan akun ditolak\. Alasan: ([\s\S]*)\. Ajukan ulang lewat Request an Account\.$/.exec(detail)
  if (ditolak) return tSekarang("api.ditolak", { alasan: ditolak[1] })
  if (detail.startsWith("Pengajuan sudah diproses")) return tSekarang("api.sudahDiproses")
  return detail
}

function pesanGalat(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === "string") return terjemahkanDetail(detail)
  if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg).filter(Boolean).join(". ")
  return tSekarang("api.gagal")
}

async function minta<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  if (!API_URL) throw new GalatApi(tSekarang("api.belumTerhubung"), 0)
  let res: Response
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { ...(init.headers as Record<string, string> | undefined), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    })
  } catch {
    throw new GalatApi(tSekarang("api.tidakBisa"), 0)
  }
  if (!res.ok) throw new GalatApi(pesanGalat(await res.json().catch(() => null)), res.status)
  return (await res.json()) as T
}

const JSON_HEADER = { "Content-Type": "application/json" }

/* ---------- pengajuan akun (publik) ---------- */
export type PengajuanAkun = {
  full_name: string
  email: string
  department: string
  job_title: string
  /** Kode role yang DIAJUKAN. Hak akses tetap ditetapkan Administrator. */
  requested_role: string
  password: string
}

export async function ajukanAkun(data: PengajuanAkun): Promise<void> {
  if (!API_URL) {
    await new Promise((selesai) => setTimeout(selesai, 800)) // mode contoh
    return
  }
  await minta("/api/auth/register-request", { method: "POST", headers: JSON_HEADER, body: JSON.stringify(data) })
}

/* ---------- sign in ---------- */
export type Sesi = {
  token: string
  username: string
  full_name: string
  role: string
  role_tampil: string
  /** Daftar izin (modul.aksi) dari backend. Dipakai untuk menampilkan menu, backend tetap yang memutuskan. */
  izin: string[]
}

/** Masuk dengan email atau username. Role ditentukan akun, bukan dipilih. */
export async function masuk(identitas: string, password: string): Promise<Sesi> {
  const l = await minta<{ access_token: string; role: string; role_tampil: string; full_name?: string }>("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username: identitas.trim(), password }),
  })
  const m = await minta<{ username: string; full_name: string; izin: string[] }>("/api/auth/me", {}, l.access_token)
  return { token: l.access_token, username: m.username, full_name: l.full_name ?? m.full_name, role: l.role, role_tampil: l.role_tampil, izin: m.izin }
}

/* ---------- administrator: pengajuan akun ---------- */
export type StatusPengajuan = "pending" | "approved" | "rejected"

export type Pengajuan = {
  request_id: number
  full_name: string
  email: string
  department: string
  job_title: string
  requested_role: string
  requested_role_tampil: string | null
  status: StatusPengajuan
  approved_role: string | null
  approved_role_tampil: string | null
  reject_reason: string | null
  created_at: string
  reviewed_at: string | null
  reviewed_by_username: string | null
  created_username: string | null
}

export const daftarPengajuan = (token: string, status?: StatusPengajuan) =>
  minta<{ pending: number; items: Pengajuan[] }>(`/api/admin/account-requests${status ? `?status=${status}` : ""}`, {}, token)

export const setujuiPengajuan = (token: string, id: number, role: string) =>
  minta<{ user_id: number; username: string; role: string; role_tampil: string; role_diubah: boolean }>(
    `/api/admin/account-requests/${id}/approve`,
    { method: "POST", headers: JSON_HEADER, body: JSON.stringify({ role }) },
    token
  )

export const tolakPengajuan = (token: string, id: number, reason: string) =>
  minta<{ ok: boolean }>(`/api/admin/account-requests/${id}/reject`, { method: "POST", headers: JSON_HEADER, body: JSON.stringify({ reason }) }, token)

/* ---------- overview ---------- */
export type MesinRingkas = { machine_id: number; machine_code: string; machine_name: string }

export function daftarMesin(token: string): Promise<MesinRingkas[]> {
  return minta<MesinRingkas[]>("/api/machines", {}, token)
}

/** Satu titik pada deret tren harian kartu KPI. nilai null = hari itu tidak ada data. */
export type TitikTren = { tanggal: string; waktu?: string; nilai: number | null }

export type KartuKpi = {
  /** null = belum ada data (lihat alasan). */
  nilai: number | null
  satuan: string
  tersedia: boolean
  alasan: string | null
  perubahan: { nilai: number; satuan: string; pembanding: string } | null
  tren: TitikTren[] | null
  /** Hanya di kartu total_mesin: jumlah mesin yang belum punya prediksi. */
  tidak_tersedia?: number
  keterangan?: string | null
  catatan?: string
}

export type KpiOverview = {
  oee?: { oee: number; availability: number; performance: number; quality: number } | null
  dasar_waktu: string
  periode: { hari: number; hari_tren?: number; dari: string; sampai: string }
  kesegaran: { data_terakhir: string | null; umur_jam: number | null; usang: boolean | null; keterangan: string | null }
  label_simulasi: string
  mesin: string[]
  kartu: {
    total_mesin: KartuKpi
    normal: KartuKpi
    perhatian: KartuKpi
    kritis: KartuKpi
    availability: KartuKpi
    quality_rate: KartuKpi
  }
}

export type DataOverview = {
  kpi: KpiOverview
  label_simulasi: string
  /* Blok di bawah dipakai kartu Alert aktif, Mesin berisiko, dan Pekerjaan terlambat. Opsional: backend lama yang belum mengirimnya tidak membuat halaman error. */
  /** Prediksi TERBARU per mesin (satu baris per mesin). risk_level null = mesin belum punya prediksi. */
  kesehatan_mesin?: {
    machine_id?: number
    machine_code: string
    machine_name?: string
    kondisi?: "normal" | "perhatian" | "kritis" | "tidak_tersedia"
    health_status?: string | null
    /** Skor kesehatan 0 sampai 100 dari prediksi terbaru (makin tinggi makin sehat). */
    health_index?: number | null
    risk_level: "RENDAH" | "SEDANG" | "TINGGI" | null
    /** Perkiraan sisa waktu sampai berhenti (hari). null bila risiko rendah atau model RUL belum ada. */
    rul_hari?: number | null
    peringatan_terbuka?: number
    prediksi_terakhir?: string | null
    /** Status mesin dari data induk (mis. aktif). */
    machine_status?: string | null
    /** Kesegaran data sinyal: segar, terlambat, atau tidak_tersedia. */
    kesegaran_data?: "segar" | "terlambat" | "tidak_tersedia" | null
    /** Waktu sinyal terakhir yang diterima dari mesin ini. */
    waktu_data_terakhir?: string | null
  }[]
  /** per_risiko menghitung SEMUA riwayat prediksi, bukan mesin. Untuk jumlah mesin pakai perlu_diperiksa (prediksi terbaru per mesin dengan risiko SEDANG atau TINGGI). */
  ringkasan_prediksi?: { jumlah_prediksi: number; per_risiko: Record<string, number>; perlu_diperiksa: { machine_code: string; risk_level: string; prediction_score: number }[] }
  /** Alert yang belum selesai (baru atau diakui), dihitung per tingkat keparahan. Ikut filter mesin. */
  alert_aktif?: { per_tingkat: Record<string, number>; daftar: { alert_id: number; machine_code: string; severity: string; alert_status: string; created_at: string }[]; /** Jumlah alert aktif menurut umur (sejak dibuat) lalu tingkat. Tidak ada di backend lama. */ umur?: Record<"lt1" | "j1_8" | "j8_24" | "gt24", Record<string, number>> }
  ringkasan_pemeliharaan?: Record<"diajukan" | "dijadwalkan" | "dikerjakan" | "selesai" | "batal", number>
  /** Hanya 10 teratas. Untuk jumlah pakai jumlah_lewat_tenggat. */
  pemeliharaan_lewat_tenggat?: { maintenance_id: number; machine_code: string; maintenance_type: string; scheduled_at: string | null; maintenance_status: string }[]
  /** Jumlah eksak pekerjaan dijadwalkan atau dikerjakan yang lewat jadwal. Tidak ada di backend lama. */
  jumlah_lewat_tenggat?: number
  /** Pekerjaan berstatus dijadwalkan yang jadwalnya belum lewat (10 terdekat). */
  pemeliharaan_mendatang?: { maintenance_id: number; machine_code: string; maintenance_type: string; scheduled_at: string | null; maintenance_status: string }[]
  /** Ketersediaan mesin dari data status execution. tersedia=false: belum ada datanya (lihat alasan). */
  ketersediaan_mesin?: {
    tersedia: boolean
    alasan?: string
    rata_rata_persen?: number
    /** Perkiraan jam operasi dan berhenti seluruh mesin pada periode (dari sampel status execution). */
    jam_operasi_total?: number
    jam_berhenti_total?: number
    per_mesin: { machine_code: string; ketersediaan_persen: number; jumlah_interval: number; jam_operasi?: number; jam_berhenti?: number }[]
  }
  /** Downtime yang dicatat pada periode (dipotong ke periode). berlangsung = yang belum ditutup. */
  downtime_tercatat?: { jumlah: number; total_jam: number; berlangsung: number; /** Rincian per mesin, terbesar dulu. Tidak ada di backend lama. */ per_mesin?: { machine_id: number; machine_code: string; jam: number; jumlah: number }[] ; /** Potongan downtime pada periode untuk timeline per mesin. selesai null = masih berjalan. Tidak ada di backend lama. */ garis_waktu?: { machine_code: string; mulai: string; selesai: string | null }[] }
  /** 10 aktivitas terakhir: audit log, peristiwa alert, dan peristiwa maintenance (digabung, terbaru di atas). */
  aktivitas_terbaru?: { created_at: string; username: string | null; action: string; module: string | null; entity: string | null; entity_id: number | string | null; machine_code?: string | null }[]
}

/** Ringkasan seluruh mesin. hari = panjang periode kartu KPI (1 sampai 90), machineId = batasi ke satu mesin. */
export function ambilOverview(token: string, opsi: { hari?: number; machineId?: number } = {}): Promise<DataOverview> {
  const q = new URLSearchParams()
  if (opsi.hari) q.set("hari", String(opsi.hari))
  if (opsi.machineId) q.set("machine_id", String(opsi.machineId))
  const qs = q.toString()
  return minta<DataOverview>(`/api/overview${qs ? `?${qs}` : ""}`, {}, token)
}

/* ---------- live: skor kondisi mesin (Health Pulse) ---------- */
/** [waktu epoch milidetik, skor 0 sampai 100] */
export type TitikSkor = [number, number]

export type DataLive = {
  machine_code: string
  machine_name: string
  /** false = belum ada data live untuk mesin ini (lihat alasan). */
  tersedia: boolean
  /** Status jalan mesin dari sinyal execution: STOPPED, ACTIVE, READY, atau null bila belum ada. */
  status_mesin?: string | null
  kesegaran: "segar" | "terlambat" | "tidak_tersedia" | string
  alasan?: string
  umur_detik?: number
  /** Waktu titik data terakhir (ISO, UTC). */
  waktu?: string
  sekarang_ms?: number
  skor?: {
    /** Skor yang dihaluskan (rata-rata bergerak), dipakai untuk angka besar. */
    nilai: number
    status: "sehat" | "waspada" | "kritis" | string
    /** Selisih skor sekarang dengan sekitar 24 jam lalu. null bila riwayat belum cukup. */
    tren: { nilai: number; satuan: string; jendela_jam: number } | null
    titik: TitikSkor[]
    /** Skor sebelum dihaluskan, waktunya sejajar dengan titik. Dipakai untuk garis. */
    titik_mentah: TitikSkor[]
    batas_sehat: number
    batas_waspada: number
  }
}

/** detik = berapa detik terakhir yang diminta. sejak = hanya titik yang lebih baru dari waktu ini (epoch ms), untuk polling ringan. */
export function ambilLive(token: string, machineId: number, opsi: { detik?: number; sejak?: number } = {}): Promise<DataLive> {
  const q = new URLSearchParams()
  if (opsi.detik) q.set("detik", String(opsi.detik))
  if (opsi.sejak !== undefined) q.set("sejak", String(opsi.sejak))
  const qs = q.toString()
  return minta<DataLive>(`/api/machines/${machineId}/live${qs ? `?${qs}` : ""}`, {}, token)
}

/* ---------- kalender alert (Alert Calendar di Overview) ---------- */
export type HariKalender = { date: string; count: number }

export type DataKalenderAlert = {
  jenis: "alert" | "downtime"
  awal: string
  akhir: string
  total: number
  /** Hanya hari yang punya kejadian; hari kosong diisi nol oleh grafik. */
  hari: HariKalender[]
}

export function ambilKalenderAlert(token: string, opsi: { machineId?: number; jenis?: "alert" | "downtime" } = {}): Promise<DataKalenderAlert> {
  const q = new URLSearchParams()
  if (opsi.machineId) q.set("machine_id", String(opsi.machineId))
  if (opsi.jenis) q.set("jenis", opsi.jenis)
  const qs = q.toString()
  return minta<DataKalenderAlert>(`/api/kalender-alert${qs ? `?${qs}` : ""}`, {}, token)
}


/* ---------- tren per jam (Performance Trend, filter 24 jam) ---------- */
export type TitikJam = { waktu: string; availability: number | null; quality_rate: number | null }

export type DataTrenJam = { dari: string; sampai: string; jam: number; titik: TitikJam[]; label_simulasi?: string }

/** Availability dan Quality Rate per jam, berakhir pada data terakhir yang ada. null = jam itu tidak ada data. */
export function ambilTrenJam(token: string, opsi: { machineId?: number; jam?: number } = {}): Promise<DataTrenJam> {
  const q = new URLSearchParams()
  if (opsi.machineId) q.set("machine_id", String(opsi.machineId))
  if (opsi.jam) q.set("jam", String(opsi.jam))
  const qs = q.toString()
  return minta<DataTrenJam>(`/api/performa-tren${qs ? `?${qs}` : ""}`, {}, token)
}


/* ---------- Priority Action: rincian per mesin, per sparepart, dan per pekerjaan ---------- */
export type AlertPrioritas = { alert_id: number; machine_code: string; severity: string; alert_status: string; created_at: string; title: string | null; category: string | null; alert_type: string | null; assigned_name: string | null }
export type SukuCadangPrioritas = { part_id: number; part_code: string; part_name: string; stock_quantity: number; minimum_stock: number; unit: string | null }
export type PermintaanPrioritas = { request_id: number; maintenance_id: number; wo_number: string | null; machine_code: string; part_code: string; part_name: string; quantity: number; stock_quantity: number; request_status: string }
export type PekerjaanPrioritas = { maintenance_id: number; wo_number?: string | null; machine_code: string; maintenance_type: string | null; description?: string | null; priority?: string | null; maintenance_status: string; scheduled_at: string | null }
export type DowntimePrioritas = { downtime_id: number; machine_code: string; started_at: string; category: string | null; reason: string | null; durasi_jam: number }

/** Tiap blok null bila gagal diambil (mis. peran pengguna tidak punya izin modulnya); kartu tetap jalan dengan blok lain. */
export type DataPrioritas = {
  alert: AlertPrioritas[] | null
  stok: SukuCadangPrioritas[] | null
  permintaan: PermintaanPrioritas[] | null
  pekerjaan: PekerjaanPrioritas[] | null
  downtime: DowntimePrioritas[] | null
}

export const PRIORITAS_KOSONG: DataPrioritas = { alert: null, stok: null, permintaan: null, pekerjaan: null, downtime: null }

export async function ambilDataPrioritas(token: string, machineId?: number): Promise<DataPrioritas> {
  const mid = machineId ? `machine_id=${machineId}` : ""
  const [alert, stok, permintaan, pekerjaan, downtime] = await Promise.allSettled([
    minta<AlertPrioritas[]>(`/api/alerts?limit=500${mid ? `&${mid}` : ""}`, {}, token),
    minta<SukuCadangPrioritas[]>("/api/spare-parts?stok_rendah=true", {}, token),
    minta<PermintaanPrioritas[]>("/api/part-requests", {}, token),
    minta<PekerjaanPrioritas[]>(`/api/maintenance${mid ? `?${mid}` : ""}`, {}, token),
    minta<{ items: DowntimePrioritas[] }>(`/api/downtime?status=berjalan&limit=100${mid ? `&${mid}` : ""}`, {}, token),
  ])
  for (const h of [alert, stok, permintaan, pekerjaan, downtime]) {
    if (h.status === "rejected" && h.reason instanceof GalatApi && h.reason.status === 401) throw h.reason
  }
  const ambil = <T,>(h: PromiseSettledResult<T>): T | null => (h.status === "fulfilled" ? h.value : null)
  return {
    alert: ambil(alert),
    stok: ambil(stok),
    permintaan: ambil(permintaan),
    pekerjaan: ambil(pekerjaan),
    downtime: ambil(downtime)?.items ?? null,
  }
}
/* ---------- manajemen mesin ---------- */
export type RisikoMesin = "RENDAH" | "SEDANG" | "TINGGI" | null
export type KesegaranData = "segar" | "terlambat" | "tidak_tersedia"

/** Satu baris GET /api/machines: data induk mesin plus ringkasan kondisi. */
export type MesinLengkap = {
  machine_id: number
  machine_code: string
  machine_name: string
  machine_type: string
  machine_status: string
  location?: string | null
  plant?: string | null
  area?: string | null
  line?: string | null
  serial_number?: string | null
  description?: string | null
  installation_date?: string | null
  /** Daftar mengirim spesifikasi sebagai teks JSON; detail mengirim objek. */
  specification?: Record<string, unknown> | string | null
  kondisi: { health_status: string | null; health_index: number | null; risk_level: RisikoMesin; prediksi_terakhir: string; simulasi: boolean; rul?: RulMesin } | null
  peringatan_terbuka: number
  kesegaran_data: KesegaranData
}

/** RUL dari prediksi terakhir. Hanya dihitung saat risiko SEDANG atau TINGGI; selain "ok", hari/bawah/atas kosong. */
export type RulMesin = { status: "ok" | "tidak_berlaku" | "tidak_tersedia" | "belum_ada"; hari: number | null; bawah: number | null; atas: number | null }

export const daftarMesinLengkap = (token: string) => minta<MesinLengkap[]>("/api/machines", {}, token)

/** GET /api/machines/{id}: pusat informasi satu mesin. */
export type DetailMesin = Omit<MesinLengkap, "kondisi" | "kesegaran_data"> & {
  specification: Record<string, unknown> | null
  configuration: Record<string, unknown> | null
  konfigurasi_berlaku: Record<string, unknown>
  prediksi_terakhir: { health_status?: string | null; health_index?: number | null; risk_level?: RisikoMesin; predicted_at?: string } | null
  pemeliharaan_berjalan: number
  kesegaran_data: { status: KesegaranData; waktu_data_terakhir: string | null; umur_menit: number | null }
}

export const ambilDetailMesin = (token: string, id: number) => minta<DetailMesin>(`/api/machines/${id}`, {}, token)

export type RiwayatMesin = {
  total: number
  items: { history_id: number; changed_at: string; username: string | null; field: string; old_value: string | null; new_value: string | null }[]
}

export const ambilRiwayatMesin = (token: string, id: number, limit = 100) => minta<RiwayatMesin>(`/api/machines/${id}/history?limit=${limit}`, {}, token)

/** Isi form tambah mesin (POST /api/machines). */
export type MesinBaruData = {
  machine_code: string
  machine_name: string
  machine_type: string
  machine_status: string
  location?: string
  plant?: string
  area?: string
  line?: string
  serial_number?: string
  description?: string
  installation_date?: string
}

/** Isi form ubah mesin (PATCH /api/machines/{id}). Field yang tidak dikirim tidak diubah. */
export type MesinUbahData = Partial<Omit<MesinBaruData, "machine_code" | "machine_type" | "installation_date">> & { specification?: Record<string, unknown> }

export const tambahMesin = (token: string, b: MesinBaruData) =>
  minta<{ machine_id: number }>("/api/machines", { method: "POST", headers: JSON_HEADER, body: JSON.stringify(b) }, token)

export const ubahMesin = (token: string, id: number, b: MesinUbahData) =>
  minta<{ ok: boolean; berubah: string[] }>(`/api/machines/${id}`, { method: "PATCH", headers: JSON_HEADER, body: JSON.stringify(b) }, token)

export type SumberDataMesin = {
  machine_code: string
  aliran_mtconnect: { instance_id: string | null; next_sequence: number | null; updated_at: string | null } | null
  per_asal: Record<string, { jumlah_sinyal: number; jumlah_data: number; nama_sinyal: string[] }>
  kesegaran: { status: KesegaranData; waktu_data_terakhir: string | null; umur_menit: number | null }
  label_simulasi: string
}

export const ambilSumberDataMesin = (token: string, id: number) => minta<SumberDataMesin>(`/api/machines/${id}/data-source`, {}, token)

/* ---------- stabilitas model: pergeseran data live (PSI) ---------- */
export type StatusStabilitas = "stabil" | "waspada" | "perlu_latih_ulang" | "ditahan"
export type AlasanTahan = "luar_jam_operasi" | "data_terlambat" | "data_kurang" | "data_diragukan" | "tanpa_data"
export type TahapModel = "perlu_latih_ulang" | "sedang_dilatih" | "kandidat_diuji" | "aktif"

export type StabilitasModel = {
  machine_code: string
  machine_name: string
  label_simulasi: string
  sekarang_ms: number
  jam_operasi: boolean
  batas: { waspada: number; lewat: number }
  jendela_titik: number
  model: { versi: string; dilatih_pada: string; umur_hari: number; algoritma: string | null; n_fitur: number | null } | null
  /** Skor risiko tiap jendela 4 jam terakhir (dari prediksi model), lama ke baru. */
  jendela: { mulai: string; skor: number; level: string | null }[]
  tersedia: boolean
  status: StatusStabilitas
  alasan_tahan: AlasanTahan | null
  /** PSI gabungan. null saat penilaian ditahan; angka terakhir yang sah ada di psi_terakhir. */
  psi: number | null
  psi_terakhir?: number
  psi_terakhir_ms?: number
  titik_jendela?: number
  porsi_rusak?: number
  porsi_bergeser?: number
  titik_terakhir_ms: number | null
  sinyal: { nama: string; psi: number; bergeser: boolean }[]
  seri: { t: number; psi: number }[]
  alur: {
    tahap: TahapModel
    pelatihan_berjalan: { mulai: string; pemicu: string } | null
    kandidat: { versi: string; dibuat: string } | null
    pelatihan_terakhir: { status: string; pemicu: string; mulai: string; selesai: string | null } | null
    pemeriksaan_terakhir: string | null
    pemeriksaan_berikutnya: string | null
    pemeriksaan_otomatis: boolean
    status_pemeriksaan: string | null
    pemicu_terpicu: string[]
  }
}

/** sejak (epoch ms): hanya titik deret yang lebih baru dari ini, untuk polling ringan tiap detik. */
export const ambilStabilitasModel = (token: string, id: number, detik = 90, sejak?: number) =>
  minta<StabilitasModel>(`/api/machines/${id}/model-stability?detik=${detik}${sejak !== undefined ? `&sejak=${sejak}` : ""}`, {}, token)
/** GET /api/health-forecast: riwayat dan proyeksi Health Index semua mesin. Waktu dalam epoch milidetik. */
export type ProyeksiMesin = {
  machine_id: number
  machine_code: string
  machine_name: string
  tersedia: boolean
  alasan?: string
  /** [ms, nilai] */
  riwayat: [number, number][]
  /** [ms, tengah, bawah, atas] */
  proyeksi: [number, number, number, number][]
  terakhir?: { ms: number; nilai: number }
  kemiringan_per_hari?: number
  menuju_batas?: { batas: number; ms: number; hari: number } | null
}
export type ProyeksiHealth = { mesin: ProyeksiMesin[]; langkah_jam: number; batas: { sehat: number; waspada: number }; terbaru_ms: number | null; catatan: string }

export const ambilProyeksiHealth = (token: string, hari = 30, keDepan = 7) => minta<ProyeksiHealth>(`/api/health-forecast?hari=${hari}&ke_depan=${keDepan}`, {}, token)

/** GET /api/machines/{id}/room-climate: suhu dan kelembapan ruangan untuk JENIS mesin itu (satu ruangan per jenis), beserta deret, pita normal, dan status. */
export type SinyalRuangan =
  | { tersedia: false }
  | {
      tersedia: true
      nilai: number
      unit?: string | null
      waktu_ms: number
      /** [ms, nilai] */
      deret: [number, number][]
      min: number
      maks: number
      rata_rata: number
      normal?: [number, number]
      rata_normal?: number
      status?: "normal" | "perhatian" | "di_luar"
      z?: number
    }
export type IklimRuangan = { machine_code: string; tipe: string; acuan: string; jam: number; tersedia: boolean; suhu: SinyalRuangan; kelembapan: SinyalRuangan; catatan: string }

export const ambilIklimRuangan = (token: string, id: number, jam = 24) => minta<IklimRuangan>(`/api/machines/${id}/room-climate?jam=${jam}`, {}, token)