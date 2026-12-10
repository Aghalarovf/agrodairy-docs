"use client";

import {
  Check,
  CheckCircle2,
  Copy,
  Download,
  KeyRound,
  Link2,
  Loader2,
  Lock,
  Radio,
  RefreshCw,
  Send,
  Trash2,
  XCircle,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/layout/AppShell";
import { FileDropzone } from "@/components/pdf/FileDropzone";
import { useAuth } from "@/context/AuthContext";
import { useStagedFiles } from "@/context/StagedFilesContext";
import {
  ApiError,
  apiRequest,
  directTransferDownloadUrl,
  formatBytes,
  uploadWithProgress,
} from "@/lib/api";
import type {
  DirectTransferFeedResponse,
  DirectTransferOut,
  TransferCreatedResponse,
  TransferOut,
} from "@/lib/types";

function formatCodeInput(value: string): string {
  const digits = value.replace(/\D/g, "").slice(0, 9);
  if (digits.length <= 3) return digits;
  if (digits.length <= 6) return `${digits.slice(0, 3)}-${digits.slice(3)}`;
  return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
}

export default function TransfersPage() {
  const t = useTranslations("transfers");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  const { user } = useAuth();
  const { getMatchingFiles } = useStagedFiles();
  const pollingStoppedRef = useRef(false);

  const [mode, setMode] = useState<"direct" | "link">("direct");

  const [directFeed, setDirectFeed] = useState<DirectTransferFeedResponse | null>(null);
  const [codeCopied, setCodeCopied] = useState(false);
  const [rotatingCode, setRotatingCode] = useState(false);

  const [recipientCode, setRecipientCode] = useState("");
  const [directFiles, setDirectFiles] = useState<File[]>(() => getMatchingFiles("any", false));
  const [directNote, setDirectNote] = useState("");
  const [sendingDirect, setSendingDirect] = useState(false);
  const [directError, setDirectError] = useState<string | null>(null);
  const [uploadProgressMap, setUploadProgressMap] = useState<Record<string, number>>({});

  const pendingFilesRef = useRef<Map<string, File>>(new Map());
  const activeUploadsRef = useRef<Set<string>>(new Set());

  const [files, setFiles] = useState<File[]>(() => getMatchingFiles("any", false));
  const [expiresHours, setExpiresHours] = useState(24);
  const [maxDownloads, setMaxDownloads] = useState(1);
  const [password, setPassword] = useState("");
  const [requireAuth, setRequireAuth] = useState(true);
  const [note, setNote] = useState("");
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [createdLink, setCreatedLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [items, setItems] = useState<TransferOut[]>([]);
  const [loadingList, setLoadingList] = useState(true);

  const loadLinkList = useCallback(async () => {
    setLoadingList(true);
    try {
      const rows = await apiRequest<TransferOut[]>("/transfers");
      setItems(rows);
    } finally {
      setLoadingList(false);
    }
  }, []);

  const triggerAutoUpload = useCallback(async (txId: string, file: File) => {
    if (activeUploadsRef.current.has(txId)) return;
    activeUploadsRef.current.add(txId);
    setUploadProgressMap((prev) => ({ ...prev, [txId]: 1 }));
    try {
      const form = new FormData();
      form.append("file", file);
      await uploadWithProgress<DirectTransferOut>(
        `/transfers/direct/${encodeURIComponent(txId)}/upload`,
        form,
        (pct) => setUploadProgressMap((prev) => ({ ...prev, [txId]: pct }))
      );
      pendingFilesRef.current.delete(txId);
    } catch (err) {
      setDirectError(err instanceof ApiError ? err.message : "Encrypted relay upload failed");
    } finally {
      activeUploadsRef.current.delete(txId);
      setUploadProgressMap((prev) => {
        const next = { ...prev };
        delete next[txId];
        return next;
      });
    }
  }, []);

  const loadDirectFeed = useCallback(async () => {
    if (pollingStoppedRef.current) return;
    try {
      const res = await apiRequest<DirectTransferFeedResponse>("/transfers/direct/feed");
      setDirectFeed(res);
      for (const out of res.outgoing) {
        if (out.status === "accepted") {
          const queuedFile = pendingFilesRef.current.get(out.id);
          if (queuedFile) {
            void triggerAutoUpload(out.id, queuedFile);
          }
        }
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        pollingStoppedRef.current = true;
      }
    }
  }, [triggerAutoUpload]);

  useEffect(() => {
    if (!user) return;
    pollingStoppedRef.current = false;
    void loadLinkList();
    void loadDirectFeed();
    const timer = setInterval(() => {
      if (!pollingStoppedRef.current && document.visibilityState === "visible") {
        void loadDirectFeed();
      }
    }, 2500);
    const handleVisibility = () => {
      if (!pollingStoppedRef.current && document.visibilityState === "visible") {
        void loadDirectFeed();
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [user, loadLinkList, loadDirectFeed]);

  async function handleCopyMyCode() {
    if (!directFeed?.my_code) return;
    await navigator.clipboard.writeText(directFeed.my_code);
    setCodeCopied(true);
    setTimeout(() => setCodeCopied(false), 2000);
  }

  async function handleRotateCode() {
    setRotatingCode(true);
    try {
      const res = await apiRequest<{ my_code: string }>("/transfers/direct/code/rotate", { method: "POST" });
      setDirectFeed((prev) => (prev ? { ...prev, my_code: res.my_code } : prev));
    } finally {
      setRotatingCode(false);
    }
  }

  async function handleDirectRequest(e: React.FormEvent) {
    e.preventDefault();
    if (directFiles.length === 0) return;
    setDirectError(null);
    setSendingDirect(true);
    const chosenFile = directFiles[0];
    try {
      const created = await apiRequest<DirectTransferOut>("/transfers/direct/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recipient_code: recipientCode,
          filename: chosenFile.name,
          size_bytes: chosenFile.size,
          note: directNote,
        }),
      });
      pendingFilesRef.current.set(created.id, chosenFile);
      setDirectFiles([]);
      setDirectNote("");
      await loadDirectFeed();
    } catch (err) {
      setDirectError(err instanceof ApiError ? err.message : "Failed to send request");
    } finally {
      setSendingDirect(false);
    }
  }

  async function handleDirectAction(txId: string, action: "accept" | "reject" | "cancel") {
    setDirectError(null);
    try {
      await apiRequest(`/transfers/direct/${encodeURIComponent(txId)}/${action}`, { method: "POST" });
      if (action === "cancel") pendingFilesRef.current.delete(txId);
      await loadDirectFeed();
    } catch (err) {
      setDirectError(err instanceof ApiError ? err.message : "Action failed");
    }
  }

  function handleDirectDownload(txId: string) {
    const csrfMatch = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
    const csrfVal = csrfMatch ? decodeURIComponent(csrfMatch[1]) : "";
    const form = document.createElement("form");
    form.method = "POST";
    form.action = directTransferDownloadUrl(txId);
    form.style.display = "none";
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = "csrf_token";
    input.value = csrfVal;
    form.appendChild(input);
    document.body.appendChild(form);
    form.submit();
    form.remove();
    setTimeout(() => void loadDirectFeed(), 1500);
  }

  async function handleLinkSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (files.length === 0) return;
    setError(null);
    setCreatedLink(null);
    setUploading(true);
    setProgress(0);

    try {
      const form = new FormData();
      form.append("file", files[0]);
      form.append("expires_hours", String(expiresHours));
      form.append("max_downloads", String(maxDownloads));
      form.append("access_password", password);
      form.append("require_auth", String(requireAuth));
      form.append("note", note);

      const created = await uploadWithProgress<TransferCreatedResponse>("/transfers", form, setProgress);
      const url = `${window.location.origin}/${locale}/share/${created.share_token}`;
      setCreatedLink(url);
      setFiles([]);
      setPassword("");
      setNote("");
      await loadLinkList();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function copyLink() {
    if (!createdLink) return;
    await navigator.clipboard.writeText(createdLink);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  async function handleRevoke(id: string) {
    await apiRequest(`/transfers/${id}`, { method: "DELETE" });
    await loadLinkList();
  }

  return (
    <AppShell>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("heading")}</h1>
          <p className="mt-1 text-sm text-slate-600">{t("subheading")}</p>
        </div>

        <div className="grid w-full grid-cols-2 gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-sm sm:w-[360px]">
          <button
            type="button"
            onClick={() => setMode("direct")}
            className={`relative flex h-9 w-full min-w-0 items-center justify-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition ${
              mode === "direct" ? "bg-brand-600 text-white shadow-sm" : "text-slate-600 hover:bg-slate-50"
            }`}
          >
            <Radio className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{t("tabDirect")}</span>
            {(directFeed?.pending_incoming_count || 0) > 0 && (
              <span className="absolute -right-1 -top-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-brand-600 px-1 text-[10px] font-bold text-white shadow-sm ring-2 ring-white">
                {directFeed?.pending_incoming_count}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setMode("link")}
            className={`flex h-9 w-full min-w-0 items-center justify-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition ${
              mode === "link" ? "bg-brand-600 text-white shadow-sm" : "text-slate-600 hover:bg-slate-50"
            }`}
          >
            <Link2 className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{t("tabLink")}</span>
          </button>
        </div>
      </div>

      <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-brand-200 bg-gradient-to-r from-brand-50 via-white to-emerald-50 p-5 shadow-sm">
        <div className="flex items-center gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm">
            <KeyRound className="h-6 w-6" />
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-wide text-brand-700">{t("myCodeLabel")}</div>
            <div className="mt-0.5 font-mono text-2xl font-extrabold tracking-widest text-slate-900">
              {directFeed?.my_code || "•••-•••-•••"}
            </div>
            <p className="mt-0.5 text-xs text-slate-600">{t("myCodeHint")}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleCopyMyCode()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-brand-700"
          >
            {codeCopied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            {codeCopied ? t("copied") : t("copy")}
          </button>
          <button
            type="button"
            disabled={rotatingCode}
            onClick={() => void handleRotateCode()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${rotatingCode ? "animate-spin" : ""}`} />
            {t("rotateCode")}
          </button>
        </div>
      </div>

      {mode === "direct" ? (
        <div className="grid items-stretch gap-6 lg:grid-cols-2">
          <form
            onSubmit={(e) => void handleDirectRequest(e)}
            className="flex h-full flex-col justify-between space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
          >
            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("recipientCode")}</label>
                <input
                  type="text"
                  required
                  value={recipientCode}
                  onChange={(e) => setRecipientCode(formatCodeInput(e.target.value))}
                  placeholder="482-915-307"
                  className="w-full rounded-xl border border-slate-300 px-4 py-2.5 font-mono text-base font-bold tracking-widest text-slate-900 outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-100"
                />
              </div>

              <FileDropzone files={directFiles} onChange={setDirectFiles} multiple={false} acceptMode="any" />

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("note")}</label>
                <input
                  type="text"
                  maxLength={300}
                  value={directNote}
                  onChange={(e) => setDirectNote(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                />
              </div>
            </div>

            <div className="space-y-3">
              {directError && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700">
                  {directError}
                </div>
              )}

              <button
                type="submit"
                disabled={sendingDirect || directFiles.length === 0 || recipientCode.replace(/\D/g, "").length !== 9}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:opacity-50"
              >
                {sendingDirect ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                {sendingDirect ? t("sendingRequest") : t("sendRequest")}
              </button>
            </div>
          </form>

          <div className="flex h-full flex-col gap-5">
            <div className="flex flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="flex min-h-[52px] items-center justify-between border-b border-slate-200 px-5 py-3 text-sm font-bold text-slate-900">
                <span>{t("incomingTitle")}</span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600">
                  {directFeed?.incoming.length || 0}
                </span>
              </div>
              <div className="max-h-72 flex-1 divide-y divide-slate-100 overflow-y-auto">
                {!directFeed || directFeed.incoming.length === 0 ? (
                  <div className="px-5 py-10 text-center text-xs text-slate-500">{t("noIncoming")}</div>
                ) : (
                  directFeed.incoming.map((item) => (
                    <div key={item.id} className="space-y-2.5 p-4">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="truncate text-sm font-semibold text-slate-900">{item.display_name}</div>
                          <div className="text-xs text-slate-500">
                            {t("fromUser")}: <span className="font-semibold text-slate-700">{item.peer_full_name}</span> ({item.peer_code}) · {formatBytes(item.declared_bytes)}
                          </div>
                          {item.note && <p className="mt-1 text-xs text-slate-600">{item.note}</p>}
                        </div>
                        <span className="shrink-0 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                          {t(`status_${item.status}`)}
                        </span>
                      </div>

                      {item.status === "pending_approval" && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleDirectAction(item.id, "accept")}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            {t("accept")}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDirectAction(item.id, "reject")}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                          >
                            <XCircle className="h-3.5 w-3.5" />
                            {t("reject")}
                          </button>
                        </div>
                      )}

                      {(item.status === "accepted" || item.status === "uploading") && (
                        <div className="flex items-center gap-2 text-xs font-medium text-brand-700">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          <span>{t("waitingUpload")}</span>
                        </div>
                      )}

                      {item.status === "ready" && (
                        <button
                          type="button"
                          onClick={() => handleDirectDownload(item.id)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700"
                        >
                          <Download className="h-3.5 w-3.5" />
                          {t("downloadNow")}
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="flex flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="flex min-h-[52px] items-center justify-between border-b border-slate-200 px-5 py-3 text-sm font-bold text-slate-900">
                <span>{t("outgoingTitle")}</span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600">
                  {directFeed?.outgoing.length || 0}
                </span>
              </div>
              <div className="max-h-72 flex-1 divide-y divide-slate-100 overflow-y-auto">
                {!directFeed || directFeed.outgoing.length === 0 ? (
                  <div className="px-5 py-10 text-center text-xs text-slate-500">{t("noOutgoing")}</div>
                ) : (
                  directFeed.outgoing.map((item) => {
                    const pct = uploadProgressMap[item.id];
                    const canCancel = ["pending_approval", "accepted", "uploading", "ready"].includes(item.status);
                    return (
                      <div key={item.id} className="space-y-2 p-4">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="truncate text-sm font-semibold text-slate-900">{item.display_name}</div>
                            <div className="text-xs text-slate-500">
                              {t("toUser")}: <span className="font-semibold text-slate-700">{item.peer_full_name}</span> ({item.peer_code}) · {formatBytes(item.declared_bytes)}
                            </div>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                              {t(`status_${item.status}`)}
                            </span>
                            {canCancel && (
                              <button
                                type="button"
                                onClick={() => void handleDirectAction(item.id, "cancel")}
                                className="rounded-lg px-2 py-1 text-xs font-semibold text-rose-600 hover:bg-rose-50"
                              >
                                {t("cancel")}
                              </button>
                            )}
                          </div>
                        </div>

                        {pct !== undefined && (
                          <div>
                            <div className="mb-1 text-xs font-semibold text-brand-700">
                              {t("autoUploading", { pct })}
                            </div>
                            <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                              <div className="h-full bg-brand-600 transition-all" style={{ width: `${pct}%` }} />
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="grid items-stretch gap-6 lg:grid-cols-2">
          <form
            onSubmit={(e) => void handleLinkSubmit(e)}
            className="flex h-full flex-col justify-between space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
          >
            <div className="space-y-5">
              <FileDropzone files={files} onChange={setFiles} multiple={false} acceptMode="any" />

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("expiresHours")}</label>
                  <select
                    value={expiresHours}
                    onChange={(e) => setExpiresHours(Number(e.target.value))}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value={1}>{t("hours1")}</option>
                    <option value={6}>{t("hours6")}</option>
                    <option value={24}>{t("hours24")}</option>
                    <option value={72}>{t("hours72")}</option>
                    <option value={168}>{t("hours168")}</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("maxDownloads")}</label>
                  <select
                    value={maxDownloads}
                    onChange={(e) => setMaxDownloads(Number(e.target.value))}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value={1}>{t("once")}</option>
                    <option value={3}>{t("times", { n: 3 })}</option>
                    <option value={5}>{t("times", { n: 5 })}</option>
                    <option value={10}>{t("times", { n: 10 })}</option>
                    <option value={25}>{t("times", { n: 25 })}</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("optionalPassword")}</label>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("note")}</label>
                <input
                  type="text"
                  maxLength={300}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                />
              </div>

              <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                <input type="checkbox" checked={requireAuth} onChange={(e) => setRequireAuth(e.target.checked)} />
                {t("requireAuth")}
              </label>

              {uploading && (
                <div>
                  <div className="mb-1 text-xs font-semibold text-brand-700">{t("uploading", { pct: progress })}</div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                    <div className="h-full bg-brand-600 transition-all" style={{ width: `${progress}%` }} />
                  </div>
                </div>
              )}

              {error && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700">
                  {error}
                </div>
              )}

              {createdLink && (
                <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5">
                  <p className="text-xs font-semibold text-emerald-800">{t("linkReady")}</p>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      readOnly
                      value={createdLink}
                      className="w-full rounded-lg border border-emerald-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      onClick={() => void copyLink()}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
                    >
                      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                      {copied ? t("copied") : t("copy")}
                    </button>
                  </div>
                </div>
              )}
            </div>

            <button
              type="submit"
              disabled={uploading || files.length === 0}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              {t("uploadBtn")}
            </button>
          </form>

          <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex min-h-[52px] items-center border-b border-slate-200 px-5 py-3 text-sm font-bold text-slate-900">
              {t("myTransfers")}
            </div>
            {loadingList ? (
              <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
                <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
                <span>{tCommon("loading")}</span>
              </div>
            ) : items.length === 0 ? (
              <div className="px-6 py-16 text-center text-sm text-slate-500">{t("empty")}</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">{t("fileCol")}</th>
                      <th className="px-4 py-3">{t("downloads")}</th>
                      <th className="px-4 py-3">{t("expires")}</th>
                      <th className="px-4 py-3">{t("statusCol")}</th>
                      <th className="px-4 py-3 text-right"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {items.map((tr) => {
                      const expired =
                        tr.is_revoked ||
                        tr.download_count >= tr.max_downloads ||
                        new Date(tr.expires_at).getTime() < Date.now();
                      return (
                        <tr key={tr.id}>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-1.5 font-medium text-slate-900">
                              {tr.has_password && <Lock className="h-3.5 w-3.5 text-amber-600" />}
                              <span className="max-w-[200px] truncate">{tr.display_name}</span>
                            </div>
                            <div className="text-xs text-slate-500">{formatBytes(tr.size_bytes)}</div>
                          </td>
                          <td className="px-4 py-3 text-xs font-semibold text-slate-700">
                            {tr.download_count} / {tr.max_downloads}
                          </td>
                          <td className="px-4 py-3 text-xs text-slate-500">
                            {new Date(tr.expires_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={`rounded-md px-2 py-0.5 text-xs font-semibold ${
                                expired ? "bg-slate-100 text-slate-500" : "bg-emerald-50 text-emerald-700"
                              }`}
                            >
                              {expired ? t("revoked") : t("active")}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right">
                            {!expired && (
                              <button
                                type="button"
                                onClick={() => void handleRevoke(tr.id)}
                                className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-semibold text-rose-600 hover:bg-rose-50"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                                {t("revoke")}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </AppShell>
  );
}
