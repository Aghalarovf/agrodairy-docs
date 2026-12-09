"use client";

import { Check, Copy, Mail, Pencil, Save, X } from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import type { FeedbackConfigResponse } from "@/lib/types";

interface FeedbackEmailCardProps {
  config: FeedbackConfigResponse | null;
  isAdmin: boolean;
  onUpdated: (next: FeedbackConfigResponse) => void;
}

export function FeedbackEmailCard({ config, isAdmin, onUpdated }: FeedbackEmailCardProps) {
  const t = useTranslations("feedback");
  const [editing, setEditing] = useState(false);
  const [draftEmail, setDraftEmail] = useState(config?.feedback_email ?? "");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (config) {
      setDraftEmail(config.feedback_email);
    }
  }, [config]);

  async function handleCopy() {
    if (!config?.feedback_email) return;
    try {
      await navigator.clipboard.writeText(config.feedback_email);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setSaving(true);
    try {
      const res = await apiRequest<FeedbackConfigResponse>("/feedback/config", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ feedback_email: draftEmail.trim() }),
      });
      onUpdated(res);
      setEditing(false);
      setNotice(t("emailUpdated"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update email");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
            <Mail className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-slate-900">{t("emailTitle")}</h2>
            <p className="mt-0.5 text-xs text-slate-500">{t("emailHint")}</p>
            {!editing && config && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <a
                  href={`mailto:${config.feedback_email}`}
                  className="font-mono text-sm font-semibold text-brand-700 hover:underline"
                >
                  {config.feedback_email}
                </a>
                {config.updated_at && (
                  <span className="text-[11px] text-slate-400">
                    · {t("emailLastUpdated")}: {new Date(config.updated_at).toLocaleString()}
                    {config.updated_by ? ` (${config.updated_by})` : ""}
                  </span>
                )}
              </div>
            )}
          </div>
        </div>

        {!editing && config && (
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={`mailto:${config.feedback_email}`}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
            >
              <Mail className="h-3.5 w-3.5" />
              {t("sendEmail")}
            </a>
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? t("copied") : t("copyEmail")}
            </button>
            {isAdmin && (
              <button
                type="button"
                onClick={() => {
                  setEditing(true);
                  setError(null);
                  setNotice(null);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                <Pencil className="h-3.5 w-3.5" />
                {t("editEmail")}
              </button>
            )}
          </div>
        )}
      </div>

      {editing && (
        <form onSubmit={(e) => void handleSave(e)} className="mt-4 flex flex-wrap items-center gap-2.5 border-t border-slate-100 pt-4">
          <input
            type="email"
            required
            value={draftEmail}
            onChange={(e) => setDraftEmail(e.target.value)}
            className="min-w-[260px] flex-1 rounded-xl border border-slate-300 px-3.5 py-2 text-sm font-mono focus:border-brand-600 focus:outline-none"
          />
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Save className="h-3.5 w-3.5" />
            {t("saveEmail")}
          </button>
          <button
            type="button"
            onClick={() => {
              setEditing(false);
              setDraftEmail(config?.feedback_email ?? "");
              setError(null);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <X className="h-3.5 w-3.5" />
            {t("cancel")}
          </button>
        </form>
      )}

      {error && (
        <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-medium text-emerald-700">
          {notice}
        </div>
      )}
    </div>
  );
}
