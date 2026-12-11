import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { motion } from "framer-motion";
import { cn } from "@/lib/utils";
import { ChevronDown, Check } from "lucide-react";

export interface PilihanMorph {
  value: string;
  label: string;
}

type Props = {
  /** Judul kecil di bagian atas daftar saat dibuka. */
  judul: string;
  value: string;
  onChange: (value: string) => void;
  pilihan: PilihanMorph[];
  /** Ikon di kiri teks saat tertutup. */
  ikon?: ReactNode;
};

/**
 * Dropdown dengan desain dan gerak yang sama dengan pemilih bahasa (LanguageSelector).
 * Perbedaannya hanya di penempatan: daftar yang terbuka melayang di atas halaman (rata kanan),
 * jadi tidak menggeser tombol lain di sebelahnya.
 */
export const MorphSelect = ({ judul, value, onChange, pilihan, ikon }: Props) => {
  const selected = pilihan.find((p) => p.value === value) ?? pilihan[0];
  const [open, setOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const idPil = useId();

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  return (
    <div className="relative inline-block" ref={dropdownRef}>
      {/* Penjaga ukuran: sama dengan tombol tertutup, supaya letak tombol lain tidak bergeser saat daftar dibuka. */}
      <div aria-hidden className="invisible rounded-full border p-0.5">
        <span className="flex items-center gap-2 px-2.5 py-1 text-xs font-medium">
          {ikon}
          <span>{selected?.label}</span>
          <ChevronDown className="h-3.5 w-3.5" />
        </span>
      </div>

      <div className="absolute right-0 top-0 z-40">
        {/* Morphing Container */}
        <motion.div
          layout
          transition={{
            type: "spring",
            stiffness: 400,
            damping: 30,
          }}
          className={cn(
            "overflow-hidden border border-gray-200/80 dark:border-neutral-700/80",
            "bg-white/80 dark:bg-neutral-900/85 backdrop-blur-xl shadow-md",
            open ? "w-56 rounded-2xl p-1.5" : "w-auto rounded-full p-0.5"
          )}
        >
          {/* Closed View: Trigger */}
          {!open ? (
            <motion.button
              layout="position"
              key="trigger"
              type="button"
              onClick={() => setOpen(true)}
              className="flex items-center gap-2 px-2.5 py-1 text-xs font-medium text-gray-800 dark:text-neutral-200 hover:text-black dark:hover:text-white transition-colors"
            >
              {ikon}
              <span className="whitespace-nowrap">{selected?.label}</span>
              <ChevronDown className="h-3.5 w-3.5 text-gray-500 transition-transform" />
            </motion.button>
          ) : (
            /* Open View: Menu List */
            <motion.div
              key="menu"
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.96 }}
              transition={{ duration: 0.15 }}
              className="flex flex-col gap-0.5 max-h-64 overflow-y-auto pr-1 [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-track]:bg-transparent [&::-webkit-scrollbar-thumb]:bg-gray-300 dark:[&::-webkit-scrollbar-thumb]:bg-neutral-700 [&::-webkit-scrollbar-thumb]:rounded-full hover:[&::-webkit-scrollbar-thumb]:bg-gray-400 dark:hover:[&::-webkit-scrollbar-thumb]:bg-neutral-600 [scrollbar-width:thin] [scrollbar-color:rgba(156,163,175,0.5)_transparent]"
            >
              <div className="flex items-center justify-between px-3 py-1.5 mb-1 border-b border-gray-100 dark:border-neutral-800 text-xs font-semibold tracking-wide text-gray-400 dark:text-neutral-500 uppercase">
                <span>{judul}</span>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
                >
                  ✕
                </button>
              </div>

              {pilihan.map((p) => {
                const isSelected = selected?.value === p.value;
                return (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => {
                      onChange(p.value);
                      setOpen(false);
                    }}
                    className={cn(
                      "group relative flex items-center gap-2.5 w-full px-3 py-2 text-sm rounded-lg text-left transition-all",
                      isSelected
                        ? "text-primary font-medium"
                        : "text-gray-700 dark:text-neutral-300 hover:bg-black/5 dark:hover:bg-white/5"
                    )}
                  >
                    {/* Active highlight pill */}
                    {isSelected && (
                      <motion.div
                        layoutId={`active-pill-${idPil}`}
                        className="absolute inset-0 bg-primary/10 rounded-lg -z-10"
                        transition={{ type: "spring", stiffness: 400, damping: 30 }}
                      />
                    )}

                    <span className="flex-1">{p.label}</span>

                    {isSelected && (
                      <motion.div
                        initial={{ scale: 0, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        transition={{ type: "spring", stiffness: 500, damping: 25 }}
                      >
                        <Check className="h-4 w-4 text-primary" />
                      </motion.div>
                    )}
                  </button>
                );
              })}
            </motion.div>
          )}
        </motion.div>
      </div>
    </div>
  );
};