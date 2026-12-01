/**
 * Voice for the assistant, using the browser's own speech features (no extra service):
 * speech-to-text with the Web Speech API (Chrome, Edge, Samsung Internet and Safari) and
 * text-to-speech with speechSynthesis (all modern browsers).
 */
import { useCallback, useEffect, useRef, useState } from 'react';

interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export const VOICE_LANGS = [
  { value: 'en-KE', label: 'English' },
  { value: 'sw-KE', label: 'Kiswahili' },
];

const ERRORS: Record<string, string> = {
  'not-allowed': 'Microphone access was blocked. Allow the microphone for this site in the browser settings.',
  'service-not-allowed': 'Microphone access was blocked. Allow the microphone for this site in the browser settings.',
  'no-speech': 'No speech was heard. Press the microphone and speak again.',
  'audio-capture': 'No microphone was found.',
  network: 'Voice typing needs an internet connection in this browser.',
};

/** Speech to text. `onText` receives the words so far; `onDone` the final words. */
export function useDictation(onText: (t: string) => void, onDone: (t: string) => void) {
  const supported = typeof window !== 'undefined' && recognitionCtor() !== null;
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recognition | null>(null);
  const finalText = useRef('');

  const start = useCallback((lang: string) => {
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    setError(null);
    finalText.current = '';
    const r = new Ctor();
    r.lang = lang;
    r.interimResults = true;
    r.continuous = false;
    r.onresult = (e) => {
      let text = '';
      for (let i = 0; i < e.results.length; i++) text += e.results[i]![0]!.transcript;
      finalText.current = text.trim();
      onText(finalText.current);
    };
    r.onerror = (e) => setError(ERRORS[e.error] ?? 'Voice typing stopped. Try again.');
    r.onend = () => {
      setListening(false);
      if (finalText.current) onDone(finalText.current);
    };
    rec.current = r;
    setListening(true);
    r.start();
  }, [onText, onDone]);

  const stop = useCallback(() => rec.current?.stop(), []);
  useEffect(() => () => rec.current?.stop(), []);
  return { supported, listening, error, start, stop };
}

/** Plain words for reading aloud: no table bars, list marks or bold stars. */
export function speakable(markdown: string): string {
  return markdown
    .split('\n')
    .filter((l) => !/^\s*\|?\s*:?-{2,}/.test(l))
    .map((l) => l.replace(/^\s*([-*•]|\d+[.)])\s+/, '').replace(/\|/g, ', ').replace(/[*`#_]/g, ''))
    .join('. ')
    .replace(/KES\s?([\d,]+(?:\.\d+)?)/g, '$1 shillings')
    .replace(/(\.\s*){2,}/g, '. ')
    .trim();
}

/** Text to speech: one message at a time. */
export function useSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window;
  const [speakingId, setSpeakingId] = useState<number | null>(null);
  const speak = useCallback((id: number, text: string, lang: string) => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(speakable(text));
    u.lang = lang;
    u.onend = () => setSpeakingId(null);
    u.onerror = () => setSpeakingId(null);
    setSpeakingId(id);
    window.speechSynthesis.speak(u);
  }, [supported]);
  const stop = useCallback(() => {
    if (supported) window.speechSynthesis.cancel();
    setSpeakingId(null);
  }, [supported]);
  useEffect(() => () => { if (supported) window.speechSynthesis.cancel(); }, [supported]);
  return { supported, speakingId, speak, stop };
}
