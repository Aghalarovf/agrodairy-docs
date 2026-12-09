"use client";

import { ArrowDown, ArrowUp, FileUp, GripVertical, X } from "lucide-react";
import { useTranslations } from "next-intl";
import React, { useRef, useState } from "react";

import { formatBytes } from "@/lib/api";

export type DropzoneAcceptMode = "pdf" | "image" | "office" | "ocr" | "sanitize" | "any";

const ACCEPT_ATTR: Record<DropzoneAcceptMode, string> = {
  pdf: "application/pdf,.pdf",
  image: "image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp",
  office:
    ".docx,.xlsx,.pptx,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ocr: "application/pdf,.pdf,image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp",
  sanitize: ".pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.webp",
  any: "*/*",
};

const HINT_KEY: Record<DropzoneAcceptMode, string> = {
  pdf: "dropHintPdf",
  image: "dropHintImg",
  office: "dropHintOffice",
  ocr: "dropHintOcr",
  sanitize: "dropHintSanitize",
  any: "dropHintAny",
};

interface FileDropzoneProps {
  files: File[];
  onChange: (files: File[]) => void;
  multiple?: boolean;
  reorderable?: boolean;
  acceptMode?: DropzoneAcceptMode;
}

export function FileDropzone({
  files,
  onChange,
  multiple = false,
  reorderable = false,
  acceptMode = "pdf",
}: FileDropzoneProps) {
  const t = useTranslations("tools");
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragIdx, setDragIdx] = useState<number | null>(null);

  function addFiles(list: FileList | null) {
    if (!list || list.length === 0) return;
    const incoming = Array.from(list);
    onChange(multiple ? [...files, ...incoming] : [incoming[0]]);
  }

  function removeAt(index: number) {
    onChange(files.filter((_, i) => i !== index));
  }

  function moveItem(from: number, to: number) {
    if (to < 0 || to >= files.length || from === to) return;
    const next = [...files];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    onChange(next);
  }

  return (
    <div className="space-y-3">
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (dragIdx !== null) return;
          addFiles(e.dataTransfer.files);
        }}
        className="flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-6 py-8 text-center transition hover:border-brand-500 hover:bg-brand-50/30"
      >
        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-brand-100 text-brand-700">
          <FileUp className="h-5 w-5" />
        </div>
        <p className="text-sm font-semibold text-slate-800">{t("dropTitle")}</p>
        <p className="mt-1 text-xs text-slate-500">{t(HINT_KEY[acceptMode])}</p>
        <input
          ref={inputRef}
          type="file"
          multiple={multiple}
          accept={ACCEPT_ATTR[acceptMode]}
          className="hidden"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {files.length > 0 && (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white">
          {files.map((file, idx) => (
            <li
              key={`${file.name}-${file.size}-${idx}`}
              draggable={reorderable && files.length > 1}
              onDragStart={() => setDragIdx(idx)}
              onDragOver={(e) => {
                if (reorderable && dragIdx !== null) e.preventDefault();
              }}
              onDrop={(e) => {
                e.preventDefault();
                if (reorderable && dragIdx !== null && dragIdx !== idx) {
                  moveItem(dragIdx, idx);
                }
                setDragIdx(null);
              }}
              onDragEnd={() => setDragIdx(null)}
              className={`flex items-center justify-between gap-2 px-3 py-2.5 text-sm transition ${
                dragIdx === idx ? "bg-brand-50 opacity-70" : "hover:bg-slate-50"
              }`}
            >
              <div className="flex min-w-0 items-center gap-2">
                {reorderable && files.length > 1 && (
                  <GripVertical className="h-4 w-4 shrink-0 cursor-grab text-slate-400" />
                )}
                <span className="shrink-0 font-mono text-xs text-slate-400">#{idx + 1}</span>
                <span className="truncate font-medium text-slate-800">{file.name}</span>
                <span className="shrink-0 text-xs text-slate-500">({formatBytes(file.size)})</span>
              </div>

              <div className="flex shrink-0 items-center gap-1">
                {reorderable && files.length > 1 && (
                  <>
                    <button
                      type="button"
                      disabled={idx === 0}
                      onClick={() => moveItem(idx, idx - 1)}
                      className="rounded p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === files.length - 1}
                      onClick={() => moveItem(idx, idx + 1)}
                      className="rounded p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => removeAt(idx)}
                  className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-rose-600"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
