'use client';

import { useEffect, useRef } from 'react';
import { useBehaviorStore, ownerAllowed } from '@/store/behaviorStore';
import { useAvatarStore, type MouthCue } from '@/store/avatarStore';

interface SyncPayload {
  audio: string;
  visemes?: {
    mouthCues?: Array<{ start: number; end: number; value: string }>;
  };
  text?: string;
}

/**
 * Sequential chunk playback for progressive (streaming) TTS.
 * Each `play-donna-voice` event is queued; chunks play back-to-back in order,
 * each driving its own viseme timeline. Interrupt clears the queue.
 */
export default function DonnaVoicePlayer() {
  const { setState, setIsSpeaking, clearInterrupt } = useBehaviorStore();
  const { setUtterance, clearUtterance } = useAvatarStore();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const queueRef = useRef<SyncPayload[]>([]);
  const playingRef = useRef(false);
  const generationRef = useRef(0);
  const stoppingRef = useRef(false);

  useEffect(() => {
    const stopCurrent = () => {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.src = '';
        audioRef.current = null;
      }
      playingRef.current = false;
    };

    const playNext = async () => {
      if (playingRef.current) return;
      const next = queueRef.current.shift();
      if (!next?.audio) {
        setIsSpeaking(false);
        // Don't flash IDLE on a locked screen — the owner-lock loop owns
        // the resting state (LOCKED/UNRECOGNIZED) while unauthorized.
        const st = useBehaviorStore.getState();
        if (ownerAllowed(st.ownerStatus)) setState('IDLE');
        else setState(st.ownerStatus === 'unrecognized' ? 'UNRECOGNIZED' : 'LOCKED');
        clearUtterance();
        return;
      }
      playingRef.current = true;
      const myGen = generationRef.current;

      const cues: MouthCue[] = next.visemes?.mouthCues ?? [];
      setUtterance(cues);

      const audio = new Audio(next.audio);
      audioRef.current = audio;
      const advance = () => {
        if (generationRef.current !== myGen) return; // interrupted
        if (audioRef.current === audio) audioRef.current = null;
        playingRef.current = false;
        void playNext();
      };
      audio.onplay = () => {
        if (generationRef.current !== myGen) { audio.pause(); return; }
        setState('SPEAKING');
        setIsSpeaking(true);
      };
      audio.onended = advance;
      audio.onerror = () => {
        console.error('[DONNA voice] audio playback error:', audio.error?.message);
        advance();
      };

      try {
        await audio.play();
      } catch (e) {
        console.error('[DONNA voice] audio.play() rejected:', e);
        advance();
      }
    };

    const stopAll = () => {
      if (stoppingRef.current) return;
      stoppingRef.current = true;
      try {
        generationRef.current += 1;
        queueRef.current = [];
        stopCurrent();
        setIsSpeaking(false);
        clearUtterance();
      } finally {
        stoppingRef.current = false;
      }
    };

    const playVoice = (event: Event) => {
      const { fullSyncPayload } = (event as CustomEvent<{ fullSyncPayload: SyncPayload }>).detail;
      if (!fullSyncPayload?.audio) return;
      queueRef.current.push(fullSyncPayload);
      void playNext();
    };

    window.addEventListener('play-donna-voice', playVoice);
    const unsubscribe = useBehaviorStore.subscribe((state) => {
      if (state.interruptRequested) {
        clearInterrupt(); // clear FIRST so re-entrant notifications terminate
        stopAll();
      }
    });

    return () => {
      window.removeEventListener('play-donna-voice', playVoice);
      unsubscribe();
      stopAll();
    };
  }, [clearInterrupt, clearUtterance, setIsSpeaking, setState, setUtterance]);

  return null;
}
