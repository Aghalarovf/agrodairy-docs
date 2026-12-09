"use client";

import React, { createContext, useCallback, useContext, useState } from "react";

import type { DropzoneAcceptMode } from "@/components/pdf/FileDropzone";

const OFFICE_EXTS = [".docx", ".xlsx", ".pptx"];
const IMAGE_EXTS = [".png", ".jpg", ".jpeg", ".webp"];

function matchesMode(file: File, mode: DropzoneAcceptMode): boolean {
  if (mode === "any") return true;
  const name = file.name.toLowerCase();
  const isPdf = file.type === "application/pdf" || name.endsWith(".pdf");
  const isImg = file.type.startsWith("image/") || IMAGE_EXTS.some((ext) => name.endsWith(ext));
  const isOffice = OFFICE_EXTS.some((ext) => name.endsWith(ext));

  if (mode === "pdf") return isPdf;
  if (mode === "image") return isImg;
  if (mode === "office") return isOffice;
  if (mode === "ocr") return isPdf || isImg;
  if (mode === "sanitize") return isPdf || isImg || isOffice;
  return true;
}

interface StagedFilesContextValue {
  stagedFiles: File[];
  addStagedFiles: (incoming: File[]) => void;
  removeStagedFile: (index: number) => void;
  clearStagedFiles: () => void;
  getMatchingFiles: (mode: DropzoneAcceptMode, multiple: boolean) => File[];
}

const StagedFilesContext = createContext<StagedFilesContextValue | null>(null);

export function StagedFilesProvider({ children }: { children: React.ReactNode }) {
  const [stagedFiles, setStagedFiles] = useState<File[]>([]);

  const addStagedFiles = useCallback((incoming: File[]) => {
    if (!incoming.length) return;
    setStagedFiles((prev) => {
      const existing = new Set(prev.map((f) => `${f.name}:${f.size}:${f.lastModified}`));
      const uniqueNew = incoming.filter((f) => !existing.has(`${f.name}:${f.size}:${f.lastModified}`));
      return [...prev, ...uniqueNew];
    });
  }, []);

  const removeStagedFile = useCallback((index: number) => {
    setStagedFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const clearStagedFiles = useCallback(() => {
    setStagedFiles([]);
  }, []);

  const getMatchingFiles = useCallback(
    (mode: DropzoneAcceptMode, multiple: boolean): File[] => {
      const matched = stagedFiles.filter((f) => matchesMode(f, mode));
      if (matched.length === 0) return [];
      return multiple ? matched : [matched[0]];
    },
    [stagedFiles]
  );

  return (
    <StagedFilesContext.Provider
      value={{
        stagedFiles,
        addStagedFiles,
        removeStagedFile,
        clearStagedFiles,
        getMatchingFiles,
      }}
    >
      {children}
    </StagedFilesContext.Provider>
  );
}

export function useStagedFiles(): StagedFilesContextValue {
  const ctx = useContext(StagedFilesContext);
  if (!ctx) throw new Error("useStagedFiles must be used inside StagedFilesProvider");
  return ctx;
}
