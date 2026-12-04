import { useRef, useState, type KeyboardEvent, type Ref } from "react";
import type { Chapter } from "../api/types";
import { copy } from "../copy";
import { chapterTitle } from "../shell/format";
import { Tick } from "../Tick";

const ROW = 36; // px, fixed so the window can be worked out without measuring
const VIEW = 320; // px of rows shown at once
const PAGE = Math.floor(VIEW / ROW);
const OVERSCAN = 8;
/** Up to this many chapters every row is rendered; past it only the rows in view are. */
export const WINDOW_AFTER = 100;

interface Props {
  chapters: Chapter[];
  /** The chapter numbers (`n`) that are selected. */
  selected: number[];
  onChange: (selected: number[]) => void;
  /** The All chapters tick. */
  allRef?: Ref<HTMLButtonElement>;
}

/**
 * A multi-select listbox with one tab stop. The list itself holds focus and names the current row through
 * aria-activedescendant, so a row that scrolls out of the window never takes focus with it; the current row is
 * always rendered.
 */
export function ChapterList({ chapters, selected, onChange, allRef }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const [anchor, setAnchor] = useState<number | null>(null);
  const [cursor, setCursor] = useState(0);
  const chosen = new Set(selected);
  const windowed = chapters.length > WINDOW_AFTER;
  const current = Math.min(cursor, Math.max(0, chapters.length - 1));
  const first = windowed ? Math.max(0, Math.floor(top / ROW) - OVERSCAN) : 0;
  const last = windowed ? Math.min(chapters.length, Math.ceil((top + VIEW) / ROW) + OVERSCAN) : chapters.length;
  const shown: number[] = [];
  for (let i = first; i < last; i++) shown.push(i);
  if (windowed && (current < first || current >= last)) {
    shown.push(current);
    shown.sort((a, b) => a - b);
  }

  function select(index: number, on: boolean, range: boolean) {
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

  function moveTo(index: number) {
    const at = Math.max(0, Math.min(chapters.length - 1, index));
    setCursor(at);
    const el = scroller.current;
    if (el) {
      let to = el.scrollTop;
      if (at * ROW < to) to = at * ROW;
      else if ((at + 1) * ROW > to + VIEW) to = (at + 1) * ROW - VIEW;
      if (to !== el.scrollTop) el.scrollTop = to;
      setTop(to);
    }
    return at;
  }

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const steps: Record<string, number> = {
      ArrowDown: current + 1, ArrowUp: current - 1, PageDown: current + PAGE, PageUp: current - PAGE,
      Home: 0, End: chapters.length - 1,
    };
    if (e.key in steps) {
      e.preventDefault();
      const at = moveTo(steps[e.key]!);
      if (e.shiftKey) {
        if (anchor === null) setAnchor(current);
        const from = anchor ?? current;
        const next = new Set(chosen);
        for (let i = Math.min(from, at); i <= Math.max(from, at); i++) next.add(chapters[i]!.n);
        onChange(chapters.filter((c) => next.has(c.n)).map((c) => c.n));
      }
    } else if (e.key === " ") {
      e.preventDefault();
      select(current, !chosen.has(chapters[current]!.n), e.shiftKey);
    }
  }

  if (chapters.length === 0) return <p className="text-sm text-muted-foreground">{copy.book.noChapters}</p>;
  const rowId = (i: number) => `chapter-row-${chapters[i]!.n}`;
  return (
    <section aria-label={copy.book.chapters} className="overflow-hidden rounded-lg border border-border">
      <div className="flex items-center justify-between gap-3 bg-muted px-3 py-2 text-sm">
        <Tick
          ref={allRef}
          checked={chosen.size === chapters.length ? true : chosen.size === 0 ? false : "indeterminate"}
          onChange={(on) => onChange(on ? chapters.map((c) => c.n) : [])}
          label={copy.book.allChapters}
        />
        <span aria-live="polite" className="text-muted-foreground">{copy.book.selected(chosen.size, chapters.length)}</span>
      </div>
      <div
        ref={scroller}
        className="group overflow-y-auto focus-visible:outline-offset-[-2px]"
        role="listbox"
        aria-label={copy.book.chapters}
        aria-multiselectable="true"
        aria-activedescendant={rowId(current)}
        tabIndex={0}
        style={{ height: Math.min(VIEW, chapters.length * ROW), overflowY: "auto" }}
        onKeyDown={onKeyDown}
        onScroll={windowed ? (e) => setTop(e.currentTarget.scrollTop) : undefined}
      >
        <div style={{ height: chapters.length * ROW, position: "relative" }}>
          {shown.map((index) => {
            const c = chapters[index]!;
            const on = chosen.has(c.n);
            return (
              <div
                key={c.n}
                id={rowId(index)}
                role="option"
                aria-selected={on}
                className="flex cursor-pointer items-center gap-2.5 border-t border-border px-3 text-[0.9375rem] hover:bg-muted data-[current]:bg-muted aria-selected:bg-accent-soft group-focus:data-[current]:outline-2 group-focus:data-[current]:-outline-offset-2 group-focus:data-[current]:outline-(--ui-ring-border)"
                data-current={index === current ? "" : undefined}
                style={{ position: "absolute", top: index * ROW, height: ROW, left: 0, right: 0 }}
                onClick={(e) => { setCursor(index); select(index, !on, e.shiftKey); }}
              >
                <span
                  aria-hidden="true"
                  className={`inline-grid size-[18px] flex-none place-items-center rounded-[5px] border-[1.5px] ${on ? "border-primary bg-primary text-primary-foreground" : "border-input bg-card-elevated"}`}
                >
                  {on ? (
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" className="size-3"><path d="m5 12 5 5 9-10" /></svg>
                  ) : null}
                </span>
                <span className="min-w-0 truncate">{c.n}. {chapterTitle(c.title)}</span>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
