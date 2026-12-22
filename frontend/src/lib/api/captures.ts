import { API_URL, USE_MOCK_API } from "@/lib/config";
import { ApiError, apiFetch } from "./client";
import type {
  CaptureStatus,
  CaptureStatusResponse,
  StartCaptureRequest,
  StartCaptureResponse,
} from "./types";

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// --- Simulated backend (NEXT_PUBLIC_USE_MOCK_API) -------------------------------------------
// Status is derived from the time elapsed since the mock id was issued.
const MOCK_PREFIX = "mock-";

function mockStopKey(id: string) {
  return `baraza-mock-stopped-${id}`;
}

function mockStopTime(id: string): number | null {
  try {
    const value = sessionStorage.getItem(mockStopKey(id));
    return value ? Number(value) : null;
  } catch {
    return null;
  }
}

function mockStatus(id: string): CaptureStatus {
  const now = Date.now();
  const stoppedAt = mockStopTime(id);
  if (stoppedAt !== null) return now - stoppedAt < 4000 ? "processing" : "done";
  const startedAt = Number(id.slice(MOCK_PREFIX.length));
  if (Number.isNaN(startedAt)) return "failed";
  return now - startedAt < 5000 ? "waiting_admission" : "capturing";
}
// -------------------------------------------------------------------------------------------

export async function startCapture(body: StartCaptureRequest): Promise<StartCaptureResponse> {
  if (USE_MOCK_API) {
    await delay(500);
    const capture_id = `${MOCK_PREFIX}${Date.now()}`;
    sessionStorage.setItem(`baraza-mock-title-${capture_id}`, body.title);
    return { capture_id };
  }
  return apiFetch<StartCaptureResponse>("/captures", {
    method: "POST",
    body: JSON.stringify(body),
    // A cold capture service can take most of a minute to spawn the bot (BARAZA_VEXA_TIMEOUT_SECONDS).
    signal: AbortSignal.timeout(90000),
  });
}

export async function getCaptureStatus(captureId: string): Promise<CaptureStatusResponse> {
  if (USE_MOCK_API) {
    if (!/^mock-\d+$/.test(captureId)) throw new ApiError(404, "Meeting not found");
    return {
      capture_id: captureId, meeting_id: captureId, status: mockStatus(captureId),
      title: sessionStorage.getItem(`baraza-mock-title-${captureId}`) ?? "Fictional meeting",
      simulated: true,
    };
  }
  return apiFetch<CaptureStatusResponse>(`/captures/${encodeURIComponent(captureId)}`, {
    cache: "no-store",
  });
}

export async function retryGeneration(meetingId: string): Promise<void> {
  await apiFetch(`/meetings/${encodeURIComponent(meetingId)}/retry`, { method: "POST" });
}

export async function stopCapture(captureId: string): Promise<CaptureStatusResponse | void> {
  if (USE_MOCK_API) {
    await delay(300);
    sessionStorage.setItem(mockStopKey(captureId), String(Date.now()));
    return;
  }
  return apiFetch<CaptureStatusResponse>(`/captures/${encodeURIComponent(captureId)}/stop`, { method: "POST" });
}

/** The name the assistant shows in the meeting. */
export async function getBotName(): Promise<string> {
  if (USE_MOCK_API) return "Baraza – note taker (transcribing)";
  return (await apiFetch<{ name: string }>("/captures/bot", { cache: "no-store" })).name;
}

export interface ImportRequest {
  file: File;
  title: string;
  template: string;
  /** `YYYY-MM-DD`, or empty to use the transcript's date or today. */
  meetingDate: string;
}

/**
 * `POST /imports`: create a meeting from a transcript (.json) or a recording.
 * Multipart, so it does not go through `apiFetch` (which sends JSON).
 */
export async function importMeeting(body: ImportRequest): Promise<CaptureStatusResponse> {
  const form = new FormData();
  form.set("file", body.file);
  form.set("title", body.title);
  form.set("template", body.template);
  form.set("participants_informed", "true");
  if (body.meetingDate) form.set("meeting_date", body.meetingDate);
  const response = await fetch(`${API_URL}/imports`, {
    method: "POST",
    body: form,
    credentials: "include",
    // A large recording takes a while to upload.
    signal: AbortSignal.timeout(30 * 60 * 1000),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const message = typeof payload?.detail === "string" ? payload.detail : `${response.status} ${response.statusText}`;
    throw new ApiError(response.status, message);
  }
  return (await response.json()) as CaptureStatusResponse;
}
