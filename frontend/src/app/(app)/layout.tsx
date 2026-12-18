"use client";

/**
 * App shell — deliberately almost nothing. The main experience is the
 * oval screen (see (app)/chat/page.tsx); Settings/Memory/Automation
 * are quiet sub-pages reached from the wordmark/gear and carry their
 * own back affordance. The voice player stays mounted globally so
 * TTS continues across sub-pages, and the safety mode chosen in
 * Settings is applied to the chat WebSocket by the voice hook.
 */
import DonnaVoicePlayer from "@/components/voice/DonnaVoicePlayer";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="h-screen w-full overflow-hidden bg-black text-white">
      <div className="h-full w-full overflow-hidden">{children}</div>
      <DonnaVoicePlayer />
    </div>
  );
}
