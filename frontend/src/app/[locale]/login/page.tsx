"use client";

import { Lock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useRouter, useSearchParams } from "next/navigation";
import React, { useEffect, useState } from "react";

import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { emitNavigationStart } from "@/components/layout/NavigationProgress";
import { useAuth } from "@/context/AuthContext";
import { API_BASE, ApiError, apiRequest } from "@/lib/api";

export default function LoginPage() {
  const t = useTranslations();
  const locale = useLocale();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, login } = useAuth();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [microsoftSsoEnabled, setMicrosoftSsoEnabled] = useState(false);
  const [redirectingSso, setRedirectingSso] = useState(false);

  useEffect(() => {
    if (user) {
      router.replace(`/${user.preferred_locale || locale}/dashboard`);
    }
  }, [user, locale, router]);

  useEffect(() => {
    let cancelled = false;
    apiRequest<{ microsoft_enabled: boolean }>("/auth/sso/config")
      .then((res) => {
        if (!cancelled) setMicrosoftSsoEnabled(Boolean(res.microsoft_enabled));
      })
      .catch(() => {
        if (!cancelled) setMicrosoftSsoEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const ssoErr = searchParams.get("sso_error");
    if (!ssoErr) return;
    if (ssoErr === "account_disabled") {
      setError(t("login.ssoErrorDisabled"));
    } else if (ssoErr === "domain_not_allowed") {
      setError(t("login.ssoErrorDomain"));
    } else if (ssoErr === "microsoft_cancelled") {
      setError(t("login.ssoErrorCancelled"));
    } else {
      setError(t("login.ssoErrorGeneric"));
    }
  }, [searchParams, t]);

  function handleMicrosoftLogin() {
    if (!microsoftSsoEnabled) return;
    setError(null);
    setRedirectingSso(true);
    emitNavigationStart();
    window.location.href = `${API_BASE}/auth/sso/microsoft/login?locale=${encodeURIComponent(locale)}`;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const profile = await login(username.trim(), password);
      emitNavigationStart();
      router.replace(`/${profile.preferred_locale || locale}/dashboard`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("login.error"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-slate-100 via-white to-brand-50 px-4">
      <div className="mb-6 flex w-full max-w-md justify-end">
        <LanguageSwitcher />
      </div>

      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-lg shadow-slate-200/60">
        <div className="mb-6 flex items-center gap-3">
          <img src="/logo.png" alt="AgroDairy" className="h-11 w-auto shrink-0 object-contain" />
          <div>
            <h1 className="text-lg font-bold text-slate-900">{t("app.title")}</h1>
            <p className="text-xs text-slate-500">{t("app.subtitle")}</p>
          </div>
        </div>

        <h2 className="text-base font-semibold text-slate-900">{t("login.heading")}</h2>
        <p className="mt-1 text-xs text-slate-500">{t("login.subheading")}</p>

        {error && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
            {error}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">{t("login.username")}</label>
            <input
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none transition focus:border-brand-600 focus:ring-2 focus:ring-brand-100"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">{t("login.password")}</label>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm outline-none transition focus:border-brand-600 focus:ring-2 focus:ring-brand-100"
            />
          </div>

          <button
            type="submit"
            disabled={submitting || redirectingSso}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:opacity-60"
          >
            <Lock className="h-4 w-4" />
            {submitting ? t("login.submitting") : t("login.submit")}
          </button>
        </form>

        <div className="my-5 flex items-center gap-3">
          <div className="h-px flex-1 bg-slate-200" />
          <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
            {t("login.or")}
          </span>
          <div className="h-px flex-1 bg-slate-200" />
        </div>

        <button
          type="button"
          disabled={!microsoftSsoEnabled || redirectingSso || submitting}
          onClick={handleMicrosoftLogin}
          className={`flex w-full items-center justify-center gap-2.5 rounded-xl border px-4 py-2.5 text-sm font-semibold transition ${
            microsoftSsoEnabled
              ? "border-slate-300 bg-white text-slate-800 shadow-xs hover:border-slate-400 hover:bg-slate-50 disabled:opacity-60"
              : "cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400"
          }`}
        >
          <svg
            viewBox="0 0 21 21"
            className={`h-4 w-4 shrink-0 ${microsoftSsoEnabled ? "" : "opacity-50 grayscale"}`}
            aria-hidden="true"
          >
            <rect x="1" y="1" width="9" height="9" fill="#F25022" />
            <rect x="11" y="1" width="9" height="9" fill="#7FBA00" />
            <rect x="1" y="11" width="9" height="9" fill="#00A4EF" />
            <rect x="11" y="11" width="9" height="9" fill="#FFB900" />
          </svg>
          <span>{redirectingSso ? t("login.submitting") : t("login.microsoftSso")}</span>
        </button>
      </div>
    </div>
  );
}
