import type { CaptureStatus } from "@/lib/api/types";

export const STATUS_LABELS: Record<CaptureStatus, string> = {
  waiting_admission: "Waiting to be admitted",
  capturing: "Capturing",
  processing: "Processing",
  done: "Draft ready",
  failed: "Capture failed",
};

const BADGE_STYLES: Record<CaptureStatus, string> = {
  waiting_admission: "bg-accent-soft text-accent-ink",
  capturing: "bg-foreground text-white",
  processing: "bg-accent-soft text-accent-ink",
  done: "bg-brand-soft text-brand-ink",
  failed: "bg-red-100 text-red-800",
};

/** An imported file is transcribed, not captured live. */
const IMPORT_LABELS: Partial<Record<CaptureStatus, string>> = {
  capturing: "Transcribing",
  failed: "Import failed",
};

export function StatusBadge({ status, imported = false }: { status: CaptureStatus | null; imported?: boolean }) {
  if (!status) {
    return <span className="text-sm text-muted">Loading status…</span>;
  }
  const pulsing = status === "capturing" || status === "waiting_admission" || status === "processing";
  return (
    <span
      role="status"
      aria-live="polite"
      className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-[13px] font-semibold ${BADGE_STYLES[status]}`}
    >
      <span
        aria-hidden="true"
        className={`h-1.75 w-1.75 rounded-full ${status === "capturing" ? "bg-accent" : "bg-current"} ${pulsing ? "animate-pulse" : ""}`}
      />
      {(imported && IMPORT_LABELS[status]) || STATUS_LABELS[status]}
    </span>
  );
}
