import { ImportMeetingForm } from "@/components/ImportMeetingForm";
import { StartMeetingForm } from "@/components/StartMeetingForm";
import { USE_MOCK_API } from "@/lib/config";

export default function NewMeetingPage() {
  return (
    <section className="w-full max-w-2xl px-5 py-8 md:px-14 md:py-10">
      <h1 className="font-display text-4xl font-extrabold tracking-[-0.025em]">Start a meeting capture</h1>
      <p className="mt-2 mb-8 text-[15px] leading-relaxed text-secondary">
        {USE_MOCK_API
          ? "Try the capture flow with fictional data for the internal demo."
          : "Paste a Google Meet link to request the visible Baraza assistant."}
      </p>
      <StartMeetingForm />
      {!USE_MOCK_API && (
        <>
          <h2 id="import" className="mt-12 font-display text-2xl font-bold">Import a file</h2>
          <p className="mt-2 mb-6 text-[15px] leading-relaxed text-secondary">
            The assistant could not join, or the meeting was elsewhere? Import its recording or
            transcript instead.
          </p>
          <ImportMeetingForm />
        </>
      )}
    </section>
  );
}
