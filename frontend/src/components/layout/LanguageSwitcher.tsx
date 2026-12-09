"use client";

import { useLocale } from "next-intl";
import { usePathname, useRouter } from "next/navigation";

import { emitNavigationStart } from "@/components/layout/NavigationProgress";
import { useAuth } from "@/context/AuthContext";
import { apiRequest } from "@/lib/api";

const LOCALES = ["az", "en", "ru"] as const;

export function LanguageSwitcher() {
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useAuth();

  async function switchTo(nextLocale: (typeof LOCALES)[number]) {
    if (nextLocale === locale) return;
    if (user) {
      try {
        await apiRequest("/auth/me/locale", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ locale: nextLocale }),
        });
      } catch {
        // non-blocking preference sync
      }
    }
    const segments = pathname.split("/");
    if (segments.length > 1 && LOCALES.includes(segments[1] as (typeof LOCALES)[number])) {
      segments[1] = nextLocale;
    } else {
      segments.splice(1, 0, nextLocale);
    }
    emitNavigationStart();
    router.push(segments.join("/") || `/${nextLocale}`);
  }

  return (
    <div className="grid grid-cols-3 rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
      {LOCALES.map((loc) => (
        <button
          key={loc}
          type="button"
          onClick={() => void switchTo(loc)}
          className={`w-9 rounded-md py-1 text-center uppercase transition ${
            locale === loc
              ? "bg-white text-brand-700 shadow-sm"
              : "text-slate-600 hover:text-slate-900"
          }`}
        >
          {loc}
        </button>
      ))}
    </div>
  );
}
