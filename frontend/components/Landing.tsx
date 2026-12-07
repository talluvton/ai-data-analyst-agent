"use client";

import { UploadDropzone } from "./UploadDropzone";
import { DISCLOSURE, ErrorBanner, Logo } from "./ui";

export function Landing({
  busy,
  error,
  errorDetails,
  notice,
  onUpload,
  onDismissError,
}: {
  busy: boolean;
  error: string | null;
  errorDetails?: string[];
  notice: string | null;
  onUpload: (files: File[]) => void;
  onDismissError: () => void;
}) {
  return (
    <div className="flex flex-1 flex-col">
      <header className="px-6 py-4">
        <Logo />
      </header>
      <main className="flex flex-1 items-center justify-center px-6 pb-10 pt-2">
        <div className="w-full max-w-xl space-y-6">
          <div className="text-center">
            <h1 className="text-balance text-3xl font-semibold tracking-tight text-slate-900 sm:text-4xl">
              Ask questions across your CSV files
            </h1>
            <p className="mt-3 text-base leading-relaxed text-slate-600">
              Upload up to five related tables, review how they connect, and get answers backed by the SQL that
              actually ran, with result tables and charts.
            </p>
          </div>
          {notice && (
            <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
              {notice}
            </p>
          )}
          {error && (
            <ErrorBanner title="Could not create the workspace" message={error} details={errorDetails} onDismiss={onDismissError} />
          )}
          <UploadDropzone disabled={busy} busy={busy} onFiles={onUpload} />
          <p className="text-center text-xs leading-relaxed text-slate-500">{DISCLOSURE}</p>
        </div>
      </main>
    </div>
  );
}
