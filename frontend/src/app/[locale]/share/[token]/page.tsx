"use client";

import { AlertCircle, Download, FileLock2, Loader2, ShieldCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useParams } from "next/navigation";
import React, { useEffect, useState } from "react";

import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { ApiError, apiRequest, formatBytes, transferDownloadUrl } from "@/lib/api";
import type { TransferPublicInfo } from "@/lib/types";

export default function ShareDownloadPage() {
  const params = useParams<{ token: string }>();
  const token = params.token;
  const t = useTranslations("transfers");
  const tApp = useTranslations("app");
  const tCommon = useTranslations("common");
  const locale = useLocale();

  const [info, setInfo] = useState<TransferPublicInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      setAuthRequired(false);
      try {
        const res = await apiRequest<TransferPublicInfo>(`/transfers/share/${encodeURIComponent(token)}`);
        setInfo(res);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setAuthRequired(true);
        } else {
          setError(t("expiredError"));
        }
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, [token, t]);

  async function handleDownload(e: React.FormEvent) {
    e.preventDefault();
    if (!info) return;
    setError(null);
    setDownloading(true);

    try {
      if (info.has_password) {
        const verifyForm = new FormData();
        verifyForm.append("password", password);
        await apiRequest(`/transfers/share/${encodeURIComponent(token)}/verify`, {
          method: "POST",
          body: verifyForm,
        });
      }

      // Stream directly through the browser download manager so 2 GB files never buffer in JS RAM.
      const nativeForm = document.createElement("form");
      nativeForm.method = "POST";
      nativeForm.action = transferDownloadUrl(token);
      nativeForm.style.display = "none";
      if (password) {
        const pwdInput = document.createElement("input");
        pwdInput.type = "hidden";
        pwdInput.name = "password";
        pwdInput.value = password;
        nativeForm.appendChild(pwdInput);
      }
      document.body.appendChild(nativeForm);
      nativeForm.submit();
      nativeForm.remove();

      const remaining = Math.max(0, info.remaining_downloads - 1);
      setInfo({ ...info, remaining_downloads: remaining });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-slate-100 via-white to-brand-50 px-4">
      <div className="mb-5 flex w-full max-w-lg items-center justify-between">
        <div className="flex items-center gap-2.5">
          <img src="/logo.png" alt="AgroDairy" className="h-8 w-auto object-contain" />
          <span className="text-sm font-bold text-slate-800">{tApp("title")}</span>
        </div>
        <LanguageSwitcher />
      </div>

      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-8 shadow-lg">
        {loading ? (
          <div className="flex items-center justify-center gap-2.5 py-10 text-sm text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
            <span>{tCommon("loading")}</span>
          </div>
        ) : authRequired ? (
          <div className="space-y-4 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-amber-100 text-amber-700">
              <FileLock2 className="h-6 w-6" />
            </div>
            <p className="text-sm font-semibold text-slate-800">{t("signInRequired")}</p>
            <Link
              href={`/${locale}/login`}
              className="inline-flex rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700"
            >
              {t("goLogin")}
            </Link>
          </div>
        ) : !info ? (
          <div className="space-y-3 text-center">
            <AlertCircle className="mx-auto h-10 w-10 text-rose-500" />
            <p className="text-sm font-medium text-slate-700">{error || t("expiredError")}</p>
          </div>
        ) : (
          <form onSubmit={(e) => void handleDownload(e)} className="space-y-5">
            <div className="flex items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-100 text-brand-700">
                <ShieldCheck className="h-6 w-6" />
              </div>
              <div>
                <h1 className="text-lg font-bold text-slate-900">{t("shareHeading")}</h1>
                <p className="text-xs text-slate-500">
                  {t("sender")}: {info.sender_name}
                </p>
              </div>
            </div>

            <div className="space-y-1.5 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
              <div className="truncate font-semibold text-slate-900">{info.display_name}</div>
              <div className="flex flex-wrap gap-4 text-xs text-slate-600">
                <span>{formatBytes(info.size_bytes)}</span>
                <span>
                  {t("remaining")}: {info.remaining_downloads}
                </span>
                <span>
                  {t("expires")}: {new Date(info.expires_at).toLocaleString()}
                </span>
              </div>
              {info.note && <p className="pt-1 text-xs text-slate-700">{info.note}</p>}
            </div>

            {info.has_password && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("enterPassword")}</label>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                />
              </div>
            )}

            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={downloading || info.remaining_downloads === 0}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-50"
            >
              {downloading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
              {downloading ? t("downloading") : t("downloadNow")}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
