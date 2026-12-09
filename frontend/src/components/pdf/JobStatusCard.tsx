"use client";

import { AlertCircle, CheckCircle2, Clock, Download, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { documentDownloadUrl } from "@/lib/api";
import type { JobOut } from "@/lib/types";

export function JobStatusCard({ job }: { job: JobOut }) {
  const t = useTranslations("job");

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          {job.status === "queued" && <Clock className="h-6 w-6 text-amber-500" />}
          {job.status === "processing" && <Loader2 className="h-6 w-6 animate-spin text-brand-600" />}
          {job.status === "completed" && <CheckCircle2 className="h-6 w-6 text-emerald-600" />}
          {job.status === "failed" && <AlertCircle className="h-6 w-6 text-rose-600" />}

          <div>
            <p className="text-sm font-semibold text-slate-900">
              {job.status === "queued" && t("queued")}
              {job.status === "processing" && t("processing")}
              {job.status === "completed" && t("completed")}
              {job.status === "failed" && `${t("failed")}: ${job.error_message || ""}`}
            </p>
            <div className="mt-0.5 flex flex-wrap gap-3 text-xs text-slate-500">
              {job.status === "queued" && job.queue_position && (
                <span>{t("queuePosition", { pos: job.queue_position })}</span>
              )}
              {job.active_global_jobs !== null && job.max_global_concurrency !== null && (
                <span>
                  {t("activeSlots", {
                    active: job.active_global_jobs,
                    max: job.max_global_concurrency,
                  })}
                </span>
              )}
            </div>
          </div>
        </div>

        {job.status === "completed" && job.output_document_id && (
          <a
            href={documentDownloadUrl(job.output_document_id)}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700"
          >
            <Download className="h-4 w-4" />
            {t("download")}
          </a>
        )}
      </div>
    </div>
  );
}
