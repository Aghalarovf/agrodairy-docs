"use client";

import { AlertTriangle, CheckCircle2, Clock, Lightbulb, MessageSquareWarning, Save, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import type {
  FeedbackCategory,
  FeedbackPriority,
  FeedbackStatus,
  FeedbackTicketListResponse,
  FeedbackTicketOut,
} from "@/lib/types";

interface TicketDraft {
  status: FeedbackStatus;
  priority: FeedbackPriority;
  admin_reply: string;
}

export function AdminTicketManager() {
  const t = useTranslations("feedback");
  const [data, setData] = useState<FeedbackTicketListResponse | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [drafts, setDrafts] = useState<Record<string, TicketDraft>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadTickets = useCallback(async () => {
    const params = new URLSearchParams({ scope: "all" });
    if (statusFilter) params.set("status", statusFilter);
    if (categoryFilter) params.set("category", categoryFilter);
    const res = await apiRequest<FeedbackTicketListResponse>(`/feedback/tickets?${params.toString()}`);
    setData(res);
    setDrafts((prev) => {
      const next: Record<string, TicketDraft> = {};
      for (const item of res.items) {
        next[item.id] = prev[item.id] ?? {
          status: item.status,
          priority: item.priority,
          admin_reply: item.admin_reply ?? "",
        };
      }
      return next;
    });
  }, [statusFilter, categoryFilter]);

  useEffect(() => {
    void loadTickets();
  }, [loadTickets]);

  async function handleSaveTicket(ticket: FeedbackTicketOut) {
    const draft = drafts[ticket.id];
    if (!draft) return;
    setError(null);
    setNotice(null);
    setSavingId(ticket.id);
    try {
      await apiRequest<FeedbackTicketOut>(`/feedback/tickets/${ticket.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: draft.status,
          priority: draft.priority,
          admin_reply: draft.admin_reply,
        }),
      });
      setNotice(`${ticket.ticket_number}: ${t("ticketUpdated")}`);
      await loadTickets();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update ticket");
    } finally {
      setSavingId(null);
    }
  }

  async function handleDeleteTicket(ticket: FeedbackTicketOut) {
    if (!window.confirm(t("confirmDelete"))) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest<void>(`/feedback/tickets/${ticket.id}`, { method: "DELETE" });
      await loadTickets();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete ticket");
    }
  }

  function categoryBadge(cat: FeedbackCategory) {
    if (cat === "bug") {
      return (
        <span className="inline-flex items-center gap-1 rounded-md bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
          <AlertTriangle className="h-3 w-3" />
          {t("cat_bug")}
        </span>
      );
    }
    if (cat === "suggestion") {
      return (
        <span className="inline-flex items-center gap-1 rounded-md bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-sky-700">
          <Lightbulb className="h-3 w-3" />
          {t("cat_suggestion")}
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
        <MessageSquareWarning className="h-3 w-3" />
        {t("cat_complaint")}
      </span>
    );
  }

  function statusBadge(st: FeedbackStatus) {
    const styles: Record<FeedbackStatus, string> = {
      open: "bg-amber-100 text-amber-800",
      in_progress: "bg-sky-100 text-sky-800",
      resolved: "bg-emerald-100 text-emerald-800",
      closed: "bg-slate-200 text-slate-700",
    };
    return (
      <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${styles[st]}`}>
        {t(`status_${st}`)}
      </span>
    );
  }

  return (
    <div className="space-y-5">
      {data && (
        <div className="grid gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold text-slate-500">{t("statTotal")}</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{data.total_count}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold text-amber-600">{t("statOpen")}</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{data.open_count}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold text-sky-600">{t("statInProgress")}</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{data.in_progress_count}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold text-emerald-600">{t("statResolved")}</div>
            <div className="mt-1 text-xl font-bold text-slate-900">{data.resolved_count}</div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label={t("filterStatus")}
          className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-medium"
        >
          <option value="">{t("allStatuses")}</option>
          <option value="open">{t("status_open")}</option>
          <option value="in_progress">{t("status_in_progress")}</option>
          <option value="resolved">{t("status_resolved")}</option>
          <option value="closed">{t("status_closed")}</option>
        </select>

        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          aria-label={t("filterCategory")}
          className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-medium"
        >
          <option value="">{t("allCategories")}</option>
          <option value="bug">{t("cat_bug")}</option>
          <option value="suggestion">{t("cat_suggestion")}</option>
          <option value="complaint">{t("cat_complaint")}</option>
        </select>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {!data || data.items.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          {t("noTickets")}
        </div>
      ) : (
        <div className="space-y-4">
          {data.items.map((ticket) => {
            const draft = drafts[ticket.id] ?? {
              status: ticket.status,
              priority: ticket.priority,
              admin_reply: ticket.admin_reply ?? "",
            };
            return (
              <div key={ticket.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-bold text-slate-500">{ticket.ticket_number}</span>
                      {categoryBadge(ticket.category)}
                      {statusBadge(ticket.status)}
                      {ticket.page_context && (
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          {ticket.page_context}
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-bold text-slate-900">{ticket.subject}</h3>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                      <span className="font-semibold text-slate-700">
                        {ticket.author_full_name} ({ticket.author_username})
                      </span>
                      {ticket.author_email && <span>· {ticket.author_email}</span>}
                      <span className="inline-flex items-center gap-1">
                        · <Clock className="h-3 w-3" /> {new Date(ticket.created_at).toLocaleString()}
                      </span>
                      {ticket.handled_by && (
                        <span>
                          · {t("handledBy")}: <strong>{ticket.handled_by}</strong>
                        </span>
                      )}
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => void handleDeleteTicket(ticket)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    {t("deleteTicket")}
                  </button>
                </div>

                <p className="mt-3 whitespace-pre-wrap rounded-xl bg-slate-50 p-3.5 text-xs leading-relaxed text-slate-700">
                  {ticket.message}
                </p>

                <div className="mt-4 grid gap-3 border-t border-slate-100 pt-4 md:grid-cols-[160px_140px_1fr_auto] md:items-end">
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold text-slate-600">Status</label>
                    <select
                      value={draft.status}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [ticket.id]: { ...draft, status: e.target.value as FeedbackStatus },
                        }))
                      }
                      className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-xs font-medium"
                    >
                      <option value="open">{t("status_open")}</option>
                      <option value="in_progress">{t("status_in_progress")}</option>
                      <option value="resolved">{t("status_resolved")}</option>
                      <option value="closed">{t("status_closed")}</option>
                    </select>
                  </div>

                  <div>
                    <label className="mb-1 block text-[11px] font-semibold text-slate-600">{t("priorityLabel")}</label>
                    <select
                      value={draft.priority}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [ticket.id]: { ...draft, priority: e.target.value as FeedbackPriority },
                        }))
                      }
                      className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-xs font-medium"
                    >
                      <option value="low">{t("prio_low")}</option>
                      <option value="medium">{t("prio_medium")}</option>
                      <option value="high">{t("prio_high")}</option>
                    </select>
                  </div>

                  <div>
                    <label className="mb-1 block text-[11px] font-semibold text-slate-600">{t("adminReplyLabel")}</label>
                    <input
                      type="text"
                      placeholder={t("adminReplyPlaceholder")}
                      value={draft.admin_reply}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [ticket.id]: { ...draft, admin_reply: e.target.value },
                        }))
                      }
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                    />
                  </div>

                  <button
                    type="button"
                    disabled={savingId === ticket.id}
                    onClick={() => void handleSaveTicket(ticket)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {savingId === ticket.id ? t("savingTicket") : t("saveTicket")}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
