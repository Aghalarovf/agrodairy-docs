"use client";

import {
  ArrowRight,
  Clock,
  FilePlus2,
  GripVertical,
  Send,
  Trash2,
  X,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { AnimatedToolIcon, DashboardToolId } from "@/components/dashboard/AnimatedToolIcon";
import { AppShell } from "@/components/layout/AppShell";
import { useAuth } from "@/context/AuthContext";
import { useStagedFiles } from "@/context/StagedFilesContext";
import { formatBytes } from "@/lib/api";

const StagedFilePreviewPanel = dynamic(
  () => import("@/components/pdf/StagedFilePreviewPanel").then((mod) => mod.StagedFilePreviewPanel),
  { ssr: false }
);

const TOOL_CARDS: readonly {
  id: DashboardToolId;
  accent: string;
  comingSoon: boolean;
}[] = [
  {
    id: "merge",
    accent: "bg-emerald-50 text-emerald-700 group-hover:bg-emerald-600 group-hover:text-white",
    comingSoon: false,
  },
  {
    id: "images",
    accent: "bg-purple-50 text-purple-700 group-hover:bg-purple-600 group-hover:text-white",
    comingSoon: false,
  },
  {
    id: "protect",
    accent: "bg-rose-50 text-rose-700 group-hover:bg-rose-600 group-hover:text-white",
    comingSoon: false,
  },
  {
    id: "office-to-pdf",
    accent: "bg-blue-50 text-blue-700 group-hover:bg-blue-600 group-hover:text-white",
    comingSoon: false,
  },
  {
    id: "split",
    accent: "bg-sky-50 text-sky-700 group-hover:bg-sky-600 group-hover:text-white",
    comingSoon: false,
  },
  {
    id: "organize",
    accent: "bg-indigo-50 text-indigo-700 group-hover:bg-indigo-600 group-hover:text-white",
    comingSoon: false,
  },
];

export default function DashboardPage() {
  const t = useTranslations();
  const locale = useLocale();
  const { user } = useAuth();
  const { stagedFiles, addStagedFiles, removeStagedFile, clearStagedFiles } = useStagedFiles();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedPreviewIdx, setSelectedPreviewIdx] = useState(0);

  const defaultOrder = useMemo(() => TOOL_CARDS.map((c) => c.id as string), []);
  const storageKey = `agrodairy_docs_tool_order_${user?.id || "default"}`;
  const [cardOrder, setCardOrder] = useState<string[]>(defaultOrder);
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const justDraggedRef = useRef(false);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) {
        setCardOrder(defaultOrder);
        return;
      }
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) {
        setCardOrder(defaultOrder);
        return;
      }
      const validSet = new Set(defaultOrder);
      const cleaned = parsed.filter((id): id is string => typeof id === "string" && validSet.has(id));
      const missing = defaultOrder.filter((id) => !cleaned.includes(id));
      setCardOrder([...cleaned, ...missing]);
    } catch {
      setCardOrder(defaultOrder);
    }
  }, [storageKey, defaultOrder]);

  const orderedCards = useMemo(() => {
    const byId = new Map<string, (typeof TOOL_CARDS)[number]>(TOOL_CARDS.map((c) => [c.id, c]));
    return cardOrder.map((id) => byId.get(id)).filter((c): c is (typeof TOOL_CARDS)[number] => Boolean(c));
  }, [cardOrder]);

  function reorderCards(fromId: string, toId: string) {
    if (fromId === toId) return;
    setCardOrder((prev) => {
      const fromIdx = prev.indexOf(fromId);
      const toIdx = prev.indexOf(toId);
      if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return prev;
      const next = [...prev];
      const [moved] = next.splice(fromIdx, 1);
      next.splice(toIdx, 0, moved);
      try {
        localStorage.setItem(storageKey, JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
  }

  function handleIncoming(list: FileList | null) {
    if (!list || list.length === 0) return;
    const incoming = Array.from(list);
    const nextIdx = stagedFiles.length;
    addStagedFiles(incoming);
    setSelectedPreviewIdx(nextIdx);
  }

  function handleRemoveStaged(idx: number) {
    removeStagedFile(idx);
    setSelectedPreviewIdx((prev) => {
      if (stagedFiles.length <= 1) return 0;
      if (idx < prev) return prev - 1;
      return Math.min(prev, stagedFiles.length - 2);
    });
  }

  const hasStagedFiles = stagedFiles.length > 0;

  return (
    <AppShell>
      <div className="mb-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">{t("dashboard.heading")}</h1>
        <p className="mt-1 text-sm text-slate-600">{t("dashboard.subheading")}</p>
      </div>

      <div className="lg:flex lg:items-start">
        <div className="min-w-0 flex-1 transition-all duration-300 ease-out">
          <div className="mb-6 grid items-stretch gap-4 transition-all duration-300 ease-out lg:grid-cols-2">
        <Link
          href={`/${locale}/transfers`}
          className="flex h-full flex-col justify-between gap-4 rounded-2xl border border-brand-200 bg-gradient-to-r from-brand-50 via-white to-emerald-50 p-5 shadow-sm transition hover:border-brand-500 hover:shadow-md"
        >
          <div className="flex items-start gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm">
              <Send className="h-6 w-6" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">{t("dashboard.transferBannerTitle")}</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">{t("dashboard.transferBannerDesc")}</p>
            </div>
          </div>
          <div className="flex justify-end">
            <span className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white">
              {t("dashboard.transferBannerCta")}
              <ArrowRight className="h-4 w-4" />
            </span>
          </div>
        </Link>

        <div
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            handleIncoming(e.dataTransfer.files);
          }}
          className="flex h-full cursor-pointer flex-col justify-between gap-3 rounded-2xl border-2 border-dashed border-brand-200 bg-gradient-to-r from-brand-50 via-white to-emerald-50 p-5 shadow-sm transition hover:border-brand-500 hover:shadow-md"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3.5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
                <FilePlus2 className="h-6 w-6" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-bold text-slate-900">{t("dashboard.quickAddTitle")}</h2>
                  {stagedFiles.length > 0 && (
                    <span className="rounded-full bg-brand-50 px-2.5 py-0.5 text-[11px] font-semibold text-brand-700">
                      {t("dashboard.quickAddReady", { n: stagedFiles.length })}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">{t("dashboard.quickAddDesc")}</p>
              </div>
            </div>
          </div>

          {stagedFiles.length > 0 && (
            <div className="flex max-h-24 flex-wrap gap-1.5 overflow-y-auto pt-1">
              {stagedFiles.map((file, idx) => (
                <span
                  key={`${file.name}-${file.size}-${idx}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setSelectedPreviewIdx(idx);
                  }}
                  className={`inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                    idx === Math.min(selectedPreviewIdx, stagedFiles.length - 1)
                      ? "border-brand-500 bg-brand-50 text-brand-800"
                      : "border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100"
                  }`}
                >
                  <span className="max-w-[160px] truncate">{file.name}</span>
                  <span className="shrink-0 text-slate-400">({formatBytes(file.size)})</span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      handleRemoveStaged(idx);
                    }}
                    className="rounded p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <div className="flex items-center justify-end gap-2">
            {stagedFiles.length > 0 && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  clearStagedFiles();
                }}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-rose-50 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {t("dashboard.quickAddClear")}
              </button>
            )}
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                fileInputRef.current?.click();
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800"
            >
              <FilePlus2 className="h-4 w-4" />
              {t("dashboard.quickAddBtn")}
            </button>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => {
                handleIncoming(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
        </div>
      </div>

          <div
            className={`grid auto-rows-fr gap-4 transition-all duration-300 ease-out sm:grid-cols-2 ${
              hasStagedFiles ? "lg:grid-cols-2 2xl:grid-cols-3" : "lg:grid-cols-3"
            }`}
          >
            {orderedCards.map((tool) => {
              const isDragging = draggedId === tool.id;
              if (tool.comingSoon) {
                return (
                  <div
                    key={tool.id}
                    aria-disabled="true"
                    className="flex h-full cursor-not-allowed flex-col rounded-2xl border border-dashed border-slate-200 bg-slate-50/80 p-6 opacity-80 transition-all duration-300 ease-out"
                  >
                    <div className="mb-4 flex items-center justify-between gap-2">
                      <div className={`inline-flex h-11 w-11 items-center justify-center rounded-xl ${tool.accent}`}>
                        <AnimatedToolIcon toolId={tool.id} />
                      </div>
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-700">
                        <Clock className="h-3 w-3" />
                        {t("common.comingSoon")}
                      </span>
                    </div>
                    <h2 className="text-base font-semibold text-slate-600">{t(`tools.${tool.id}.title`)}</h2>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-500">{t(`tools.${tool.id}.desc`)}</p>
                  </div>
                );
              }

              return (
                <Link
                  key={tool.id}
                  href={`/${locale}/tools/${tool.id}`}
                  draggable
                  onDragStart={(e) => {
                    setDraggedId(tool.id);
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("text/plain", tool.id);
                  }}
                  onDragOver={(e) => {
                    e.preventDefault();
                    e.dataTransfer.dropEffect = "move";
                    if (draggedId && draggedId !== tool.id) {
                      reorderCards(draggedId, tool.id);
                    }
                  }}
                  onDrop={(e) => {
                    e.preventDefault();
                  }}
                  onDragEnd={() => {
                    setDraggedId(null);
                    justDraggedRef.current = true;
                    setTimeout(() => {
                      justDraggedRef.current = false;
                    }, 150);
                  }}
                  onClick={(e) => {
                    if (justDraggedRef.current) {
                      e.preventDefault();
                    }
                  }}
                  className={`group flex h-full select-none flex-col rounded-2xl border bg-white p-6 shadow-sm transition-all duration-200 ease-out ${
                    isDragging
                      ? "scale-[0.98] cursor-grabbing border-brand-500 opacity-50 ring-2 ring-brand-500/30"
                      : "cursor-pointer border-slate-200 hover:-translate-y-0.5 hover:border-brand-500 hover:shadow-md"
                  }`}
                >
                  <div className="mb-4 flex items-start justify-between gap-2">
                    <div
                      className={`relative inline-flex h-11 w-11 items-center justify-center rounded-xl transition-all duration-300 ease-out group-hover:scale-110 group-hover:shadow-sm ${tool.accent}`}
                    >
                      <AnimatedToolIcon toolId={tool.id} />
                    </div>
                    <GripVertical className="h-4 w-4 text-slate-300 opacity-0 transition group-hover:opacity-100" />
                  </div>
                  <h2 className="text-base font-semibold text-slate-900 group-hover:text-brand-700">
                    {t(`tools.${tool.id}.title`)}
                  </h2>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                    {t(`tools.${tool.id}.desc`)}
                  </p>
                </Link>
              );
            })}
          </div>
        </div>

        <div
          className={`shrink-0 transition-all duration-300 ease-out ${
            hasStagedFiles
              ? "mt-6 w-full opacity-100 lg:sticky lg:top-32 lg:mt-0 lg:ml-6 lg:w-[460px] xl:w-[540px] 2xl:w-[620px] lg:translate-x-0"
              : "pointer-events-none h-0 w-0 overflow-hidden opacity-0 lg:ml-0 lg:w-0 lg:translate-x-6"
          }`}
        >
          {hasStagedFiles && (
            <StagedFilePreviewPanel
              files={stagedFiles}
              selectedIndex={selectedPreviewIdx}
              onSelectIndex={setSelectedPreviewIdx}
              onRemoveFile={handleRemoveStaged}
            />
          )}
        </div>
      </div>
    </AppShell>
  );
}
