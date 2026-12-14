"use client";

import { Download, FileText, Loader2, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/layout/AppShell";
import { apiRequest, documentDownloadUrl, formatBytes } from "@/lib/api";
import type { DocumentListResponse } from "@/lib/types";

export default function DocumentsPage() {
  const t = useTranslations("documents");
  const tCommon = useTranslations("common");
  const [data, setData] = useState<DocumentListResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiRequest<DocumentListResponse>("/documents");
      setData(res);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleDelete(id: string) {
    await apiRequest(`/documents/${id}`, { method: "DELETE" });
    await load();
  }

  const pct = data ? Math.min(100, Math.round((data.total_bytes / Math.max(1, data.max_bytes)) * 100)) : 0;

  return (
    <AppShell>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("heading")}</h1>
          <p className="mt-1 text-sm text-slate-600">{t("subheading")}</p>
        </div>

        {data && (
          <div className="w-64 rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
            <div className="flex justify-between text-xs font-medium text-slate-600">
              <span>{t("storageUsage")}</span>
              <span>
                {formatBytes(data.total_bytes)} / {formatBytes(data.max_bytes)}
              </span>
            </div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100">
              <div className="h-full bg-brand-600 transition-all" style={{ width: `${pct}%` }} />
            </div>
          </div>
        )}
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <div className="flex items-center justify-center gap-2.5 px-6 py-16 text-sm text-slate-500">
            <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
            <span>{tCommon("loading")}</span>
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="px-6 py-16 text-center text-sm text-slate-500">{t("empty")}</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-5 py-3">{t("name")}</th>
                  <th className="px-5 py-3">{t("tool")}</th>
                  <th className="px-5 py-3">{t("size")}</th>
                  <th className="px-5 py-3">{t("pages")}</th>
                  <th className="px-5 py-3">{t("created")}</th>
                  <th className="px-5 py-3 text-right">{t("actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((doc) => (
                  <tr key={doc.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-3.5 font-medium text-slate-900">
                      <div className="flex items-center gap-2">
                        <FileText className="h-4 w-4 shrink-0 text-brand-600" />
                        <span className="max-w-xs truncate">{doc.display_name}</span>
                        {doc.save_to_storage && doc.file_available && (
                          <span className="shrink-0 rounded-md border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                            {t("savedBadge")}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                        {doc.tool}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-slate-600">{formatBytes(doc.size_bytes)}</td>
                    <td className="px-5 py-3.5 text-slate-600">{doc.page_count ?? "—"}</td>
                    <td className="px-5 py-3.5 text-xs text-slate-500">
                      {new Date(doc.created_at).toLocaleString()}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        {doc.save_to_storage && doc.file_available ? (
                          <a
                            href={documentDownloadUrl(doc.id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-brand-50 px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-100"
                          >
                            <Download className="h-3.5 w-3.5" />
                            {t("download")}
                          </a>
                        ) : (
                          <span className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-500">
                            {t("metadataOnly")}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleDelete(doc.id)}
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          title={t("delete")}
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </AppShell>
  );
}
