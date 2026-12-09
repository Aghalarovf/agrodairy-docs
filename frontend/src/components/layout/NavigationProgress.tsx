"use client";

import { Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

export function emitNavigationStart() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("app:navigate-start"));
  }
}

export function NavigationProgress() {
  const t = useTranslations("common");
  const pathname = usePathname();
  const [navigating, setNavigating] = useState(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setNavigating(false);
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
  }, [pathname]);

  useEffect(() => {
    function begin() {
      setNavigating(true);
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      timeoutRef.current = setTimeout(() => setNavigating(false), 15000);
    }

    function handleClick(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

      const anchor = (event.target as HTMLElement | null)?.closest("a");
      if (!anchor) return;
      const href = anchor.getAttribute("href");
      if (!href || anchor.target === "_blank" || anchor.hasAttribute("download")) return;
      if (href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:")) return;
      if (href.startsWith("/api/")) return;

      try {
        const dest = new URL(href, window.location.href);
        if (dest.origin !== window.location.origin) return;
        if (dest.pathname === window.location.pathname && dest.search === window.location.search) return;
        begin();
      } catch {
        return;
      }
    }

    document.addEventListener("click", handleClick, true);
    window.addEventListener("app:navigate-start", begin);
    return () => {
      document.removeEventListener("click", handleClick, true);
      window.removeEventListener("app:navigate-start", begin);
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
  }, []);

  if (!navigating) return null;

  return (
    <>
      <div className="fixed inset-x-0 top-0 z-50 h-1 overflow-hidden bg-brand-100">
        <div className="h-full w-1/3 animate-[navProgress_1.1s_ease-in-out_infinite] rounded-r-full bg-brand-600" />
      </div>
      <div
        role="status"
        aria-live="polite"
        className="fixed inset-0 z-40 flex items-center justify-center bg-white/45 backdrop-blur-[1px]"
      >
        <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3 shadow-lg">
          <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
          <span className="text-sm font-semibold text-slate-800">{t("loading")}</span>
        </div>
      </div>
    </>
  );
}
