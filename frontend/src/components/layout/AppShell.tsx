"use client";

import { FolderClock, LayoutGrid, Loader2, LogOut, MessageSquarePlus, Send, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useEffect, useRef, useState } from "react";

import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { useAuth } from "@/context/AuthContext";
import { useStagedFiles } from "@/context/StagedFilesContext";
import { ApiError, apiRequest } from "@/lib/api";

export function AppShell({ children }: { children: React.ReactNode }) {
  const t = useTranslations();
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading, logout } = useAuth();
  const { clearStagedFiles } = useStagedFiles();
  const [incomingCount, setIncomingCount] = useState(0);
  const pathnameRef = useRef(pathname);
  pathnameRef.current = pathname;

  useEffect(() => {
    if (!loading && !user) {
      router.replace(`/${locale}/login`);
    }
  }, [loading, user, locale, router]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    let stopped = false;
    let timer: ReturnType<typeof setInterval> | null = null;

    async function pollInbox() {
      if (
        stopped ||
        pathnameRef.current.includes("/transfers") ||
        (typeof document !== "undefined" && document.visibilityState !== "visible")
      ) {
        return;
      }
      try {
        const badge = await apiRequest<{ pending_incoming_count: number }>("/transfers/direct/badge");
        if (!cancelled) setIncomingCount(badge.pending_incoming_count);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          stopped = true;
          if (timer) {
            clearInterval(timer);
            timer = null;
          }
        }
      }
    }

    function handleVisibility() {
      if (document.visibilityState === "visible") {
        void pollInbox();
      }
    }

    void pollInbox();
    timer = setInterval(() => void pollInbox(), 12000);
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      cancelled = true;
      stopped = true;
      if (timer) clearInterval(timer);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [user]);

  if (loading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50">
        <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3 shadow-sm">
          <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
          <span className="text-sm font-semibold text-slate-700">{t("common.loading")}</span>
        </div>
      </div>
    );
  }

  const navItems = [
    { href: `/${locale}/dashboard`, label: t("nav.tools"), icon: LayoutGrid, badge: 0 },
    { href: `/${locale}/transfers`, label: t("nav.transfers"), icon: Send, badge: incomingCount },
    { href: `/${locale}/documents`, label: t("nav.documents"), icon: FolderClock, badge: 0 },
    { href: `/${locale}/feedback`, label: t("nav.feedback"), icon: MessageSquarePlus, badge: 0 },
    ...(user.role === "admin"
      ? [{ href: `/${locale}/admin`, label: t("nav.admin"), icon: ShieldCheck, badge: 0 }]
      : []),
  ];

  async function handleLogout() {
    clearStagedFiles();
    await logout();
    router.replace(`/${locale}/login`);
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-14 w-full max-w-[1600px] items-center justify-between gap-3 px-4 sm:px-6 lg:px-12">
          <Link href={`/${locale}/dashboard`} className="flex shrink-0 items-center gap-2.5">
            <img src="/logo.png" alt="AgroDairy" className="h-8 w-auto shrink-0 object-contain" />
            <span className="whitespace-nowrap text-base font-semibold tracking-tight text-slate-900">
              {t("app.title")}
            </span>
          </Link>

          <div className="flex shrink-0 items-center gap-2.5 sm:gap-3">
            <LanguageSwitcher />
            <div className="hidden shrink-0 whitespace-nowrap text-right md:block">
              <div className="text-xs font-semibold text-slate-800">{user.full_name || user.username}</div>
              <div className="text-[11px] text-slate-500">
                {user.role === "admin" ? t("nav.roleAdmin") : t("nav.roleUser")} · {user.auth_source.toUpperCase()}
              </div>
            </div>
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
            >
              <LogOut className="h-3.5 w-3.5 shrink-0" />
              <span className="hidden sm:inline">{t("nav.logout")}</span>
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto w-full max-w-[1600px] px-4 pt-4 sm:px-6 lg:px-12">
        <nav className="rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm">
          <div className="relative grid grid-flow-col auto-cols-fr">
            {(() => {
              const activeIdx = navItems.findIndex((item) => pathname.startsWith(item.href));
              if (activeIdx < 0) return null;
              return (
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-y-0 left-0 rounded-xl bg-brand-600 shadow-sm transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
                  style={{
                    width: `${100 / navItems.length}%`,
                    transform: `translateX(${activeIdx * 100}%)`,
                  }}
                />
              );
            })()}
            {navItems.map((item) => {
              const active = pathname.startsWith(item.href);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  title={item.label}
                  className={`relative z-10 flex h-9 min-w-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-xl px-2.5 text-xs font-semibold transition-colors duration-200 sm:text-[13px] ${
                    active ? "text-white" : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                  {item.badge > 0 && (
                    <span
                      className={`inline-flex h-4 min-w-[16px] shrink-0 items-center justify-center rounded-full px-1 text-[10px] font-bold shadow-sm transition-colors duration-200 ${
                        active ? "bg-white text-brand-700" : "bg-brand-600 text-white"
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </Link>
              );
            })}
          </div>
        </nav>
      </div>

      <main key={pathname} className="animate-tab-panel mx-auto w-full max-w-[1600px] px-4 pb-8 pt-6 sm:px-6 lg:px-12">
        {children}
      </main>
    </div>
  );
}
