"use client";

import {
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  FileArchive,
  FileCheck2,
  FileLock2,
  Loader2,
  Maximize2,
  Search,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { apiRequest, documentDownloadUrl, documentPreviewImageUrl, formatBytes } from "@/lib/api";
import type { DocumentPreviewMeta, JobOut } from "@/lib/types";

interface DocumentSearchMatch {
  page: number;
  count: number;
  snippet: string;
}

interface DocumentSearchResponse {
  query: string;
  total_matches: number;
  matches: DocumentSearchMatch[];
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function renderHighlightedText(text: string, query: string): React.ReactNode {
  const trimmed = query.trim();
  if (!trimmed) return text;
  const regex = new RegExp(`(${escapeRegExp(trimmed)})`, "gi");
  const parts = text.split(regex);
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark key={idx} className="rounded bg-amber-200 px-0.5 text-slate-900">
        {part}
      </mark>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

interface ResultPreviewPanelProps {
  job: JobOut | null;
}

export function ResultPreviewPanel({ job }: ResultPreviewPanelProps) {
  const t = useTranslations("tools");
  const tJob = useTranslations("job");
  const tDash = useTranslations("dashboard");

  const [meta, setMeta] = useState<DocumentPreviewMeta | null>(null);
  const [loadingMeta, setLoadingMeta] = useState(false);
  const [page, setPage] = useState(1);
  const [imgLoading, setImgLoading] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(100);
  const [searchQuery, setSearchQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<DocumentSearchResponse | null>(null);
  const [searchTick, setSearchTick] = useState(0);
  const latestSearchQueryRef = useRef("");
  const lastSearchedQueryRef = useRef("");
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const modalViewportRef = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef(100);
  const panStateRef = useRef<{ active: boolean; startX: number; startY: number; scrollLeft: number; scrollTop: number }>({
    active: false,
    startX: 0,
    startY: 0,
    scrollLeft: 0,
    scrollTop: 0,
  });

  useEffect(() => {
    zoomRef.current = zoom;
  }, [zoom]);

  useEffect(() => {
    if (!expanded) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExpanded(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [expanded]);

  const docId = job?.status === "completed" ? job.output_document_id : null;

  useEffect(() => {
    if (!docId) {
      setMeta(null);
      setPage(1);
      setSearchQuery("");
      setSearchResult(null);
      latestSearchQueryRef.current = "";
      lastSearchedQueryRef.current = "";
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
        searchTimerRef.current = null;
      }
      return;
    }
    let cancelled = false;
    setLoadingMeta(true);
    setPage(1);
    setSearchQuery("");
    setSearchResult(null);
    latestSearchQueryRef.current = "";
    lastSearchedQueryRef.current = "";
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
      searchTimerRef.current = null;
    }
    apiRequest<DocumentPreviewMeta>(`/documents/${encodeURIComponent(docId)}/preview-meta`)
      .then((res) => {
        if (!cancelled) {
          setMeta(res);
          if (res.preview_pages > 0) setImgLoading(true);
        }
      })
      .catch(() => {
        if (!cancelled) setMeta(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingMeta(false);
      });
    return () => {
      cancelled = true;
    };
  }, [docId]);

  const inProgress = job && (job.status === "queued" || job.status === "processing");
  const canZoom = Boolean(meta && !meta.encrypted && meta.preview_pages > 0);
  const canExpand = Boolean(meta && !meta.encrypted && (meta.preview_pages > 0 || (meta.kind === "text" && meta.text_excerpt !== null)));
  const canSearch = Boolean(meta && !meta.encrypted && (meta.kind === "pdf" || (meta.kind === "text" && meta.text_excerpt !== null)));

  const localTextMatchCount = useMemo(() => {
    if (!meta || meta.kind !== "text" || !meta.text_excerpt) return 0;
    const trimmed = searchQuery.trim();
    if (!trimmed) return 0;
    const matches = meta.text_excerpt.match(new RegExp(escapeRegExp(trimmed), "gi"));
    return matches ? matches.length : 0;
  }, [meta, searchQuery]);

  useEffect(() => {
    const trimmed = searchQuery.trim();
    latestSearchQueryRef.current = trimmed;

    if (!meta || meta.encrypted || meta.kind !== "pdf") {
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
        searchTimerRef.current = null;
      }
      setSearchResult(null);
      setSearching(false);
      return;
    }

    if (!trimmed) {
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
        searchTimerRef.current = null;
      }
      lastSearchedQueryRef.current = "";
      setSearchResult(null);
      setSearching(false);
      return;
    }

    if (trimmed === lastSearchedQueryRef.current || searchTimerRef.current) {
      return;
    }

    const docIdForSearch = meta.id;
    searchTimerRef.current = setTimeout(() => {
      searchTimerRef.current = null;
      const queryToRun = latestSearchQueryRef.current;
      if (!queryToRun || queryToRun === lastSearchedQueryRef.current) {
        return;
      }
      lastSearchedQueryRef.current = queryToRun;
      setSearching(true);
      apiRequest<DocumentSearchResponse>(
        `/documents/${encodeURIComponent(docIdForSearch)}/search?q=${encodeURIComponent(queryToRun)}`
      )
        .then((res) => {
          if (latestSearchQueryRef.current === queryToRun) {
            setSearchResult(res);
          }
        })
        .catch(() => {
          if (latestSearchQueryRef.current === queryToRun) {
            setSearchResult({ query: queryToRun, total_matches: 0, matches: [] });
          }
        })
        .finally(() => {
          setSearching(false);
          // If the user modified the query while the request was in flight, schedule the next 5s tick.
          if (
            latestSearchQueryRef.current &&
            latestSearchQueryRef.current !== lastSearchedQueryRef.current &&
            !searchTimerRef.current
          ) {
            setSearchTick((n) => n + 1);
          }
        });
    }, 5000);
  }, [meta, searchQuery, searchTick]);

  useEffect(() => {
    return () => {
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
        searchTimerRef.current = null;
      }
    };
  }, []);

  const activePdfMatch = useMemo(() => {
    if (!searchResult || searchResult.matches.length === 0) return null;
    return searchResult.matches.find((m) => m.page === page) || searchResult.matches[0];
  }, [searchResult, page]);

  function renderSearchBar() {
    if (!canSearch || !meta) return null;
    const trimmed = searchQuery.trim();
    const totalMatches = meta.kind === "text" ? localTextMatchCount : (searchResult?.total_matches ?? 0);

    return (
      <div className="space-y-2">
        <div className="relative flex items-center">
          <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={t("previewSearchPlaceholder")}
            className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-8 pr-20 text-xs text-slate-900 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
          />
          <div className="absolute right-2 flex items-center gap-1.5">
            {searching ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-600" />
            ) : trimmed && (meta.kind === "text" || searchResult?.query === trimmed) ? (
              <span
                className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${
                  totalMatches > 0 ? "bg-brand-50 text-brand-700" : "bg-slate-100 text-slate-500"
                }`}
              >
                {totalMatches > 0 ? t("previewSearchMatches", { n: totalMatches }) : t("previewSearchNoMatches")}
              </span>
            ) : null}
            {trimmed && (
              <button
                type="button"
                onClick={() => setSearchQuery("")}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                aria-label="Clear search"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        {meta.kind === "pdf" && trimmed && searchResult && searchResult.matches.length > 0 && (
          <div className="space-y-1.5 rounded-xl border border-brand-100 bg-brand-50/40 p-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              {searchResult.matches.map((m) => (
                <button
                  key={m.page}
                  type="button"
                  onClick={() => {
                    if (m.page !== page) {
                      setImgLoading(true);
                      setPage(m.page);
                    }
                  }}
                  className={`rounded-lg px-2 py-0.5 text-[11px] font-semibold transition ${
                    m.page === page
                      ? "bg-brand-600 text-white shadow-sm"
                      : "border border-slate-200 bg-white text-slate-700 hover:border-brand-400 hover:text-brand-700"
                  }`}
                >
                  {t("pageShort", { n: m.page })} ({m.count})
                </button>
              ))}
            </div>
            {activePdfMatch && (
              <p className="text-[11px] leading-relaxed text-slate-700">
                {renderHighlightedText(activePdfMatch.snippet, trimmed)}
              </p>
            )}
          </div>
        )}
      </div>
    );
  }

  useEffect(() => {
    if (!expanded || !canZoom) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const oldZoom = zoomRef.current;
      const step = e.deltaY < 0 ? 15 : -15;
      const nextZoom = Math.max(50, Math.min(400, oldZoom + step));
      if (nextZoom === oldZoom) return;

      const rect = viewport.getBoundingClientRect();
      const cursorX = e.clientX - rect.left;
      const cursorY = e.clientY - rect.top;
      const contentX = viewport.scrollLeft + cursorX;
      const contentY = viewport.scrollTop + cursorY;
      const ratio = nextZoom / oldZoom;

      zoomRef.current = nextZoom;
      setZoom(nextZoom);

      requestAnimationFrame(() => {
        viewport.scrollLeft = Math.max(0, contentX * ratio - cursorX);
        viewport.scrollTop = Math.max(0, contentY * ratio - cursorY);
      });
    };

    viewport.addEventListener("wheel", handleWheel, { passive: false });
    return () => viewport.removeEventListener("wheel", handleWheel);
  }, [expanded, canZoom]);

  function handlePanMouseDown(e: React.MouseEvent<HTMLDivElement>) {
    if (!canZoom || zoom <= 100 || e.button !== 0) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;
    panStateRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      scrollLeft: viewport.scrollLeft,
      scrollTop: viewport.scrollTop,
    };
  }

  function handlePanMouseMove(e: React.MouseEvent<HTMLDivElement>) {
    if (!panStateRef.current.active) return;
    const viewport = modalViewportRef.current;
    if (!viewport) return;
    const dx = e.clientX - panStateRef.current.startX;
    const dy = e.clientY - panStateRef.current.startY;
    viewport.scrollLeft = panStateRef.current.scrollLeft - dx;
    viewport.scrollTop = panStateRef.current.scrollTop - dy;
  }

  function handlePanMouseUp() {
    panStateRef.current.active = false;
  }

  return (
    <>
    <aside className="sticky top-24 flex h-full flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex min-h-[52px] items-center justify-between gap-3 border-b border-slate-200 px-5 py-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <Eye className="h-4 w-4 text-brand-600" />
          <span>{t("previewTitle")}</span>
        </div>
        {meta && (
          <div className="flex items-center gap-2">
            {canExpand && (
              <button
                type="button"
                onClick={() => {
                  setZoom(100);
                  setExpanded(true);
                }}
                title={tDash("previewExpand")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-brand-400 hover:bg-brand-50 hover:text-brand-700"
              >
                <Maximize2 className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">{tDash("previewExpand")}</span>
              </button>
            )}
            <a
              href={documentDownloadUrl(meta.id)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-700"
            >
              <Download className="h-3.5 w-3.5" />
              {tJob("download")}
            </a>
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col p-5">
        {!job && (
          <div className="flex min-h-[300px] flex-1 flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-6 text-center">
            <Eye className="mb-3 h-8 w-8 text-slate-300" />
            <p className="max-w-xs text-xs leading-relaxed text-slate-500">{t("previewEmpty")}</p>
          </div>
        )}

        {inProgress && (
          <div className="flex min-h-[300px] flex-1 flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-50 p-6 text-center">
            <Loader2 className="mb-3 h-7 w-7 animate-spin text-brand-600" />
            <p className="max-w-xs text-xs font-medium text-slate-600">{t("previewProcessing")}</p>
          </div>
        )}

        {job?.status === "failed" && (
          <div className="flex min-h-[300px] flex-1 flex-col items-center justify-center rounded-xl border border-rose-200 bg-rose-50/60 p-6 text-center text-xs text-rose-700">
            {job.error_message || tJob("failed")}
          </div>
        )}

        {job?.status === "completed" && loadingMeta && (
          <div className="flex min-h-[300px] flex-1 items-center justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-brand-600" />
          </div>
        )}

        {meta && !loadingMeta && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3.5 py-2.5 text-xs">
              <span className="max-w-[220px] truncate font-semibold text-slate-800">{meta.display_name}</span>
              <span className="text-slate-500">
                {formatBytes(meta.size_bytes)}
                {meta.page_count ? ` · ${t("pageShort", { n: meta.page_count })}` : ""}
              </span>
            </div>

            {renderSearchBar()}

            {meta.encrypted ? (
              <div className="flex min-h-[260px] flex-col items-center justify-center rounded-xl border border-amber-200 bg-amber-50/60 p-6 text-center">
                <FileLock2 className="mb-3 h-9 w-9 text-amber-600" />
                <p className="max-w-xs text-xs font-medium text-amber-900">{t("previewEncrypted")}</p>
              </div>
            ) : meta.kind === "text" && meta.text_excerpt !== null ? (
              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-4 font-mono text-xs leading-relaxed text-slate-800">
                {renderHighlightedText(meta.text_excerpt, searchQuery)}
              </pre>
            ) : meta.preview_pages > 0 ? (
              <div className="space-y-3">
                <div className="relative flex min-h-[320px] items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-100 p-2">
                  {imgLoading && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-100/75">
                      <Loader2 className="h-6 w-6 animate-spin text-brand-600" />
                    </div>
                  )}
                  <img
                    key={`${meta.id}-${page}`}
                    src={documentPreviewImageUrl(meta.id, page)}
                    alt={`${meta.display_name} #${page}`}
                    onLoad={() => setImgLoading(false)}
                    onError={() => setImgLoading(false)}
                    className="max-h-[460px] w-auto rounded-lg bg-white object-contain shadow-sm"
                  />
                </div>

                {meta.preview_pages > 1 && (
                  <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => {
                        setImgLoading(true);
                        setPage((p) => Math.max(1, p - 1));
                      }}
                      className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-white disabled:opacity-40"
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </button>
                    <span>{t("previewPageOf", { cur: page, total: meta.preview_pages })}</span>
                    <button
                      type="button"
                      disabled={page >= meta.preview_pages}
                      onClick={() => {
                        setImgLoading(true);
                        setPage((p) => Math.min(meta.preview_pages, p + 1));
                      }}
                      className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-white disabled:opacity-40"
                    >
                      <ChevronRight className="h-4 w-4" />
                    </button>
                  </div>
                )}

                {meta.kind === "zip" && meta.zip_entries.length > 0 && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                      <FileArchive className="h-3.5 w-3.5 text-brand-600" />
                      {t("previewZipContents")} ({meta.zip_entries.length})
                    </div>
                    <ul className="max-h-36 space-y-1 overflow-y-auto font-mono text-[11px] text-slate-600">
                      {meta.zip_entries.map((entry) => (
                        <li key={entry.name} className="flex justify-between gap-2">
                          <span className="truncate">{entry.name}</span>
                          <span className="shrink-0 text-slate-400">{formatBytes(entry.size_bytes)}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex min-h-[260px] flex-col items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50/50 p-6 text-center">
                <FileCheck2 className="mb-3 h-9 w-9 text-brand-600" />
                <p className="max-w-xs text-xs font-medium text-slate-700">{t("previewOfficeReady")}</p>
              </div>
            )}
          </div>
        )}
      </div>
    </aside>

    {expanded &&
      meta &&
      typeof document !== "undefined" &&
      createPortal(
        <div className="fixed inset-0 z-[100] flex h-screen w-screen flex-col bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
            <div className="flex min-w-0 items-center gap-2.5">
              <Eye className="h-4 w-4 shrink-0 text-brand-600" />
              <span className="truncate text-sm font-bold text-slate-900" title={meta.display_name}>
                {meta.display_name}
              </span>
              <span className="shrink-0 text-xs text-slate-400">
                ({formatBytes(meta.size_bytes)}
                {meta.page_count ? ` · ${t("pageShort", { n: meta.page_count })}` : ""})
              </span>
            </div>

            <div className="flex items-center gap-2">
              {canZoom && (
                <div className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1 text-xs">
                  <button
                    type="button"
                    disabled={zoom <= 50}
                    onClick={() => setZoom((z) => Math.max(50, z - 20))}
                    className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                  >
                    <ZoomOut className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setZoom(100)}
                    className="min-w-[46px] text-center font-mono font-semibold text-slate-700"
                  >
                    {zoom}%
                  </button>
                  <button
                    type="button"
                    disabled={zoom >= 400}
                    onClick={() => setZoom((z) => Math.min(400, z + 20))}
                    className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                  >
                    <ZoomIn className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              <a
                href={documentDownloadUrl(meta.id)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-700"
              >
                <Download className="h-3.5 w-3.5" />
                {tJob("download")}
              </a>

              <button
                type="button"
                onClick={() => setExpanded(false)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-rose-50 hover:text-rose-700"
              >
                <X className="h-4 w-4" />
                {tDash("previewClose")}
              </button>
            </div>
          </div>

          {canSearch && (
            <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-2.5">
              <div className="mx-auto max-w-2xl">{renderSearchBar()}</div>
            </div>
          )}

          <div
            ref={modalViewportRef}
            onMouseDown={handlePanMouseDown}
            onMouseMove={handlePanMouseMove}
            onMouseUp={handlePanMouseUp}
            onMouseLeave={handlePanMouseUp}
            className={`flex min-h-0 flex-1 overflow-auto bg-slate-100/90 p-4 ${
              canZoom && zoom > 100 ? "cursor-grab active:cursor-grabbing" : ""
            }`}
          >
            {meta.kind === "text" && meta.text_excerpt !== null ? (
              <div className="m-auto h-full w-full max-w-5xl">
                <pre className="h-full w-full overflow-auto whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-white p-5 font-mono text-sm leading-relaxed text-slate-800 shadow-inner">
                  {renderHighlightedText(meta.text_excerpt, searchQuery)}
                </pre>
              </div>
            ) : (
              <div className="m-auto w-fit shrink-0">
                <img
                  key={`modal-${meta.id}-${page}`}
                  src={documentPreviewImageUrl(meta.id, page)}
                  alt={`${meta.display_name} #${page}`}
                  draggable={false}
                  style={{
                    height: `calc((100vh - 150px) * ${zoom / 100})`,
                    width: "auto",
                    maxWidth: "none",
                    maxHeight: "none",
                  }}
                  className="block select-none rounded-lg border border-slate-200 bg-white object-contain shadow-md"
                />
              </div>
            )}
          </div>

          {meta.preview_pages > 1 && (
            <div className="flex items-center justify-center gap-4 border-t border-slate-200 bg-white px-5 py-3 text-xs">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => {
                  setImgLoading(true);
                  setPage((p) => Math.max(1, p - 1));
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="font-mono text-sm font-semibold text-slate-700">
                {t("previewPageOf", { cur: page, total: meta.preview_pages })}
              </span>
              <button
                type="button"
                disabled={page >= meta.preview_pages}
                onClick={() => {
                  setImgLoading(true);
                  setPage((p) => Math.min(meta.preview_pages, p + 1));
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>,
        document.body
      )}
    </>
  );
}
