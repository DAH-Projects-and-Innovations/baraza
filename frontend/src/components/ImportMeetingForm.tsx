"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { importMeeting } from "@/lib/api/captures";
import { errorMessage } from "@/lib/api/client";
import { getTemplates, type MinutesTemplate } from "@/lib/api/templates";

/** Same list as MEDIA_EXTENSIONS in backend/src/baraza/core/transcription.py, plus JSON. */
const ACCEPT = ".json,.mp3,.wav,.m4a,.aac,.ogg,.oga,.opus,.flac,.webm,.mp4,.mkv";

/** The fallback when the assistant cannot join a call: a recording or a transcript file. */
export function ImportMeetingForm() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [meetingDate, setMeetingDate] = useState("");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [templates, setTemplates] = useState<MinutesTemplate[]>([]);
  const [template, setTemplate] = useState("standard");

  useEffect(() => {
    getTemplates()
      .then((list) => {
        setTemplates(list);
        setTemplate(list.find((item) => item.default)?.id ?? "standard");
      })
      .catch(() => undefined);
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    if (!file || !title.trim() || !consent) {
      setError("Choose a file, enter a title and confirm that participants were informed.");
      return;
    }
    setError(null);
    setPending(true);
    try {
      const { capture_id } = await importMeeting({ file, title: title.trim(), template, meetingDate });
      router.push(`/meetings/${encodeURIComponent(capture_id)}`);
    } catch (error) {
      setError(errorMessage(error, "Could not import the file. Check that the API is reachable."));
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="card flex flex-col gap-5 p-8" noValidate>
      <p className="text-sm leading-relaxed text-secondary">
        A recording (audio or video) is transcribed on the server, then deleted. A transcript in
        Baraza&apos;s JSON format goes straight to the draft. Every line of a recording is attributed
        to &ldquo;Speaker 1&rdquo;: you can rename it during review.
      </p>
      <label className="flex flex-col gap-2 text-sm font-semibold">
        Recording or transcript
        <input type="file" accept={ACCEPT} required disabled={pending}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          className="field" />
      </label>
      <label className="flex flex-col gap-2 text-sm font-semibold">
        Meeting title
        <input value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200}
          required disabled={pending} placeholder="Weekly project sync" className="field" />
      </label>
      <label className="flex flex-col gap-2 text-sm font-semibold">
        Meeting date (optional)
        <input type="date" value={meetingDate} onChange={(event) => setMeetingDate(event.target.value)}
          disabled={pending} className="field" />
      </label>
      <label className="flex flex-col gap-2 text-sm font-semibold">
        Minutes template
        <select value={template} onChange={(event) => setTemplate(event.target.value)}
          className="field" disabled={pending}>
          {templates.length === 0 && (
            <option value="standard">Standard: summary, decisions and actions</option>
          )}
          {templates.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name.en ?? item.id}: {item.description.en ?? ""}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-start gap-3 rounded-xl border border-accent-line bg-accent-soft px-4 py-3 text-sm leading-normal text-accent-ink">
        <input type="checkbox" checked={consent} required disabled={pending}
          onChange={(event) => setConsent(event.target.checked)} className="mt-1 h-4 w-4 accent-[#2457f5]" />
        Participants were informed and consent to transcription and AI draft generation.
      </label>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <button type="submit" disabled={pending} className="btn btn-primary self-start">
        {pending ? "Uploading…" : "Import"}
      </button>
    </form>
  );
}
