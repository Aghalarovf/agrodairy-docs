"use client";

import { Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";

export default function LocaleLoading() {
  const t = useTranslations("common");
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50">
      <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-6 py-4 shadow-sm">
        <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
        <span className="text-sm font-semibold text-slate-700">{t("loading")}</span>
      </div>
    </div>
  );
}
