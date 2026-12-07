"use client";

import { useRef, useState, type DragEvent } from "react";

import { Icon, Spinner, cx } from "./ui";

const MAX_FILES = 5;
const MAX_FILE_MB = 50;

export function validateSelection(files: File[]): string[] {
  const errors: string[] = [];
  if (files.length === 0) errors.push("Choose at least one CSV file.");
  if (files.length > MAX_FILES) errors.push(`Upload at most ${MAX_FILES} files.`);
  for (const file of files) {
    if (!file.name.toLowerCase().endsWith(".csv")) errors.push(`${file.name}: only .csv files are supported.`);
    if (file.size > MAX_FILE_MB * 1024 * 1024) errors.push(`${file.name}: larger than ${MAX_FILE_MB} MB.`);
    if (file.size === 0) errors.push(`${file.name}: the file is empty.`);
  }
  const names = files.map((f) => f.name.toLowerCase());
  if (new Set(names).size !== names.length) errors.push("File names must be unique.");
  return errors;
}

export function UploadDropzone({
  disabled,
  busy = false,
  onFiles,
}: {
  disabled?: boolean;
  busy?: boolean;
  onFiles: (files: File[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const accept = (list: FileList | null) => {
    const files = Array.from(list ?? []);
    const problems = validateSelection(files);
    setErrors(problems);
    if (problems.length === 0) onFiles(files);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (!disabled) accept(event.dataTransfer.files);
  };

  return (
    <div>
      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-disabled={disabled}
        aria-label="Upload CSV files"
        onClick={() => !disabled && input.current?.click()}
        onKeyDown={(e) => {
          if (!disabled && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            input.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cx(
          "group flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors",
          "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500",
          dragging ? "border-brand-500 bg-brand-50" : "border-slate-200 bg-slate-50/60 hover:border-brand-400 hover:bg-brand-50/40",
          disabled && !busy && "cursor-not-allowed opacity-60",
          busy && "cursor-wait",
        )}
      >
        <span className="mb-4 flex size-12 items-center justify-center rounded-xl bg-white text-brand-600 shadow-card ring-1 ring-slate-200 transition-colors group-hover:ring-brand-200">
          {busy ? <Spinner className="size-5" label="Uploading" /> : <Icon name="upload" className="size-6" />}
        </span>
        <p className="text-base font-semibold text-slate-900">
          {busy ? "Loading and profiling your files…" : "Drop 1–5 related CSV files here"}
        </p>
        <p className="mt-1 text-sm text-slate-600">
          {busy ? "This usually takes a few seconds." : <>or <span className="font-medium text-brand-700 underline-offset-2 group-hover:underline">browse your computer</span></>}
        </p>
        <p className="mt-4 text-xs text-slate-500">
          UTF-8 or Windows-1255 (Hebrew) · comma or semicolon delimited · up to {MAX_FILE_MB} MB each
        </p>
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          multiple
          hidden
          data-testid="file-input"
          onChange={(e) => {
            accept(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {errors.length > 0 && (
        <ul role="alert" className="mt-3 space-y-1 px-2 text-sm text-rose-700">
          {errors.map((e) => (
            <li key={e} dir="auto">
              {e}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
