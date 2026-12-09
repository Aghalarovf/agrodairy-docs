"use client";

import { AlertTriangle, CheckCircle2, Clock, Lightbulb, MessageSquarePlus, MessageSquareWarning, Send } from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useCallback, useEffect, useState } from "react";

import { AdminTicketManager } from "@/components/feedback/AdminTicketManager";
import { FeedbackEmailCard } from "@/components/feedback/FeedbackEmailCard";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/context/AuthContext";
import { ApiError, apiRequest } from "@/lib/api";
import type {
  FeedbackCategory,
  FeedbackConfigResponse,
  FeedbackPriority,
  FeedbackStatus,
  FeedbackTicketListResponse,
  FeedbackTicketOut,
} from "@/lib/types";

const MODULE_OPTIONS = [
  "PDF Merge / Split",
  "PDF Editor / Organize",
  "Image & PDF Converter",
  "PDF Security",
  "Office Document Converter",
  "OCR",
  "Sanitizer",
  "File Transfer",
  "Auth / Profile",
];

export default function FeedbackPage() {
  const t = useTranslations("feedback");
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";

  const [adminView, setAdminView] = useState<"manage" | "mine">("manage");
  const [config, setConfig] = useState<FeedbackConfigResponse | null>(null);
  const [myTickets, setMyTickets] = useState<FeedbackTicketListResponse | null>(null);

  const [category, setCategory] = useState<FeedbackCategory>("bug");
  const [priority, setPriority] = useState<FeedbackPriority>("medium");
  const [pageContext, setPageContext] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [createdTicketNum, setCreatedTicketNum] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadFeedback = useCallback(async () => {
    const [cfg, tickets] = await Promise.all([
      apiRequest<FeedbackConfigResponse>("/feedback/config"),
      apiRequest<FeedbackTicketListResponse>("/feedback/tickets?scope=mine"),
    ]);
    setConfig(cfg);
    setMyTickets(tickets);
  }, []);

  useEffect(() => {
    if (user) {
      void loadFeedback();
    }
  }, [user, loadFeedback]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setCreatedTicketNum(null);
    setSubmitting(true);
    try {
      const created = await apiRequest<FeedbackTicketOut>("/feedback/tickets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          category,
          priority,
          subject: subject.trim(),
          message: message.trim(),
          page_context: pageContext || null,
        }),
      });
      setSubject("");
      setMessage("");
      setPageContext("");
      setCreatedTicketNum(created.ticket_number);
      await loadFeedback();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to submit ticket");
    } finally {
      setSubmitting(false);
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
    <AppShell>
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-slate-900">{t("heading")}</h1>
        <p className="mt-1 text-sm text-slate-500">{t("subtitle")}</p>
      </div>

      <div className="mb-6">
        <FeedbackEmailCard config={config} isAdmin={Boolean(isAdmin)} onUpdated={setConfig} />
      </div>

      {isAdmin && (
        <div className="mb-6 grid w-full max-w-xl grid-cols-2 gap-1.5 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm">
          <button
            type="button"
            onClick={() => setAdminView("manage")}
            className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
              adminView === "manage" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            <span className="truncate">{t("tabManageAll")}</span>
          </button>
          <button
            type="button"
            onClick={() => setAdminView("mine")}
            className={`flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition sm:text-sm ${
              adminView === "mine" ? "bg-brand-600 text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            <span className="truncate">{t("tabMyAndNew")}</span>
          </button>
        </div>
      )}

      {isAdmin && adminView === "manage" ? (
        <AdminTicketManager />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[420px_1fr]">
          <form onSubmit={(e) => void handleSubmit(e)} className="h-fit rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-4 flex items-center gap-2">
              <MessageSquarePlus className="h-5 w-5 text-brand-600" />
              <h2 className="text-base font-bold text-slate-900">{t("newTicketTitle")}</h2>
            </div>

            {error && (
              <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
                {error}
              </div>
            )}
            {createdTicketNum && (
              <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-700">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>
                  {t("ticketCreated")}: <strong className="font-mono">{createdTicketNum}</strong>
                </span>
              </div>
            )}

            <div className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("categoryLabel")}</label>
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value as FeedbackCategory)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-medium"
                  >
                    <option value="bug">{t("cat_bug")}</option>
                    <option value="suggestion">{t("cat_suggestion")}</option>
                    <option value="complaint">{t("cat_complaint")}</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("priorityLabel")}</label>
                  <select
                    value={priority}
                    onChange={(e) => setPriority(e.target.value as FeedbackPriority)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-medium"
                  >
                    <option value="low">{t("prio_low")}</option>
                    <option value="medium">{t("prio_medium")}</option>
                    <option value="high">{t("prio_high")}</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("moduleLabel")}</label>
                <select
                  value={pageContext}
                  onChange={(e) => setPageContext(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-medium"
                >
                  <option value="">{t("moduleOptional")}</option>
                  {MODULE_OPTIONS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("subjectLabel")}</label>
                <input
                  type="text"
                  required
                  minLength={3}
                  maxLength={200}
                  placeholder={t("subjectPlaceholder")}
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm focus:border-brand-600 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("messageLabel")}</label>
                <textarea
                  required
                  minLength={5}
                  maxLength={4000}
                  rows={5}
                  placeholder={t("messagePlaceholder")}
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm focus:border-brand-600 focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-60"
              >
                <Send className="h-4 w-4" />
                {submitting ? t("submittingTicket") : t("submitTicket")}
              </button>
            </div>
          </form>

          <div className="space-y-4">
            <h2 className="text-base font-bold text-slate-900">{t("myTicketsTitle")}</h2>
            {!myTickets || myTickets.items.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
                {t("noTickets")}
              </div>
            ) : (
              myTickets.items.map((ticket) => (
                <div key={ticket.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-bold text-slate-500">{ticket.ticket_number}</span>
                    {categoryBadge(ticket.category)}
                    {statusBadge(ticket.status)}
                    {ticket.page_context && (
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {ticket.page_context}
                      </span>
                    )}
                    <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-slate-400">
                      <Clock className="h-3 w-3" />
                      {new Date(ticket.created_at).toLocaleString()}
                    </span>
                  </div>

                  <h3 className="mt-2 text-sm font-bold text-slate-900">{ticket.subject}</h3>
                  <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-slate-600">{ticket.message}</p>

                  {ticket.admin_reply && (
                    <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3">
                      <div className="text-[11px] font-bold text-emerald-800">
                        {t("adminReplyLabel")}
                        {ticket.handled_by ? ` (${ticket.handled_by})` : ""}
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-xs text-emerald-950">{ticket.admin_reply}</p>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </AppShell>
  );
}
