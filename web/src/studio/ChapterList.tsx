import { useState } from "react";
import type { Chapter } from "../api/types";
import { copy } from "../copy";

const ROW = 36; // px, fixed so the window can be worked out without measuring
const VIEW = 320; // px of rows shown at once
const OVERSCAN = 8;
/** Up to this many chapters every row is rendered; past it only the rows in view are. */
export const WINDOW_AFTER = 100;

interface Props {
  chapters: Chapter[];
  /** The chapter numbers (`n`) that are selected. */
  selected: number[];
  onChange: (selected: number[]) => void;
}

export function ChapterList({ chapters, selected, onChange }: Props) {
  const [top, setTop] = useState(0);
  const [anchor, setAnchor] = useState<number | null>(null);
  const chosen = new Set(selected);
  const windowed = chapters.length > WINDOW_AFTER;
  const first = windowed ? Math.max(0, Math.floor(top / ROW) - OVERSCAN) : 0;
  const last = windowed ? Math.min(chapters.length, Math.ceil((top + VIEW) / ROW) + OVERSCAN) : chapters.length;

  function toggle(index: number, on: boolean, range: boolean) {
    const next = new Set(chosen);
    const [from, to] = range && anchor !== null ? [Math.min(anchor, index), Math.max(anchor, index)] : [index, index];
    for (let i = from; i <= to; i++) {
      const n = chapters[i]!.n;
      if (on) next.add(n);
      else next.delete(n);
    }
    setAnchor(index);
    onChange(chapters.filter((c) => next.has(c.n)).map((c) => c.n));
  }

  if (chapters.length === 0) return <p>{copy.book.noChapters}</p>;
  return (
    <section aria-label={copy.book.chapters}>
      <div className="chapter-bar">
        <button type="button" onClick={() => onChange(chapters.map((c) => c.n))}>{copy.book.all}</button>
        <button type="button" onClick={() => onChange([])}>{copy.book.none}</button>
        <span aria-live="polite">{copy.book.selected(chosen.size, chapters.length)}</span>
      </div>
      <div
        className="chapter-list"
        style={{ height: Math.min(VIEW, chapters.length * ROW), overflowY: "auto" }}
        onScroll={windowed ? (e) => setTop(e.currentTarget.scrollTop) : undefined}
      >
        <div style={{ height: chapters.length * ROW, position: "relative" }}>
          {chapters.slice(first, last).map((c, k) => {
            const index = first + k;
            return (
              <label
                key={c.n}
                className="chapter-row"
                style={{ position: "absolute", top: index * ROW, height: ROW, left: 0, right: 0 }}
              >
                <input
                  type="checkbox"
                  checked={chosen.has(c.n)}
                  onChange={(e) => toggle(index, e.currentTarget.checked, (e.nativeEvent as MouseEvent).shiftKey === true)}
                />
                {c.n}. {c.title}
              </label>
            );
          })}
        </div>
      </div>
    </section>
  );
}
