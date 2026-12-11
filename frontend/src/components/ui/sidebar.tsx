"use client";

import { cn } from "@/lib/utils";
import { ScrollArea } from "@/components/ui/scroll-area";
import { motion } from "framer-motion";
import { Badge } from "@/components/ui/badge"
import {
  ChevronsUpDown,
  LogOut,
  UserCog,
} from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Fragment, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Separator } from "@/components/ui/separator";
import { MENU } from "@/lib/menu";
import { useBahasa } from "@/lib/bahasa";
import type { Sesi } from "@/lib/api";

const sidebarVariants = {
  open: {
    width: "15rem",
  },
  closed: {
    width: "3.05rem",
  },
};

const contentVariants = {
  open: { display: "block", opacity: 1 },
  closed: { display: "block", opacity: 1 },
};

const variants = {
  open: {
    x: 0,
    opacity: 1,
    transition: {
      x: { stiffness: 1000, velocity: -100 },
    },
  },
  closed: {
    x: -20,
    opacity: 0,
    transition: {
      x: { stiffness: 100 },
    },
  },
};

const transitionProps = {
  type: "tween",
  ease: "easeOut",
  duration: 0.2,
  staggerChildren: 0.1,
};

const staggerVariants = {
  open: {
    transition: { staggerChildren: 0.03, delayChildren: 0.02 },
  },
};

function inisial(nama: string) {
  return nama
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((k) => k[0]!.toUpperCase())
    .join("");
}

type Props = {
  sesi: Sesi;
  aktif: string;
  onPilih: (id: string) => void;
  onKeluar: () => void;
};

export function SessionNavBar({ sesi, aktif, onPilih, onKeluar }: Props) {
  const { t } = useBahasa();
  const [isCollapsed, setIsCollapsed] = useState(true);
  const bisaKelolaAkun = sesi.izin.includes("admin.lihat");
  // Menu yang tampil mengikuti izin role. Kelompok yang kosong tidak ditampilkan.
  const kelompok = MENU.map((g) => ({ judul: g.judul, items: g.items.filter((m) => sesi.izin.includes(m.izin)) })).filter((g) => g.items.length > 0);
  return (
    <motion.div
      className={cn(
        "sidebar fixed left-0 z-40 h-full shrink-0 border-r fixed",
      )}
      initial={isCollapsed ? "closed" : "open"}
      animate={isCollapsed ? "closed" : "open"}
      variants={sidebarVariants}
      transition={transitionProps}
      onMouseEnter={() => setIsCollapsed(false)}
      onMouseLeave={() => setIsCollapsed(true)}
    >
      <motion.div
        className={`relative z-40 flex text-muted-foreground h-full shrink-0 flex-col border-r border-border bg-card transition-all`}
        variants={contentVariants}
      >
        <motion.ul variants={staggerVariants} className="flex h-full flex-col">
          <div className="flex grow flex-col items-center">
            <div className="flex h-[54px] w-full shrink-0  border-b p-2">
              <div className=" mt-[1.5px] flex w-full">
                <DropdownMenu modal={false}>
                  <DropdownMenuTrigger className="w-full" asChild>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="flex w-fit items-center gap-2  px-2" 
                    >
                      <Avatar className='rounded size-4'>
                        <AvatarFallback>S</AvatarFallback>
                      </Avatar>
                      <motion.li
                        variants={variants}
                        className="flex w-fit items-center gap-2"
                      >
                        {!isCollapsed && (
                          <>
                            <p className="text-sm font-medium  ">
                              {"SIGAP"}
                            </p>
                            <ChevronsUpDown className="h-4 w-4 text-muted-foreground/50" />
                          </>
                        )}
                      </motion.li>
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start">
                    <p className="max-w-[14rem] px-2 py-1.5 text-xs text-muted-foreground">
                      {t("sidebar.deskripsi")}
                    </p>
                    {bisaKelolaAkun && (
                      <>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          className="flex items-center gap-2"
                          onSelect={() => onPilih("admin")}
                        >
                          <UserCog className="h-4 w-4" /> {t("sidebar.pengajuan")}
                        </DropdownMenuItem>
                      </>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>

            <div className=" flex h-full w-full flex-col">
              <div className="flex grow flex-col gap-4">
                <ScrollArea className="h-16 grow p-2">
                  <div className={cn("flex w-full flex-col gap-1")}>
                    {kelompok.map((k, i) => (
                      <Fragment key={i}>
                        {i > 0 && <Separator className="my-1.5 w-full" />}
                        <div className="flex h-5 w-full items-end px-2">
                          <motion.li variants={variants}>
                            {!isCollapsed && (
                              <p className="whitespace-nowrap text-xs font-normal uppercase tracking-wider text-muted-foreground/70">
                                {t(k.judul)}
                              </p>
                            )}
                          </motion.li>
                        </div>
                        {k.items.map((m) => {
                          const Ikon = m.ikon;
                          return (
                            <a
                              key={m.id}
                              href={`#${m.id}`}
                              onClick={(e) => {
                                e.preventDefault();
                                onPilih(m.id);
                              }}
                              className={cn(
                                "flex h-7 w-full flex-row items-center rounded-md px-2 py-1   transition hover:bg-muted hover:text-primary",
                                aktif === m.id && "bg-primary/15 text-primary",
                              )}
                            >
                              <Ikon className="h-4 w-4 shrink-0" />{" "}
                              <motion.li variants={variants}>
                                {!isCollapsed && (
                                  <div className="ml-2 flex items-center  gap-2">
                                    <p className="whitespace-nowrap text-sm font-medium">{t(`menu.${m.id}`)}</p>
                                    {m.badge && (
                                      <Badge
                                        className={cn(
                                          "flex h-fit w-fit items-center gap-1.5 rounded border-none bg-[#6d4aff]/20 px-1.5 text-[#a78bfa]",
                                        )}
                                        variant="outline"
                                      >
                                        {t(m.badge)}
                                      </Badge>
                                    )}
                                  </div>
                                )}
                              </motion.li>
                            </a>
                          );
                        })}
                      </Fragment>
                    ))}
                  </div>
                </ScrollArea>
              </div>
              <div className="flex flex-col p-2">
                <div>
                  <DropdownMenu modal={false}>
                    <DropdownMenuTrigger className="w-full">
                      <div className="flex h-8 w-full flex-row items-center gap-2 rounded-md px-2 py-1.5  transition hover:bg-muted hover:text-primary">
                        <Avatar className="size-4">
                          <AvatarFallback>
                            {inisial(sesi.full_name).slice(0, 1)}
                          </AvatarFallback>
                        </Avatar>
                        <motion.li
                          variants={variants}
                          className="flex w-full items-center gap-2"
                        >
                          {!isCollapsed && (
                            <>
                              <p className="truncate text-sm font-medium">{sesi.full_name}</p>
                              <ChevronsUpDown className="ml-auto h-4 w-4 shrink-0 text-muted-foreground/50" />
                            </>
                          )}
                        </motion.li>
                      </div>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent sideOffset={5}>
                      <div className="flex flex-row items-center gap-2 p-2">
                        <Avatar className="size-6">
                          <AvatarFallback>
                            {inisial(sesi.full_name)}
                          </AvatarFallback>
                        </Avatar>
                        <div className="flex flex-col text-left">
                          <span className="text-sm font-medium">
                            {sesi.full_name}
                          </span>
                          <span className="line-clamp-1 text-xs text-muted-foreground">
                            {sesi.role_tampil}
                          </span>
                        </div>
                      </div>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        className="flex items-center gap-2"
                        onSelect={onKeluar}
                      >
                        <LogOut className="h-4 w-4" /> {t("sidebar.keluar")}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              </div>
            </div>
          </div>
        </motion.ul>
      </motion.div>
    </motion.div>
  );
}