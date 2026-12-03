import { useId, type ReactNode } from "react";
import { copy } from "../copy";

/** Text whose **runs** are bold (copy.ts marks the words a sentence stresses that way). */
export function Rich({ text }: { text: string }): ReactNode {
  return text.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}

/**
 * A sentence of the book in Literata with one word marked: tint, weight and a dotted underline, so it never relies on
 * colour alone; a screen reader hears "Marked word: …".
 */
export function Marked({ before, word, after }: { before: string; word: string; after: string }) {
  const id = useId();
  return (
    <>
      <p className="m-0 font-serif text-lg leading-relaxed">
        {before}
        <mark aria-describedby={id} className="rounded-sm bg-accent-soft px-0.5 font-semibold text-foreground underline decoration-dotted decoration-2 underline-offset-4">{word}</mark>
        {after}
      </p>
      <span id={id} className="sr-only">{copy.listen.marked(word)}</span>
    </>
  );
}

/** The headphones of a listen note. */
export const EAR = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-0.5 size-5 flex-none text-primary" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <path d="M4 15v-3a8 8 0 0 1 16 0v3" /><rect x="3" y="14" width="4.5" height="6.5" rx="1.5" /><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5" />
  </svg>
);

/** A small headphones icon for a button or a muted line. */
export const EAR_SMALL = (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
    <path d="M4 15v-3a8 8 0 0 1 16 0v3" /><rect x="3" y="14" width="4.5" height="6.5" rx="1.5" /><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5" />
  </svg>
);

/** A listen note: an invitation to listen, never an alert (`--accent-soft`, the headphones, role="note"). */
export function ListenNote({ children }: { children: ReactNode }) {
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-xl bg-accent-soft px-3 py-2.5 text-sm text-foreground">
      {EAR}
      <div className="m-0 min-w-0 grow">{children}</div>
    </div>
  );
}
