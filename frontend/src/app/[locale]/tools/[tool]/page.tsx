"use client";

import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  Clock,
  Eraser,
  FileImage,
  FileOutput,
  GripVertical,
  HardDrive,
  Loader2,
  Lock,
  Plus,
  RotateCcw,
  RotateCw,
  ScanText,
  SlidersHorizontal,
  Trash2,
  Unlock,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import React, { useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/layout/AppShell";
import { DropzoneAcceptMode, FileDropzone } from "@/components/pdf/FileDropzone";
import { JobStatusCard } from "@/components/pdf/JobStatusCard";
import { ResultPreviewPanel } from "@/components/pdf/ResultPreviewPanel";
import { useStagedFiles } from "@/context/StagedFilesContext";
import { ApiError, apiRequest } from "@/lib/api";
import type { InspectedPdfItem, JobOut } from "@/lib/types";

const PdfEditorStudio = dynamic(
  () => import("@/components/pdf/PdfEditorStudio").then((mod) => mod.PdfEditorStudio),
  {
    ssr: false,
    loading: () => (
      <div className="flex min-h-[360px] items-center justify-center rounded-2xl border border-slate-200 bg-white shadow-sm">
        <Loader2 className="h-6 w-6 animate-spin text-brand-600" />
      </div>
    ),
  }
);

const VALID_TOOLS = new Set([
  "merge",
  "split",
  "organize",
  "images",
  "images-to-pdf",
  "pdf-to-images",
  "protect",
  "unlock",
  "office-to-pdf",
  "ocr",
  "sanitize",
]);

const COMING_SOON_TOOLS = new Set<string>([]);

interface OrganizeRow {
  page: number;
  rotate: number;
}

interface MergePageEntry {
  uid: string;
  fileIndex: number;
  fileName: string;
  page: number;
  rotate: number;
}

function acceptModeForTool(tool: string): DropzoneAcceptMode {
  if (tool === "images-to-pdf") return "image";
  if (tool === "office-to-pdf") return "office";
  if (tool === "ocr") return "ocr";
  if (tool === "sanitize") return "sanitize";
  return "pdf";
}

export default function ToolWorkspacePage() {
  const params = useParams<{ tool: string }>();
  const tool = params.tool;
  const t = useTranslations("tools");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  const { getMatchingFiles } = useStagedFiles();

  const isProtectGroup = tool === "protect" || tool === "unlock" || tool === "sanitize";
  const isImagesGroup = tool === "images" || tool === "images-to-pdf" || tool === "pdf-to-images";
  const isEditorGroup = tool === "organize" || tool === "ocr";

  const [securityMode, setSecurityMode] = useState<"protect" | "unlock" | "sanitize">(
    tool === "unlock" ? "unlock" : tool === "sanitize" ? "sanitize" : "protect"
  );
  const [imagesMode, setImagesMode] = useState<"images-to-pdf" | "pdf-to-images">(
    tool === "pdf-to-images" ? "pdf-to-images" : "images-to-pdf"
  );
  const [editorMode, setEditorMode] = useState<"organize" | "ocr">(
    tool === "ocr" ? "ocr" : "organize"
  );

  const effectiveTool = isProtectGroup
    ? securityMode
    : isImagesGroup
      ? imagesMode
      : isEditorGroup
        ? editorMode
        : tool;
  const displayKey = isProtectGroup ? "protect" : isImagesGroup ? "images" : isEditorGroup ? "organize" : tool;
  const isPasswordOwnMode = effectiveTool === "protect" || effectiveTool === "unlock";

  const [files, setFiles] = useState<File[]>(() =>
    getMatchingFiles(acceptModeForTool(effectiveTool), effectiveTool === "merge" || effectiveTool === "images-to-pdf")
  );
  const [outputName, setOutputName] = useState(effectiveTool === "images-to-pdf" ? "images.pdf" : "merged.pdf");
  const [splitMode, setSplitMode] = useState<"range" | "each">("range");
  const [ranges, setRanges] = useState("1-2");
  const [imageFormat, setImageFormat] = useState<"png" | "jpg">("png");
  const [dpi, setDpi] = useState(150);
  const [pdfPassword, setPdfPassword] = useState("");
  const [allowPrint, setAllowPrint] = useState(true);
  const [allowCopy, setAllowCopy] = useState(false);
  const [ocrLang, setOcrLang] = useState("aze+eng+rus");
  const [ocrOutputMode, setOcrOutputMode] = useState<"pdf" | "txt">("pdf");
  const [ocrDpi, setOcrDpi] = useState(200);
  const [stripAnnotations, setStripAnnotations] = useState(true);
  const [saveToStorage, setSaveToStorage] = useState(false);
  const [organizeRows, setOrganizeRows] = useState<OrganizeRow[]>([
    { page: 1, rotate: 0 },
    { page: 2, rotate: 90 },
  ]);

  const [inspecting, setInspecting] = useState(false);
  const [hasEncryptedPdf, setHasEncryptedPdf] = useState(false);
  const [sourcePdfPassword, setSourcePdfPassword] = useState("");
  const [mergePages, setMergePages] = useState<MergePageEntry[]>([]);
  const [defaultMergePages, setDefaultMergePages] = useState<MergePageEntry[]>([]);
  const [dragPageIdx, setDragPageIdx] = useState<number | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [cooldownLeft, setCooldownLeft] = useState(0);
  const submitCooldownUntilRef = useRef<number>(0);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobOut | null>(null);

  const isCoolingDown = cooldownLeft > 0;

  useEffect(() => {
    if (!isCoolingDown) return;
    const timer = setInterval(() => {
      const remaining = Math.max(0, Math.ceil((submitCooldownUntilRef.current - Date.now()) / 1000));
      setCooldownLeft(remaining);
      if (remaining <= 0) {
        clearInterval(timer);
      }
    }, 200);
    return () => clearInterval(timer);
  }, [isCoolingDown]);

  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed") return;
    const timer = setInterval(async () => {
      try {
        const updated = await apiRequest<JobOut>(`/jobs/${job.id}`);
        setJob(updated);
      } catch {
        // retry on next tick
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [job]);

  useEffect(() => {
    if (isPasswordOwnMode || effectiveTool === "organize") {
      setHasEncryptedPdf(false);
      setSourcePdfPassword("");
      return;
    }
    const pdfFiles = files.filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    if (pdfFiles.length === 0) {
      setHasEncryptedPdf(false);
      setSourcePdfPassword("");
      setMergePages([]);
      setDefaultMergePages([]);
      return;
    }
    let cancelled = false;
    if (effectiveTool === "merge") {
      setInspecting(true);
    }
    const form = new FormData();
    pdfFiles.forEach((f) => form.append("files", f));
    apiRequest<{ files: InspectedPdfItem[] }>("/tools/inspect-pdf", {
      method: "POST",
      body: form,
    })
      .then((res) => {
        if (cancelled) return;
        const encryptedFound = res.files.some((info) => info.encrypted);
        setHasEncryptedPdf(encryptedFound);
        if (!encryptedFound) {
          setSourcePdfPassword("");
        }
        if (effectiveTool === "merge") {
          const plan: MergePageEntry[] = [];
          res.files.forEach((info, fileIdx) => {
            for (let p = 1; p <= info.page_count; p += 1) {
              plan.push({
                uid: `${fileIdx}-${p}-${info.name}`,
                fileIndex: fileIdx,
                fileName: info.name,
                page: p,
                rotate: 0,
              });
            }
          });
          setMergePages(plan);
          setDefaultMergePages(plan);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHasEncryptedPdf(false);
          if (effectiveTool === "merge") {
            setMergePages([]);
            setDefaultMergePages([]);
          }
        }
      })
      .finally(() => {
        if (!cancelled && effectiveTool === "merge") setInspecting(false);
      });
    return () => {
      cancelled = true;
    };
  }, [effectiveTool, isPasswordOwnMode, files]);

  if (!VALID_TOOLS.has(tool)) {
    return (
      <AppShell>
        <p className="text-sm text-rose-600">Unknown tool.</p>
      </AppShell>
    );
  }

  if (COMING_SOON_TOOLS.has(tool)) {
    return (
      <AppShell>
        <Link
          href={`/${locale}/dashboard`}
          className="mb-5 inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-brand-700"
        >
          <ArrowLeft className="h-4 w-4" />
          {t("back")}
        </Link>
        <div className="mx-auto max-w-xl rounded-2xl border border-dashed border-amber-300 bg-white p-10 text-center shadow-sm">
          <div className="mx-auto mb-4 inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-50 text-amber-600">
            <Clock className="h-6 w-6" />
          </div>
          <div className="mb-2 inline-flex rounded-full border border-amber-200 bg-amber-50 px-3 py-0.5 text-xs font-semibold text-amber-700">
            {tCommon("comingSoon")}
          </div>
          <h1 className="text-xl font-bold text-slate-900">{t(`${tool}.title`)}</h1>
          <p className="mt-2 text-sm text-slate-600">{tCommon("comingSoonDesc")}</p>
        </div>
      </AppShell>
    );
  }

  const isMulti = effectiveTool === "merge" || effectiveTool === "images-to-pdf";

  function switchSecurityMode(next: "protect" | "unlock" | "sanitize") {
    if (next === securityMode) return;
    setSecurityMode(next);
    setPdfPassword("");
    setSourcePdfPassword("");
    setHasEncryptedPdf(false);
    setSaveToStorage(false);
    setError(null);
    setJob(null);
    setFiles(getMatchingFiles(acceptModeForTool(next), false));
  }

  function switchEditorMode(next: "organize" | "ocr") {
    if (next === editorMode) return;
    setEditorMode(next);
    setSourcePdfPassword("");
    setHasEncryptedPdf(false);
    setSaveToStorage(false);
    setError(null);
    setJob(null);
    if (next === "ocr") {
      setFiles(getMatchingFiles(acceptModeForTool("ocr"), false));
    }
  }

  function switchImagesMode(next: "images-to-pdf" | "pdf-to-images") {
    if (next === imagesMode) return;
    setImagesMode(next);
    setSaveToStorage(false);
    setError(null);
    setJob(null);
    setFiles(getMatchingFiles(acceptModeForTool(next), next === "images-to-pdf"));
    if (next === "images-to-pdf") {
      setOutputName("images.pdf");
    }
  }

  function moveMergePage(from: number, to: number) {
    if (to < 0 || to >= mergePages.length || from === to) return;
    const next = [...mergePages];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setMergePages(next);
  }

  function rotateMergePage(idx: number) {
    setMergePages((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, rotate: (item.rotate + 90) % 360 } : item))
    );
  }

  function removeMergePage(idx: number) {
    setMergePages((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (files.length === 0 || submitting) return;
    const now = Date.now();
    if (now < submitCooldownUntilRef.current) {
      setCooldownLeft(Math.max(1, Math.ceil((submitCooldownUntilRef.current - now) / 1000)));
      return;
    }
    submitCooldownUntilRef.current = now + 3000;
    setCooldownLeft(3);
    setError(null);
    setSubmitting(true);
    setJob(null);

    try {
      const form = new FormData();
      if (isMulti) {
        files.forEach((f) => form.append("files", f));
        form.append("output_name", outputName);
        if (tool === "merge" && mergePages.length > 0) {
          form.append(
            "page_plan_json",
            JSON.stringify(
              mergePages.map((entry) => ({
                file_index: entry.fileIndex,
                page: entry.page,
                rotate: entry.rotate,
              }))
            )
          );
        }
      } else {
        form.append("file", files[0]);
      }

      if (effectiveTool === "split") {
        form.append("mode", splitMode);
        form.append("ranges", ranges);
      } else if (effectiveTool === "organize") {
        form.append("operations_json", JSON.stringify(organizeRows));
      } else if (effectiveTool === "pdf-to-images") {
        form.append("image_format", imageFormat);
        form.append("dpi", String(dpi));
      } else if (effectiveTool === "protect") {
        form.append("user_password", pdfPassword);
        form.append("allow_print", String(allowPrint));
        form.append("allow_copy", String(allowCopy));
      } else if (effectiveTool === "unlock") {
        form.append("password", pdfPassword);
      } else if (effectiveTool === "ocr") {
        form.append("lang", ocrLang);
        form.append("output_mode", ocrOutputMode);
        form.append("dpi", String(ocrDpi));
      } else if (effectiveTool === "sanitize") {
        form.append("strip_annotations", String(stripAnnotations));
      }

      if (!isPasswordOwnMode && hasEncryptedPdf && sourcePdfPassword) {
        form.append("pdf_password", sourcePdfPassword);
      }

      form.append("save_to_storage", String(saveToStorage));

      const created = await apiRequest<JobOut>(`/tools/${effectiveTool}`, {
        method: "POST",
        body: form,
      });
      setJob(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Request failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShell>
      <Link
        href={`/${locale}/dashboard`}
        className="mb-5 inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-brand-700"
      >
        <ArrowLeft className="h-4 w-4" />
        {t("back")}
      </Link>

      <div className="mb-6">
        <h1 className="text-2xl font-bold text-slate-900">{t(`${displayKey}.title`)}</h1>
        <p className="mt-1 text-sm text-slate-600">{t(`${displayKey}.desc`)}</p>
      </div>

      {isProtectGroup && (
        <div className="mb-6 w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm">
          <div className="relative grid grid-cols-3">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-0 w-1/3 rounded-xl bg-brand-600 shadow-sm transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
              style={{
                transform: `translateX(${
                  securityMode === "protect" ? 0 : securityMode === "unlock" ? 100 : 200
                }%)`,
              }}
            />
            <button
              type="button"
              onClick={() => switchSecurityMode("protect")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                securityMode === "protect" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <Lock className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeProtect")}</span>
            </button>
            <button
              type="button"
              onClick={() => switchSecurityMode("unlock")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                securityMode === "unlock" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <Unlock className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeUnlock")}</span>
            </button>
            <button
              type="button"
              onClick={() => switchSecurityMode("sanitize")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                securityMode === "sanitize" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <Eraser className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeSanitize")}</span>
            </button>
          </div>
        </div>
      )}

      {isEditorGroup && (
        <div className="mb-6 w-full max-w-md rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm">
          <div className="relative grid grid-cols-2">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-0 w-1/2 rounded-xl bg-brand-600 shadow-sm transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
              style={{ transform: `translateX(${editorMode === "organize" ? 0 : 100}%)` }}
            />
            <button
              type="button"
              onClick={() => switchEditorMode("organize")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                editorMode === "organize" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <SlidersHorizontal className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeEditor")}</span>
            </button>
            <button
              type="button"
              onClick={() => switchEditorMode("ocr")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                editorMode === "ocr" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <ScanText className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeOcr")}</span>
            </button>
          </div>
        </div>
      )}

      {isImagesGroup && (
        <div className="mb-6 w-full max-w-md rounded-2xl border border-slate-200 bg-white p-1.5 shadow-sm">
          <div className="relative grid grid-cols-2">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-0 w-1/2 rounded-xl bg-brand-600 shadow-sm transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
              style={{ transform: `translateX(${imagesMode === "images-to-pdf" ? 0 : 100}%)` }}
            />
            <button
              type="button"
              onClick={() => switchImagesMode("images-to-pdf")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                imagesMode === "images-to-pdf" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <FileImage className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modeImagesToPdf")}</span>
            </button>
            <button
              type="button"
              onClick={() => switchImagesMode("pdf-to-images")}
              className={`relative z-10 flex h-10 w-full min-w-0 items-center justify-center gap-1.5 rounded-xl px-3 text-center text-xs font-semibold transition-colors duration-200 sm:text-sm ${
                imagesMode === "pdf-to-images" ? "text-white" : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <FileOutput className="h-4 w-4 shrink-0" />
              <span className="truncate">{t("modePdfToImages")}</span>
            </button>
          </div>
        </div>
      )}

      {isEditorGroup && editorMode === "organize" ? (
        <div key="editor-studio" className="animate-tab-panel">
          <PdfEditorStudio />
        </div>
      ) : (
      <div key={effectiveTool} className="animate-tab-panel grid items-stretch gap-6 lg:grid-cols-2">
        <div className="flex flex-col space-y-6">
          <form
            onSubmit={(e) => void handleSubmit(e)}
            className="flex flex-1 flex-col justify-between space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
          >
            <div className="space-y-6">
            <FileDropzone
              files={files}
              onChange={setFiles}
              multiple={isMulti}
              reorderable={isMulti}
              acceptMode={acceptModeForTool(effectiveTool)}
            />

            {isMulti && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">{t("outputName")}</label>
                <input
                  type="text"
                  value={outputName}
                  onChange={(e) => setOutputName(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                />
              </div>
            )}

            {tool === "merge" && files.length > 0 && (
              <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-xs font-bold text-slate-800">{t("pageOrderTitle")}</h2>
                    <p className="text-[11px] text-slate-500">{t("pageOrderHint")}</p>
                  </div>
                  {mergePages.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setMergePages(defaultMergePages)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <RotateCcw className="h-3 w-3" />
                      {t("resetOrder")}
                    </button>
                  )}
                </div>

                {inspecting ? (
                  <div className="flex items-center gap-2 py-4 text-xs text-slate-500">
                    <Loader2 className="h-4 w-4 animate-spin text-brand-600" />
                    <span>{t("inspectingPages")}</span>
                  </div>
                ) : (
                  <ul className="max-h-64 divide-y divide-slate-200 overflow-y-auto rounded-xl border border-slate-200 bg-white">
                    {mergePages.map((entry, idx) => (
                      <li
                        key={`${entry.uid}-${idx}`}
                        draggable
                        onDragStart={() => setDragPageIdx(idx)}
                        onDragOver={(e) => e.preventDefault()}
                        onDrop={(e) => {
                          e.preventDefault();
                          if (dragPageIdx !== null && dragPageIdx !== idx) {
                            moveMergePage(dragPageIdx, idx);
                          }
                          setDragPageIdx(null);
                        }}
                        onDragEnd={() => setDragPageIdx(null)}
                        className={`flex items-center justify-between gap-2 px-3 py-2 text-xs transition ${
                          dragPageIdx === idx ? "bg-brand-50 opacity-70" : "hover:bg-slate-50"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <GripVertical className="h-3.5 w-3.5 shrink-0 cursor-grab text-slate-400" />
                          <span className="shrink-0 rounded bg-brand-50 px-1.5 py-0.5 font-semibold text-brand-700">
                            {t("fileShort", { n: entry.fileIndex + 1 })}
                          </span>
                          <span className="shrink-0 font-semibold text-slate-800">
                            {t("pageShort", { n: entry.page })}
                          </span>
                          <span className="truncate text-slate-500">{entry.fileName}</span>
                          {entry.rotate > 0 && (
                            <span className="shrink-0 rounded bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-700">
                              {entry.rotate}°
                            </span>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => moveMergePage(idx, idx - 1)}
                            className="rounded p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                          >
                            <ArrowUp className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === mergePages.length - 1}
                            onClick={() => moveMergePage(idx, idx + 1)}
                            className="rounded p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                          >
                            <ArrowDown className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => rotateMergePage(idx)}
                            className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
                          >
                            <RotateCw className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={mergePages.length <= 1}
                            onClick={() => removeMergePage(idx)}
                            className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {tool === "split" && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("splitMode")}</label>
                  <select
                    value={splitMode}
                    onChange={(e) => setSplitMode(e.target.value as "range" | "each")}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  >
                    <option value="range">{t("splitRange")}</option>
                    <option value="each">{t("splitEach")}</option>
                  </select>
                </div>
                {splitMode === "range" && (
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">{t("rangesLabel")}</label>
                    <input
                      type="text"
                      required
                      value={ranges}
                      onChange={(e) => setRanges(e.target.value)}
                      placeholder="1-3, 5, 8-10"
                      className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                    />
                  </div>
                )}
              </div>
            )}

            {tool === "organize" && (
              <div className="space-y-3">
                <p className="text-xs text-slate-600">{t("organizeHint")}</p>
                {organizeRows.map((row, idx) => (
                  <div key={idx} className="flex items-center gap-3">
                    <input
                      type="number"
                      min={1}
                      value={row.page}
                      onChange={(e) => {
                        const next = [...organizeRows];
                        next[idx] = { ...row, page: Math.max(1, Number(e.target.value)) };
                        setOrganizeRows(next);
                      }}
                      placeholder={t("pageNumber")}
                      className="w-28 rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    />
                    <select
                      value={row.rotate}
                      onChange={(e) => {
                        const next = [...organizeRows];
                        next[idx] = { ...row, rotate: Number(e.target.value) };
                        setOrganizeRows(next);
                      }}
                      className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
                    >
                      <option value={0}>0°</option>
                      <option value={90}>90°</option>
                      <option value={180}>180°</option>
                      <option value={270}>270°</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => setOrganizeRows(organizeRows.filter((_, i) => i !== idx))}
                      className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-rose-600"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() => setOrganizeRows([...organizeRows, { page: organizeRows.length + 1, rotate: 0 }])}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t("addPageRow")}
                </button>
              </div>
            )}

            {effectiveTool === "pdf-to-images" && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("imageFormat")}</label>
                  <select
                    value={imageFormat}
                    onChange={(e) => setImageFormat(e.target.value as "png" | "jpg")}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  >
                    <option value="png">PNG</option>
                    <option value="jpg">JPG</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("dpi")}</label>
                  <input
                    type="number"
                    min={72}
                    max={300}
                    value={dpi}
                    onChange={(e) => setDpi(Number(e.target.value))}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
              </div>
            )}

            {isPasswordOwnMode && (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("pdfPassword")}</label>
                  <input
                    type="password"
                    required
                    value={pdfPassword}
                    onChange={(e) => setPdfPassword(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
                {securityMode === "protect" && (
                  <div className="flex flex-wrap gap-5 text-sm text-slate-700">
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={allowPrint} onChange={(e) => setAllowPrint(e.target.checked)} />
                      {t("allowPrint")}
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={allowCopy} onChange={(e) => setAllowCopy(e.target.checked)} />
                      {t("allowCopy")}
                    </label>
                  </div>
                )}
              </div>
            )}

            {effectiveTool === "ocr" && (
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("ocrLang")}</label>
                  <select
                    value={ocrLang}
                    onChange={(e) => setOcrLang(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  >
                    <option value="aze+eng+rus">AZ + EN + RU</option>
                    <option value="aze">AZ</option>
                    <option value="eng">EN</option>
                    <option value="rus">RU</option>
                    <option value="aze+eng">AZ + EN</option>
                    <option value="aze+rus">AZ + RU</option>
                    <option value="eng+rus">EN + RU</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("ocrOutputMode")}</label>
                  <select
                    value={ocrOutputMode}
                    onChange={(e) => setOcrOutputMode(e.target.value as "pdf" | "txt")}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  >
                    <option value="pdf">{t("ocrSearchablePdf")}</option>
                    <option value="txt">{t("ocrPlainText")}</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">{t("dpi")}</label>
                  <input
                    type="number"
                    min={120}
                    max={300}
                    value={ocrDpi}
                    onChange={(e) => setOcrDpi(Number(e.target.value))}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                  />
                </div>
              </div>
            )}

            {effectiveTool === "sanitize" && (
              <label className="flex items-center gap-2.5 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={stripAnnotations}
                  onChange={(e) => setStripAnnotations(e.target.checked)}
                />
                {t("stripAnnotations")}
              </label>
            )}

            {!isPasswordOwnMode && hasEncryptedPdf && (
              <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                <label className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
                  <Lock className="h-3.5 w-3.5 text-amber-600" />
                  {t("encryptedPdfDetected")}
                </label>
                <input
                  type="password"
                  required
                  value={sourcePdfPassword}
                  onChange={(e) => setSourcePdfPassword(e.target.value)}
                  placeholder={t("encryptedPdfPlaceholder")}
                  className="w-full rounded-xl border border-amber-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                />
              </div>
            )}

            </div>

            <div className="space-y-3 pt-2">
              <button
                type="button"
                role="switch"
                aria-checked={saveToStorage}
                onClick={() => setSaveToStorage((prev) => !prev)}
                className={`flex w-full items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-left transition ${
                  saveToStorage
                    ? "border-brand-300 bg-brand-50/70 text-brand-900"
                    : "border-slate-200 bg-slate-50/60 text-slate-700 hover:border-slate-300 hover:bg-slate-50"
                }`}
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <HardDrive
                    className={`h-4 w-4 shrink-0 ${saveToStorage ? "text-brand-600" : "text-slate-400"}`}
                  />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold">{t("saveToStorageLabel")}</div>
                    <div className="text-[11px] text-slate-500">{t("saveToStorageHint")}</div>
                  </div>
                </div>
                <span
                  aria-hidden="true"
                  className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
                    saveToStorage ? "bg-brand-600" : "bg-slate-300"
                  }`}
                >
                  <span
                    className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition-transform ${
                      saveToStorage ? "translate-x-4" : "translate-x-1"
                    }`}
                  />
                </span>
              </button>

              {error && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={
                  submitting ||
                  cooldownLeft > 0 ||
                  files.length === 0 ||
                  (!isPasswordOwnMode && hasEncryptedPdf && !sourcePdfPassword.trim()) ||
                  (tool === "merge" && mergePages.length === 0 && files.length < 2)
                }
                className="w-full rounded-xl bg-brand-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:opacity-50"
              >
                {submitting ? t("processing") : t("process")}
              </button>
            </div>
          </form>

          {job && <JobStatusCard job={job} />}
        </div>

        <div className="flex flex-col">
          <ResultPreviewPanel job={job} />
        </div>
      </div>
      )}
    </AppShell>
  );
}
