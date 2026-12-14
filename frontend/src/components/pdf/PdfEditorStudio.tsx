"use client";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Copy,
  Eraser,
  FilePlus2,
  GripVertical,
  HardDrive,
  Highlighter,
  ImagePlus,
  Loader2,
  MousePointer2,
  PencilLine,
  PenTool,
  RotateCcw,
  RotateCw,
  Save,
  Square,
  Stamp,
  Trash2,
  Type,
  Undo2,
  Upload,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useEffect, useRef, useState } from "react";

import { FileDropzone } from "@/components/pdf/FileDropzone";
import { JobStatusCard } from "@/components/pdf/JobStatusCard";
import { useStagedFiles } from "@/context/StagedFilesContext";
import { ApiError, apiRequest, editorPageImageUrl } from "@/lib/api";
import type { EditorSessionResponse, JobOut } from "@/lib/types";

type EditorTool = "select" | "editText" | "text" | "whiteout" | "redact" | "highlight" | "draw" | "stamp";

interface PdfTextBlock {
  id: string;
  text: string;
  x: number;
  y: number;
  w: number;
  h: number;
  fontSize: number;
  bgColor: string;
  color: string;
}

interface Annotation {
  id: string;
  type: "text" | "whiteout" | "redact" | "highlight" | "draw" | "stamp" | "image";
  x: number;
  y: number;
  w: number;
  h: number;
  origW?: number;
  origH?: number;
  sourceBlockId?: string;
  text?: string;
  fontSize?: number;
  bold?: boolean;
  color?: string;
  bgColor?: string;
  opacity?: number;
  angle?: number;
  strokeWidth?: number;
  points?: { x: number; y: number }[];
  imageKey?: string;
  imagePreviewUrl?: string;
}

interface PageCrop {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

interface EditorPageState {
  uid: string;
  sourcePage: number | null;
  blank: boolean;
  rotate: number;
  width: number;
  height: number;
  crop: PageCrop;
  annotations: Annotation[];
}

const STAMP_PRESETS = [
  "TƏSDİQ EDİLDİ",
  "MƏXFİ",
  "NÜSXƏ",
  "TƏCİLİ",
  "ÖDƏNİLDİ",
  "APPROVED",
  "CONFIDENTIAL",
  "DRAFT",
];

const COLOR_SWATCHES = ["#0F172A", "#047857", "#1D4ED8", "#DC2626", "#D97706", "#64748B"];
const HIGHLIGHT_SWATCHES = ["#FACC15", "#4ADE80", "#38BDF8", "#F472B6"];

function uid(): string {
  return `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

export function PdfEditorStudio() {
  const t = useTranslations("editor");
  const tTools = useTranslations("tools");
  const { getMatchingFiles } = useStagedFiles();
  const autoLoadedRef = useRef(false);

  const [sourceFile, setSourceFile] = useState<File | null>(null);
  const [session, setSession] = useState<EditorSessionResponse | null>(null);
  const [loadingSession, setLoadingSession] = useState(false);

  const [pages, setPages] = useState<EditorPageState[]>([]);
  const [history, setHistory] = useState<EditorPageState[][]>([]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [dragThumbIdx, setDragThumbIdx] = useState<number | null>(null);

  const [activeTool, setActiveTool] = useState<EditorTool>("select");
  const [selectedAnnId, setSelectedAnnId] = useState<string | null>(null);
  const [inlineEditAnnId, setInlineEditAnnId] = useState<string | null>(null);
  const [textBlocksByPage, setTextBlocksByPage] = useState<Record<number, PdfTextBlock[]>>({});
  const [loadingTextBlocks, setLoadingTextBlocks] = useState(false);
  const [drawColor, setDrawColor] = useState("#1D4ED8");
  const [drawWidth, setDrawWidth] = useState(2.5);
  const [activeStroke, setActiveStroke] = useState<{ x: number; y: number }[] | null>(null);

  const [headerText, setHeaderText] = useState("");
  const [footerText, setFooterText] = useState("");
  const [addPageNumbers, setAddPageNumbers] = useState(false);

  const [overlayFiles, setOverlayFiles] = useState<Record<string, File>>({});
  const [saveToStorage, setSaveToStorage] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobOut | null>(null);
  const [zoom, setZoom] = useState(100);

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const previewBoxRef = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef(100);
  const imgInputRef = useRef<HTMLInputElement | null>(null);
  const dragMoveRef = useRef<{
    annId: string;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);

  useEffect(() => {
    if (autoLoadedRef.current || sourceFile || session) return;
    const matched = getMatchingFiles("pdf", false);
    if (matched.length > 0) {
      autoLoadedRef.current = true;
      void handleFileSelect(matched);
    }
  }, [getMatchingFiles, sourceFile, session]);

  useEffect(() => {
    zoomRef.current = zoom;
  }, [zoom]);

  useEffect(() => {
    const viewport = previewBoxRef.current;
    if (!viewport || !session) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const oldZoom = zoomRef.current;
      const step = e.deltaY < 0 ? 15 : -15;
      const nextZoom = Math.max(50, Math.min(300, oldZoom + step));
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
  }, [session, activeIdx]);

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

  const activePage = pages[activeIdx] || null;
  const selectedAnn = activePage?.annotations.find((a) => a.id === selectedAnnId) || null;
  const activeTextBlocks =
    activePage && !activePage.blank && activePage.sourcePage ? textBlocksByPage[activePage.sourcePage] : undefined;

  useEffect(() => {
    if (activeTool !== "editText" || !session || !activePage || activePage.blank || !activePage.sourcePage) {
      return;
    }
    const srcPage = activePage.sourcePage;
    if (textBlocksByPage[srcPage]) return;

    let cancelled = false;
    setLoadingTextBlocks(true);
    apiRequest<{ page: number; blocks: PdfTextBlock[] }>(
      `/tools/editor/session/${encodeURIComponent(session.session_id)}/page/${srcPage}/text-blocks`
    )
      .then((res) => {
        if (!cancelled) {
          setTextBlocksByPage((prev) => ({ ...prev, [srcPage]: res.blocks }));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to detect text blocks");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingTextBlocks(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeTool, session, activePage, textBlocksByPage]);

  function handleSelectTextBlock(block: PdfTextBlock) {
    if (!activePage) return;
    const existing = activePage.annotations.find((a) => a.sourceBlockId === block.id);
    if (existing) {
      setSelectedAnnId(existing.id);
      setInlineEditAnnId(existing.id);
      return;
    }
    const newId = uid();
    const created: Annotation = {
      id: newId,
      type: "text",
      x: block.x,
      y: block.y,
      w: block.w,
      h: block.h,
      origW: block.w,
      origH: block.h,
      sourceBlockId: block.id,
      text: block.text,
      fontSize: block.fontSize,
      bold: false,
      color: block.color,
      bgColor: block.bgColor,
    };
    updateActivePage((p) => ({ ...p, annotations: [...p.annotations, created] }), true);
    setSelectedAnnId(newId);
    setInlineEditAnnId(newId);
  }

  function commitPages(next: EditorPageState[]) {
    setHistory((prev) => [...prev.slice(-29), pages]);
    setPages(next);
  }

  function undo() {
    setHistory((prev) => {
      if (prev.length === 0) return prev;
      const previous = prev[prev.length - 1];
      setPages(previous);
      setActiveIdx((cur) => Math.min(cur, Math.max(0, previous.length - 1)));
      setSelectedAnnId(null);
      return prev.slice(0, -1);
    });
  }

  async function handleFileSelect(incoming: File[]) {
    const file = incoming[0];
    if (!file) return;
    setError(null);
    setJob(null);
    setLoadingSession(true);
    setSourceFile(file);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiRequest<EditorSessionResponse>("/tools/editor/session", {
        method: "POST",
        body: form,
      });
      setSession(res);
      setPages(
        res.pages.map((p) => ({
          uid: uid(),
          sourcePage: p.page,
          blank: false,
          rotate: 0,
          width: p.width,
          height: p.height,
          crop: { top: 0, bottom: 0, left: 0, right: 0 },
          annotations: [],
        }))
      );
      setHistory([]);
      setActiveIdx(0);
      setSelectedAnnId(null);
      setOverlayFiles({});
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load PDF");
      setSourceFile(null);
      setSession(null);
    } finally {
      setLoadingSession(false);
    }
  }

  function resetEditor() {
    setSourceFile(null);
    setSession(null);
    setPages([]);
    setHistory([]);
    setSaveToStorage(false);
    setSelectedAnnId(null);
    setInlineEditAnnId(null);
    setTextBlocksByPage({});
    setJob(null);
    setError(null);
  }

  function movePage(from: number, to: number) {
    if (to < 0 || to >= pages.length || from === to) return;
    const next = [...pages];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    commitPages(next);
    setActiveIdx(to);
  }

  function rotatePage(idx: number, delta: number) {
    commitPages(
      pages.map((p, i) => (i === idx ? { ...p, rotate: (p.rotate + delta + 360) % 360 } : p))
    );
  }

  function duplicatePage(idx: number) {
    const target = pages[idx];
    if (!target) return;
    const copy: EditorPageState = {
      ...target,
      uid: uid(),
      crop: { ...target.crop },
      annotations: target.annotations.map((a) => ({
        ...a,
        id: uid(),
        points: a.points ? a.points.map((pt) => ({ ...pt })) : undefined,
      })),
    };
    const next = [...pages];
    next.splice(idx + 1, 0, copy);
    commitPages(next);
    setActiveIdx(idx + 1);
  }

  function insertBlankPage() {
    const blank: EditorPageState = {
      uid: uid(),
      sourcePage: null,
      blank: true,
      rotate: 0,
      width: 595.28,
      height: 841.89,
      crop: { top: 0, bottom: 0, left: 0, right: 0 },
      annotations: [],
    };
    const next = [...pages];
    const insertAt = pages.length === 0 ? 0 : activeIdx + 1;
    next.splice(insertAt, 0, blank);
    commitPages(next);
    setActiveIdx(insertAt);
    setSelectedAnnId(null);
  }

  function deletePage(idx: number) {
    if (pages.length <= 1) return;
    const next = pages.filter((_, i) => i !== idx);
    commitPages(next);
    setActiveIdx(Math.min(activeIdx, next.length - 1));
    setSelectedAnnId(null);
  }

  function reverseAllPages() {
    commitPages([...pages].reverse());
    setActiveIdx(0);
    setSelectedAnnId(null);
  }

  function updateActivePage(updater: (p: EditorPageState) => EditorPageState, pushHistory = true) {
    const next = pages.map((p, i) => (i === activeIdx ? updater(p) : p));
    if (pushHistory) {
      commitPages(next);
    } else {
      setPages(next);
    }
  }

  function updateAnnotation(annId: string, patch: Partial<Annotation>, pushHistory = false) {
    updateActivePage(
      (p) => ({
        ...p,
        annotations: p.annotations.map((a) => (a.id === annId ? { ...a, ...patch } : a)),
      }),
      pushHistory
    );
  }

  function deleteAnnotation(annId: string) {
    updateActivePage(
      (p) => ({
        ...p,
        annotations: p.annotations.filter((a) => a.id !== annId),
      }),
      true
    );
    if (selectedAnnId === annId) setSelectedAnnId(null);
  }

  function getCanvasCoords(e: React.PointerEvent<HTMLDivElement>): { x: number; y: number } | null {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0 || rect.height === 0) return null;
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    };
  }

  function handleCanvasPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if (!activePage) return;
    const coords = getCanvasCoords(e);
    if (!coords) return;

    if (activeTool === "draw") {
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      setActiveStroke([coords]);
      return;
    }

    if (activeTool === "select" || activeTool === "editText") {
      setSelectedAnnId(null);
      setInlineEditAnnId(null);
      return;
    }

    const newId = uid();
    let created: Annotation;
    if (activeTool === "text") {
      created = {
        id: newId,
        type: "text",
        x: Math.min(0.65, coords.x),
        y: Math.min(0.9, coords.y),
        w: 0.32,
        h: 0.06,
        text: "Yeni mətn",
        fontSize: 14,
        bold: false,
        color: "#0F172A",
        bgColor: "#FFFFFF",
      };
    } else if (activeTool === "whiteout") {
      created = {
        id: newId,
        type: "whiteout",
        x: Math.min(0.7, coords.x),
        y: Math.min(0.92, coords.y),
        w: 0.28,
        h: 0.05,
        color: "#FFFFFF",
      };
    } else if (activeTool === "redact") {
      created = {
        id: newId,
        type: "redact",
        x: Math.min(0.7, coords.x),
        y: Math.min(0.92, coords.y),
        w: 0.28,
        h: 0.045,
        color: "#000000",
      };
    } else if (activeTool === "highlight") {
      created = {
        id: newId,
        type: "highlight",
        x: Math.min(0.65, coords.x),
        y: Math.min(0.94, coords.y),
        w: 0.34,
        h: 0.032,
        color: "#FACC15",
        opacity: 0.38,
      };
    } else {
      created = {
        id: newId,
        type: "stamp",
        x: Math.min(0.66, coords.x),
        y: Math.min(0.88, coords.y),
        w: 0.3,
        h: 0.085,
        text: "TƏSDİQ EDİLDİ",
        color: "#DC2626",
        angle: -14,
      };
    }

    updateActivePage((p) => ({ ...p, annotations: [...p.annotations, created] }), true);
    setSelectedAnnId(newId);
    setActiveTool("select");
  }

  function handleCanvasPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const coords = getCanvasCoords(e);
    if (!coords) return;

    if (activeStroke) {
      setActiveStroke((prev) => (prev ? [...prev, coords] : null));
      return;
    }

    const drag = dragMoveRef.current;
    if (drag) {
      const dx = coords.x - drag.startX;
      const dy = coords.y - drag.startY;
      updateAnnotation(
        drag.annId,
        {
          x: Math.max(0, Math.min(0.95, drag.origX + dx)),
          y: Math.max(0, Math.min(0.95, drag.origY + dy)),
        },
        false
      );
    }
  }

  function handleCanvasPointerUp() {
    if (activeStroke && activeStroke.length >= 2) {
      const drawAnn: Annotation = {
        id: uid(),
        type: "draw",
        x: 0,
        y: 0,
        w: 1,
        h: 1,
        color: drawColor,
        strokeWidth: drawWidth,
        points: activeStroke,
      };
      updateActivePage((p) => ({ ...p, annotations: [...p.annotations, drawAnn] }), true);
      setSelectedAnnId(drawAnn.id);
    }
    setActiveStroke(null);
    dragMoveRef.current = null;
  }

  function handleAddOverlayImage(file: File | undefined) {
    if (!file || !activePage) return;
    const key = `img_${uid()}`;
    const previewUrl = URL.createObjectURL(file);
    setOverlayFiles((prev) => ({ ...prev, [key]: file }));
    const ann: Annotation = {
      id: uid(),
      type: "image",
      x: 0.58,
      y: 0.72,
      w: 0.28,
      h: 0.12,
      imageKey: key,
      imagePreviewUrl: previewUrl,
    };
    updateActivePage((p) => ({ ...p, annotations: [...p.annotations, ann] }), true);
    setSelectedAnnId(ann.id);
    setActiveTool("select");
  }

  async function handleExport() {
    if (!sourceFile || pages.length === 0) return;
    setError(null);
    setSubmitting(true);
    setJob(null);

    try {
      const usedKeys = new Set<string>();
      const operations = pages.map((p) => {
        const cleanAnns = p.annotations.map((a) => {
          if (a.type === "image" && a.imageKey) usedKeys.add(a.imageKey);
          const { imagePreviewUrl: _ignore, id: _id, ...payload } = a;
          return payload;
        });
        return {
          page: p.sourcePage,
          blank: p.blank,
          rotate: p.rotate,
          crop: p.crop,
          annotations: cleanAnns,
        };
      });

      const form = new FormData();
      form.append("file", sourceFile);
      form.append("operations_json", JSON.stringify(operations));
      form.append(
        "global_options_json",
        JSON.stringify({
          headerText,
          footerText,
          addPageNumbers,
        })
      );

      const keysList: string[] = [];
      usedKeys.forEach((k) => {
        const f = overlayFiles[k];
        if (f) {
          keysList.push(k);
          form.append("overlay_images", f);
        }
      });
      form.append("overlay_keys_json", JSON.stringify(keysList));
      form.append("save_to_storage", String(saveToStorage));

      const created = await apiRequest<JobOut>("/tools/organize", {
        method: "POST",
        body: form,
      });
      setJob(created);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Export failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (!session) {
    const featureItems = [
      { icon: PencilLine, label: t("toolEditText"), accent: "bg-emerald-50 text-emerald-700" },
      { icon: Type, label: t("toolText"), accent: "bg-sky-50 text-sky-700" },
      { icon: Stamp, label: t("toolStamp"), accent: "bg-rose-50 text-rose-700" },
      { icon: Highlighter, label: t("toolHighlight"), accent: "bg-amber-50 text-amber-700" },
      { icon: PenTool, label: t("toolDraw"), accent: "bg-indigo-50 text-indigo-700" },
      { icon: ImagePlus, label: t("toolImage"), accent: "bg-purple-50 text-purple-700" },
    ];
    return (
      <div className="space-y-4">
        <div className="grid items-stretch gap-6 lg:grid-cols-2">
          <div className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex min-h-[52px] items-center gap-2 border-b border-slate-200 px-5 py-3 text-sm font-bold text-slate-900">
              <Upload className="h-4 w-4 text-brand-600" />
              <span>{tTools("dropTitle")}</span>
            </div>
            <div className="flex flex-1 flex-col justify-center p-5">
              {loadingSession ? (
                <div className="flex min-h-[280px] items-center justify-center gap-3 text-sm font-medium text-slate-600">
                  <Loader2 className="h-5 w-5 animate-spin text-brand-600" />
                  <span>{t("loadingSession")}</span>
                </div>
              ) : (
                <FileDropzone files={sourceFile ? [sourceFile] : []} onChange={(f) => void handleFileSelect(f)} acceptMode="pdf" />
              )}
              {error && (
                <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
                  {error}
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex min-h-[52px] items-center gap-2 border-b border-slate-200 px-5 py-3 text-sm font-bold text-slate-900">
              <PencilLine className="h-4 w-4 text-brand-600" />
              <span>{tTools("modeEditor")}</span>
            </div>
            <div className="flex flex-1 flex-col justify-between gap-4 p-5">
              <p className="text-xs leading-relaxed text-slate-600">{t("clickCanvasHint")}</p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {featureItems.map((item) => {
                  const FIcon = item.icon;
                  return (
                    <div
                      key={item.label}
                      className="flex flex-col items-start gap-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3.5"
                    >
                      <div className={`inline-flex h-8 w-8 items-center justify-center rounded-lg ${item.accent}`}>
                        <FIcon className="h-4 w-4" />
                      </div>
                      <span className="text-xs font-semibold text-slate-800">{item.label}</span>
                    </div>
                  );
                })}
              </div>
              <p className="rounded-xl border border-brand-100 bg-brand-50/50 px-3.5 py-2.5 text-[11px] font-medium text-brand-800">
                {t("editTextHint")}
              </p>
            </div>
          </div>
        </div>
        {job && <JobStatusCard job={job} />}
      </div>
    );
  }

  const isSwapped = activePage && (activePage.rotate === 90 || activePage.rotate === 270);
  const aspectRatio = activePage
    ? isSwapped
      ? `${activePage.height} / ${activePage.width}`
      : `${activePage.width} / ${activePage.height}`
    : "595 / 842";

  const toolButtons: { id: EditorTool; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
    { id: "select", label: t("toolSelect"), icon: MousePointer2 },
    { id: "editText", label: t("toolEditText"), icon: PencilLine },
    { id: "text", label: t("toolText"), icon: Type },
    { id: "whiteout", label: t("toolWhiteout"), icon: Eraser },
    { id: "redact", label: t("toolRedact"), icon: Square },
    { id: "highlight", label: t("toolHighlight"), icon: Highlighter },
    { id: "draw", label: t("toolDraw"), icon: PenTool },
    { id: "stamp", label: t("toolStamp"), icon: Stamp },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-3 shadow-sm">
        <div className="flex flex-wrap items-center gap-1.5">
          {toolButtons.map((btn) => {
            const Icon = btn.icon;
            const active = activeTool === btn.id;
            return (
              <button
                key={btn.id}
                type="button"
                onClick={() => setActiveTool(btn.id)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-semibold transition ${
                  active
                    ? "bg-brand-600 text-white shadow-sm"
                    : "bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {btn.label}
              </button>
            );
          })}

          <button
            type="button"
            onClick={() => imgInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
          >
            <ImagePlus className="h-3.5 w-3.5" />
            {t("toolImage")}
          </button>
          <input
            ref={imgInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="hidden"
            onChange={(e) => {
              handleAddOverlayImage(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={history.length === 0}
            onClick={undo}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            <Undo2 className="h-3.5 w-3.5" />
            {t("undo")}
          </button>
          <button
            type="button"
            onClick={insertBlankPage}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <FilePlus2 className="h-3.5 w-3.5" />
            {t("addBlank")}
          </button>
          <button
            type="button"
            onClick={reverseAllPages}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <ArrowUpDown className="h-3.5 w-3.5" />
            {t("reversePages")}
          </button>
          <button
            type="button"
            onClick={resetEditor}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-2.5 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
          >
            <Upload className="h-3.5 w-3.5" />
            {t("changeFile")}
          </button>
          <button
            type="button"
            role="switch"
            aria-checked={saveToStorage}
            onClick={() => setSaveToStorage((prev) => !prev)}
            title={tTools("saveToStorageHint")}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
              saveToStorage
                ? "border-brand-300 bg-brand-50 text-brand-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            <HardDrive className={`h-3.5 w-3.5 ${saveToStorage ? "text-brand-600" : "text-slate-400"}`} />
            <span>{tTools("saveToStorageLabel")}</span>
            <span
              aria-hidden="true"
              className={`relative ml-0.5 inline-flex h-4 w-7 items-center rounded-full transition-colors ${
                saveToStorage ? "bg-brand-600" : "bg-slate-300"
              }`}
            >
              <span
                className={`inline-block h-3 w-3 transform rounded-full bg-white shadow transition-transform ${
                  saveToStorage ? "translate-x-3.5" : "translate-x-0.5"
                }`}
              />
            </span>
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => void handleExport()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-brand-700 disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
            {t("exportPdf")}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}

      {job && <JobStatusCard job={job} />}

      <div className="grid items-stretch gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
        <div className="flex h-full flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="flex min-h-[52px] items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-900">{t("pagesTitle", { n: pages.length })}</h2>
            <span className="max-w-[160px] truncate text-xs text-slate-500">{session.filename}</span>
          </div>
          <div className="max-h-[680px] flex-1 space-y-2.5 overflow-y-auto p-3.5">
            {pages.map((p, idx) => {
              const isSelected = idx === activeIdx;
              return (
                <div
                  key={p.uid}
                  draggable
                  onDragStart={() => setDragThumbIdx(idx)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (dragThumbIdx !== null && dragThumbIdx !== idx) {
                      movePage(dragThumbIdx, idx);
                    }
                    setDragThumbIdx(null);
                  }}
                  onDragEnd={() => setDragThumbIdx(null)}
                  onClick={() => {
                    setActiveIdx(idx);
                    setSelectedAnnId(null);
                  }}
                  className={`cursor-pointer rounded-xl border p-2 transition ${
                    isSelected
                      ? "border-brand-600 bg-brand-50/40 ring-2 ring-brand-100"
                      : "border-slate-200 bg-white hover:border-slate-300"
                  }`}
                >
                  <div className="flex items-center gap-2.5">
                    <GripVertical className="h-4 w-4 shrink-0 cursor-grab text-slate-400" />
                    <div className="flex h-16 w-12 shrink-0 items-center justify-center overflow-hidden rounded border border-slate-200 bg-slate-50">
                      {p.blank || !p.sourcePage ? (
                        <span className="text-[9px] font-semibold text-slate-400">A4</span>
                      ) : (
                        <img
                          src={editorPageImageUrl(session.session_id, p.sourcePage, 0.35)}
                          alt={`Page ${p.sourcePage}`}
                          style={{ transform: `rotate(${p.rotate}deg)` }}
                          className="max-h-full max-w-full object-contain transition-transform"
                        />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between text-xs font-semibold text-slate-800">
                        <span>
                          #{idx + 1} · {p.blank ? t("blankPage") : tTools("pageShort", { n: p.sourcePage || 1 })}
                        </span>
                        {p.annotations.length > 0 && (
                          <span className="rounded-full bg-brand-600 px-1.5 py-0.5 text-[10px] text-white">
                            {p.annotations.length}
                          </span>
                        )}
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => movePage(idx, idx - 1)}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-30"
                        >
                          <ArrowUp className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          disabled={idx === pages.length - 1}
                          onClick={() => movePage(idx, idx + 1)}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-30"
                        >
                          <ArrowDown className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => rotatePage(idx, -90)}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100"
                        >
                          <RotateCcw className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => rotatePage(idx, 90)}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100"
                        >
                          <RotateCw className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => duplicatePage(idx)}
                          title={t("duplicate")}
                          className="rounded border border-slate-200 p-1 text-slate-600 hover:bg-slate-100"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          disabled={pages.length <= 1}
                          onClick={() => deletePage(idx)}
                          className="rounded border border-slate-200 p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex h-full min-w-0 flex-col space-y-4">
          <div className="flex min-w-0 flex-1 flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex min-h-[52px] flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
              <p className="text-xs font-medium text-slate-600">{t("clickCanvasHint")}</p>
              <div className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 p-0.5 text-xs">
                <button
                  type="button"
                  disabled={zoom <= 50}
                  onClick={() => setZoom((z) => Math.max(50, z - 15))}
                  className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                  aria-label="Zoom out"
                >
                  <ZoomOut className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setZoom(100)}
                  className="min-w-[44px] text-center font-mono text-[11px] font-semibold text-slate-700"
                >
                  {zoom}%
                </button>
                <button
                  type="button"
                  disabled={zoom >= 300}
                  onClick={() => setZoom((z) => Math.min(300, z + 15))}
                  className="rounded-lg p-1 text-slate-700 hover:bg-white disabled:opacity-40"
                  aria-label="Zoom in"
                >
                  <ZoomIn className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <div className="flex min-w-0 flex-1 flex-col p-4">

            {activeTool === "editText" && (
              <div className="mb-3 flex items-center justify-between gap-2 rounded-xl border border-brand-200 bg-brand-50/60 px-3 py-2 text-xs text-brand-900">
                <span className="font-medium">
                  {loadingTextBlocks
                    ? t("editTextLoading")
                    : activeTextBlocks && activeTextBlocks.length === 0
                      ? t("editTextNone")
                      : t("editTextHint")}
                </span>
                {loadingTextBlocks && <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-brand-600" />}
              </div>
            )}

            {activeTool === "draw" && (
              <div className="mb-3 flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 px-3 py-2 text-xs">
                <span className="font-semibold text-slate-700">{t("color")}:</span>
                {COLOR_SWATCHES.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setDrawColor(c)}
                    className={`h-5 w-5 rounded-full border-2 ${drawColor === c ? "border-brand-600 scale-110" : "border-white"}`}
                    style={{ backgroundColor: c }}
                  />
                ))}
                <span className="ml-2 font-semibold text-slate-700">{t("stroke")}:</span>
                <input
                  type="range"
                  min={1}
                  max={8}
                  step={0.5}
                  value={drawWidth}
                  onChange={(e) => setDrawWidth(Number(e.target.value))}
                  className="w-24"
                />
              </div>
            )}

            {activePage && (
              <div
                ref={previewBoxRef}
                className="flex h-[640px] max-h-[75vh] w-full min-w-0 overflow-auto rounded-xl bg-slate-100 p-4"
              >
                <div className="m-auto w-fit shrink-0">
                <div
                  ref={canvasRef}
                  style={{ aspectRatio, width: `${Math.round(540 * (zoom / 100))}px` }}
                  onPointerDown={handleCanvasPointerDown}
                  onPointerMove={handleCanvasPointerMove}
                  onPointerUp={handleCanvasPointerUp}
                  className={`relative select-none overflow-hidden rounded-lg border border-slate-300 bg-white shadow-md ${
                    activeTool === "select" ? "cursor-default" : "cursor-crosshair"
                  }`}
                >
                  {!activePage.blank && activePage.sourcePage && (
                    <img
                      src={editorPageImageUrl(session.session_id, activePage.sourcePage, 1.5)}
                      alt={`Editor page ${activePage.sourcePage}`}
                      draggable={false}
                      style={{ transform: `rotate(${activePage.rotate}deg)` }}
                      className="pointer-events-none h-full w-full object-contain"
                    />
                  )}

                  {(activePage.crop.top > 0 ||
                    activePage.crop.bottom > 0 ||
                    activePage.crop.left > 0 ||
                    activePage.crop.right > 0) && (
                    <div
                      className="pointer-events-none absolute border-2 border-dashed border-rose-500/80"
                      style={{
                        top: `${activePage.crop.top * 100}%`,
                        bottom: `${activePage.crop.bottom * 100}%`,
                        left: `${activePage.crop.left * 100}%`,
                        right: `${activePage.crop.right * 100}%`,
                      }}
                    />
                  )}

                  <svg
                    viewBox="0 0 100 100"
                    preserveAspectRatio="none"
                    className="pointer-events-none absolute inset-0 h-full w-full"
                  >
                    {activePage.annotations
                      .filter((a) => a.type === "draw" && a.points && a.points.length >= 2)
                      .map((a) => (
                        <polyline
                          key={a.id}
                          fill="none"
                          stroke={a.color || "#1D4ED8"}
                          strokeWidth={(a.strokeWidth || 2.5) * 0.25}
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          points={a.points!.map((pt) => `${pt.x * 100},${pt.y * 100}`).join(" ")}
                        />
                      ))}
                    {activeStroke && activeStroke.length >= 2 && (
                      <polyline
                        fill="none"
                        stroke={drawColor}
                        strokeWidth={drawWidth * 0.25}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        points={activeStroke.map((pt) => `${pt.x * 100},${pt.y * 100}`).join(" ")}
                      />
                    )}
                  </svg>

                  {activeTool === "editText" &&
                    activePage.rotate === 0 &&
                    activeTextBlocks &&
                    activeTextBlocks.map((block) => (
                      <button
                        key={block.id}
                        type="button"
                        onPointerDown={(e) => {
                          e.stopPropagation();
                        }}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleSelectTextBlock(block);
                        }}
                        title={block.text}
                        style={{
                          left: `${block.x * 100}%`,
                          top: `${block.y * 100}%`,
                          width: `${block.w * 100}%`,
                          height: `${block.h * 100}%`,
                        }}
                        className="absolute z-10 cursor-text rounded-[2px] border border-dashed border-brand-500/45 bg-brand-400/10 transition hover:border-brand-600 hover:bg-brand-500/20"
                      />
                    ))}

                  {activePage.annotations
                    .filter((a) => a.type !== "draw")
                    .map((ann) => {
                      const isSel = ann.id === selectedAnnId;
                      const isInlineEditing = ann.type === "text" && inlineEditAnnId === ann.id;
                      const scaledFontPx = Math.max(9, (ann.fontSize || 14) * (540 / (activePage.width || 595)) * (zoom / 100));
                      return (
                        <div
                          key={ann.id}
                          onPointerDown={(e) => {
                            e.stopPropagation();
                            setSelectedAnnId(ann.id);
                            if (isInlineEditing) return;
                            if (ann.type === "text" && activeTool === "editText") {
                              return;
                            }
                            setActiveTool("select");
                            const coords = getCanvasCoords(e as unknown as React.PointerEvent<HTMLDivElement>);
                            if (coords) {
                              dragMoveRef.current = {
                                annId: ann.id,
                                startX: coords.x,
                                startY: coords.y,
                                origX: ann.x,
                                origY: ann.y,
                              };
                            }
                          }}
                          onClick={(e) => {
                            if (ann.type === "text" && (activeTool === "editText" || isSel)) {
                              e.stopPropagation();
                              setSelectedAnnId(ann.id);
                              setInlineEditAnnId(ann.id);
                            }
                          }}
                          onDoubleClick={(e) => {
                            if (ann.type === "text") {
                              e.stopPropagation();
                              setSelectedAnnId(ann.id);
                              setInlineEditAnnId(ann.id);
                            }
                          }}
                          style={{
                            left: `${ann.x * 100}%`,
                            top: `${ann.y * 100}%`,
                            minWidth: `${Math.max(ann.w, ann.origW ?? 0) * 100}%`,
                            width: ann.type === "text" ? "max-content" : `${Math.max(ann.w, ann.origW ?? 0) * 100}%`,
                            minHeight: `${Math.max(ann.h, ann.origH ?? 0) * 100}%`,
                            height: ann.type === "text" ? `${Math.max(ann.h, ann.origH ?? 0) * 100}%` : `${Math.max(ann.h, ann.origH ?? 0) * 100}%`,
                            backgroundColor:
                              ann.type === "text" && ann.bgColor && ann.bgColor !== "transparent"
                                ? ann.bgColor
                                : undefined,
                          }}
                          className={`absolute flex items-center ${isInlineEditing ? "z-30 cursor-text" : "z-20 cursor-move"} ${
                            isSel ? "ring-2 ring-brand-600 ring-offset-1" : "hover:ring-1 hover:ring-brand-400"
                          }`}
                        >
                          {(ann.type === "redact" || ann.type === "whiteout") && (
                            <div
                              className="h-full w-full border border-slate-300/60"
                              style={{ backgroundColor: ann.type === "whiteout" ? "#FFFFFF" : ann.color || "#000000" }}
                            />
                          )}
                          {ann.type === "highlight" && (
                            <div
                              className="h-full w-full"
                              style={{ backgroundColor: ann.color || "#FACC15", opacity: ann.opacity ?? 0.38 }}
                            />
                          )}
                          {ann.type === "text" &&
                            (isInlineEditing ? (
                              <input
                                type="text"
                                autoFocus
                                size={Math.max(4, (ann.text ?? "").length + 2)}
                                value={ann.text ?? ""}
                                onChange={(e) => updateAnnotation(ann.id, { text: e.target.value })}
                                onBlur={() => setInlineEditAnnId(null)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter" || e.key === "Escape") {
                                    e.preventDefault();
                                    setInlineEditAnnId(null);
                                  }
                                }}
                                onPointerDown={(e) => e.stopPropagation()}
                                onClick={(e) => e.stopPropagation()}
                                style={{
                                  color: ann.color || "#0F172A",
                                  backgroundColor: ann.bgColor && ann.bgColor !== "transparent" ? ann.bgColor : "#FFFFFF",
                                  fontFamily: "Arial, Helvetica, sans-serif",
                                  fontWeight: ann.bold ? 700 : 400,
                                  fontSize: `${scaledFontPx}px`,
                                  lineHeight: 1,
                                }}
                                className="h-full min-w-full rounded-[2px] border-0 px-0.5 py-0 shadow-md outline-none"
                              />
                            ) : (
                              <div
                                className="flex h-full w-full items-center whitespace-pre px-0 leading-none"
                                style={{
                                  color: ann.color || "#0F172A",
                                  backgroundColor: ann.bgColor || "transparent",
                                  fontFamily: "Arial, Helvetica, sans-serif",
                                  fontWeight: ann.bold ? 700 : 400,
                                  fontSize: `${scaledFontPx}px`,
                                  lineHeight: 1,
                                }}
                              >
                                {ann.text}
                              </div>
                            ))}
                          {ann.type === "stamp" && (
                            <div
                              className="flex h-full w-full items-center justify-center rounded border-2 font-bold tracking-wider"
                              style={{
                                borderColor: ann.color || "#DC2626",
                                color: ann.color || "#DC2626",
                                transform: `rotate(${ann.angle ?? -14}deg)`,
                                fontSize: "12px",
                                opacity: 0.88,
                              }}
                            >
                              {ann.text}
                            </div>
                          )}
                          {ann.type === "image" && ann.imagePreviewUrl && (
                            <img
                              src={ann.imagePreviewUrl}
                              alt="Overlay"
                              draggable={false}
                              className="pointer-events-none h-full w-full object-contain"
                            />
                          )}
                        </div>
                      );
                    })}
                </div>
                </div>
              </div>
            )}
            </div>
          </div>

          <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            {selectedAnn ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold uppercase text-slate-700">
                    {t("selectedElement")}: {selectedAnn.type}
                  </span>
                  <button
                    type="button"
                    onClick={() => deleteAnnotation(selectedAnn.id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    {t("deleteElement")}
                  </button>
                </div>

                {(selectedAnn.type === "text" || selectedAnn.type === "stamp") && (
                  <div className="space-y-2">
                    <label className="block text-xs font-semibold text-slate-600">{t("textContent")}</label>
                    {selectedAnn.type === "text" ? (
                      <textarea
                        rows={2}
                        value={selectedAnn.text || ""}
                        onChange={(e) => updateAnnotation(selectedAnn.id, { text: e.target.value })}
                        className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                      />
                    ) : (
                      <>
                        <input
                          type="text"
                          value={selectedAnn.text || ""}
                          onChange={(e) => updateAnnotation(selectedAnn.id, { text: e.target.value })}
                          className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                        />
                        <div className="flex flex-wrap gap-1.5">
                          {STAMP_PRESETS.map((preset) => (
                            <button
                              key={preset}
                              type="button"
                              onClick={() => updateAnnotation(selectedAnn.id, { text: preset })}
                              className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700 hover:border-brand-500"
                            >
                              {preset}
                            </button>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                )}

                {selectedAnn.type === "text" && (
                  <div className="flex flex-wrap items-center gap-4 text-xs">
                    <label className="flex items-center gap-2 font-semibold text-slate-700">
                      {t("fontSize")}
                      <input
                        type="number"
                        min={8}
                        max={72}
                        value={selectedAnn.fontSize || 14}
                        onChange={(e) => updateAnnotation(selectedAnn.id, { fontSize: Number(e.target.value) })}
                        className="w-16 rounded-lg border border-slate-300 px-2 py-1"
                      />
                    </label>
                    <label className="flex items-center gap-1.5 font-medium text-slate-700">
                      <input
                        type="checkbox"
                        checked={Boolean(selectedAnn.bold)}
                        onChange={(e) => updateAnnotation(selectedAnn.id, { bold: e.target.checked })}
                      />
                      {t("bold")}
                    </label>
                    <label className="flex items-center gap-1.5 font-medium text-slate-700">
                      <input
                        type="checkbox"
                        checked={selectedAnn.bgColor === "#FFFFFF"}
                        onChange={(e) =>
                          updateAnnotation(selectedAnn.id, {
                            bgColor: e.target.checked ? "#FFFFFF" : "transparent",
                          })
                        }
                      />
                      {t("whiteBg")}
                    </label>
                  </div>
                )}

                {selectedAnn.type !== "whiteout" && selectedAnn.type !== "image" && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-semibold text-slate-600">{t("color")}:</span>
                    {(selectedAnn.type === "highlight" ? HIGHLIGHT_SWATCHES : COLOR_SWATCHES).map((c) => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => updateAnnotation(selectedAnn.id, { color: c })}
                        className={`h-5 w-5 rounded-full border-2 ${
                          selectedAnn.color === c ? "border-brand-600 scale-110" : "border-white"
                        }`}
                        style={{ backgroundColor: c }}
                      />
                    ))}
                  </div>
                )}

                {selectedAnn.type !== "draw" && (
                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <label className="font-semibold text-slate-600">
                      {t("width")}: {Math.round(selectedAnn.w * 100)}%
                      <input
                        type="range"
                        min={5}
                        max={95}
                        value={Math.round(selectedAnn.w * 100)}
                        onChange={(e) => updateAnnotation(selectedAnn.id, { w: Number(e.target.value) / 100 })}
                        className="mt-1 w-full"
                      />
                    </label>
                    <label className="font-semibold text-slate-600">
                      {t("height")}: {Math.round(selectedAnn.h * 100)}%
                      <input
                        type="range"
                        min={2}
                        max={60}
                        value={Math.round(selectedAnn.h * 100)}
                        onChange={(e) => updateAnnotation(selectedAnn.id, { h: Number(e.target.value) / 100 })}
                        className="mt-1 w-full"
                      />
                    </label>
                  </div>
                )}

                {selectedAnn.type === "stamp" && (
                  <label className="block text-xs font-semibold text-slate-600">
                    {t("angle")}: {selectedAnn.angle ?? -14}°
                    <input
                      type="range"
                      min={-45}
                      max={45}
                      value={selectedAnn.angle ?? -14}
                      onChange={(e) => updateAnnotation(selectedAnn.id, { angle: Number(e.target.value) })}
                      className="mt-1 w-full"
                    />
                  </label>
                )}
              </div>
            ) : (
              <p className="text-xs text-slate-500">{t("noElementSelected")}</p>
            )}

            {activePage && (
              <details className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs">
                <summary className="cursor-pointer font-bold text-slate-700">{t("cropSection")}</summary>
                <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  {(["top", "bottom", "left", "right"] as const).map((side) => (
                    <label key={side} className="font-semibold text-slate-600">
                      {t(`crop${side[0].toUpperCase()}${side.slice(1)}`)}
                      <input
                        type="number"
                        min={0}
                        max={35}
                        value={Math.round(activePage.crop[side] * 100)}
                        onChange={(e) => {
                          const val = Math.max(0, Math.min(35, Number(e.target.value))) / 100;
                          updateActivePage((p) => ({ ...p, crop: { ...p.crop, [side]: val } }), false);
                        }}
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                      />
                    </label>
                  ))}
                </div>
              </details>
            )}

            <details className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs">
              <summary className="cursor-pointer font-bold text-slate-700">{t("globalSection")}</summary>
              <div className="mt-3 space-y-2.5">
                <input
                  type="text"
                  placeholder={t("headerText")}
                  value={headerText}
                  onChange={(e) => setHeaderText(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
                <input
                  type="text"
                  placeholder={t("footerText")}
                  value={footerText}
                  onChange={(e) => setFooterText(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
                <label className="flex items-center gap-2 font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={addPageNumbers}
                    onChange={(e) => setAddPageNumbers(e.target.checked)}
                  />
                  {t("addPageNumbers")}
                </label>
              </div>
            </details>
          </div>
        </div>
      </div>
    </div>
  );
}
