import * as React from "react"
import { useEffect, useRef, useState, type FC, type ReactNode } from "react"
import { ChevronDown } from "lucide-react"
import { AnimatePresence, motion } from "framer-motion"

import { cn } from "@/lib/utils"

/**
 * Animated Dropdown (template 21st.dev / emerald-ui), disesuaikan untuk pilihan role di form:
 * - dikontrol lewat value + onChange
 * - tombol bisa selebar form (fullWidth)
 * - menu memakai x: "-50%" dari framer-motion (bukan class -translate-x-1/2), supaya tetap
 *   center di Tailwind v3 karena transform dari framer-motion menimpa class transform Tailwind.
 */

const Button = React.forwardRef<
  HTMLButtonElement,
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: string; size?: string }
>(({ className, variant, size, ...props }, ref) => (
  <button
    ref={ref}
    className={cn(
      "inline-flex items-center justify-center rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50",
      variant === "outline"
        ? "border border-input bg-background hover:bg-accent hover:text-accent-foreground"
        : variant === "ghost"
          ? "hover:bg-accent hover:text-accent-foreground"
          : variant === "link"
            ? "text-primary underline-offset-4 hover:underline"
            : "bg-primary text-primary-foreground hover:bg-primary/90",
      size === "sm" ? "h-9 px-3" : size === "lg" ? "h-11 px-8" : size === "icon" ? "h-10 w-10" : "h-10 px-4 py-2",
      className
    )}
    {...props}
  />
))
Button.displayName = "Button"

function useClickOutside(ref: React.RefObject<HTMLElement | null>, handler: () => void) {
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) handler()
    }
    document.addEventListener("mousedown", handleClickOutside)
    return () => document.removeEventListener("mousedown", handleClickOutside)
  }, [ref, handler])
}

export interface DropdownItem {
  name: string
  value: string
}

interface AnimatedDropdownProps {
  items?: DropdownItem[]
  /** Teks saat belum ada pilihan. */
  text?: string
  value?: string
  onChange?: (value: string) => void
  className?: string
  buttonClassName?: string
  fullWidth?: boolean
  invalid?: boolean
  id?: string
}

const DEMO: DropdownItem[] = [
  { name: "Documentation", value: "documentation" },
  { name: "Components", value: "components" },
  { name: "Examples", value: "examples" },
  { name: "GitHub", value: "github" },
]

export default function AnimatedDropdown({
  items = DEMO,
  text = "Select Option",
  value,
  onChange,
  className,
  buttonClassName,
  fullWidth = false,
  invalid = false,
  id,
}: AnimatedDropdownProps) {
  const [isOpen, setIsOpen] = useState(false)
  const selected = items.find((item) => item.value === value)

  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsOpen(false)
    }
    document.addEventListener("keydown", onKey)
    return () => document.removeEventListener("keydown", onKey)
  }, [isOpen])

  return (
    <OnClickOutside onClickOutside={() => setIsOpen(false)} classes={fullWidth ? "w-full" : undefined}>
      <div
        data-state={isOpen ? "open" : "closed"}
        className={cn("group relative inline-block", fullWidth && "block w-full", className)}
      >
        <Button
          id={id}
          type="button"
          variant="outline"
          aria-haspopup="listbox"
          aria-expanded={isOpen}
          aria-invalid={invalid || undefined}
          onClick={() => setIsOpen(!isOpen)}
          className={cn(
            fullWidth && "w-full justify-between",
            !selected && "text-muted-foreground",
            invalid && "border-destructive",
            buttonClassName
          )}
        >
          <span>{selected ? selected.name : text}</span>
          <motion.div animate={{ rotate: isOpen ? 180 : 0 }} transition={{ duration: 0.2, ease: "easeInOut" }}>
            <ChevronDown className="h-5 w-5" />
          </motion.div>
        </Button>

        <AnimatePresence>
          {isOpen && (
            <motion.div
              role="listbox"
              initial={{ opacity: 0, y: -10, scale: 0.95, x: "-50%" }}
              animate={{ opacity: 1, y: 0, scale: 1, x: "-50%" }}
              exit={{ opacity: 0, y: -10, scale: 0.95, x: "-50%" }}
              transition={{ duration: 0.2, ease: "easeOut" }}
              className={cn(
                "absolute top-[calc(100%+0.5rem)] left-1/2 z-50 w-fit min-w-full",
                "overflow-hidden rounded-md",
                "bg-slate-100 dark:bg-zinc-900",
                "border-2 border-slate-200 dark:border-zinc-800",
                "shadow-lg"
              )}
            >
              <motion.div
                initial="hidden"
                animate="visible"
                variants={{ visible: { transition: { staggerChildren: 0.03 } } }}
              >
                {items.map((item) => (
                  <motion.button
                    key={item.value}
                    type="button"
                    role="option"
                    aria-selected={item.value === value}
                    onClick={() => {
                      onChange?.(item.value)
                      setIsOpen(false)
                    }}
                    variants={{
                      hidden: { opacity: 0, x: -20 },
                      visible: { opacity: 1, x: 0 },
                    }}
                    className={cn(
                      "inline-block w-full px-3 py-2 text-left text-sm",
                      "border-b-2 border-slate-200 last:border-b-0 dark:border-zinc-800",
                      "bg-slate-50 hover:bg-slate-200 dark:bg-zinc-900 dark:hover:bg-zinc-800",
                      "transition-colors duration-150",
                      "text-foreground no-underline",
                      item.value === value && "font-medium"
                    )}
                  >
                    {item.name}
                  </motion.button>
                ))}
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </OnClickOutside>
  )
}

interface Props {
  children: ReactNode
  onClickOutside: () => void
  classes?: string
}

const OnClickOutside: FC<Props> = ({ children, onClickOutside, classes }) => {
  const wrapperRef = useRef<HTMLDivElement>(null)
  useClickOutside(wrapperRef, onClickOutside)
  return (
    <div ref={wrapperRef} className={cn(classes)}>
      {children}
    </div>
  )
}
