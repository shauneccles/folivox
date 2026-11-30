import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import { copy } from "../copy";
import { nowPlaying } from "./nowPlaying";

export type StepId = "book" | "voice" | "make";
export type StepState = "open" | "folded" | "waiting";

/** How the page shows a step. A step rendered without one is open. */
export interface StepView {
  state: StepState;
  onOpen: () => void;
  headingRef?: RefObject<HTMLHeadingElement | null>;
}

interface Props extends StepView {
  id: StepId;
  n: number;
  title: string;
  /** One line: on a folded step's button, or under a waiting step's heading. */
  summary: string;
  children: ReactNode;
  /** Shown under a waiting step's line, outside what is inert, so something can still be done while it waits. */
  waitingAction?: ReactNode;
}

export const OPEN_STEP: StepView = { state: "open", onOpen: () => {} };

const MARK = "grid size-7 flex-none place-items-center rounded-full text-[0.8125rem] font-semibold";

/**
 * One step of the studio. Open: an elevated card with its number and heading. Folded: one button, its summary, that
 * opens it. Waiting: a quiet heading and its line. What it holds stays mounted, inert and collapsed, while it isn't open.
 */
export function StepCard({ id, n, title, state, summary, onOpen, headingRef, children, waitingAction }: Props) {
  const heading = `${id}-step`;
  const open = state === "open";
  // a sample or preview must not go on sounding behind a step that has just folded
  const wasOpen = useRef(open);
  useEffect(() => {
    if (wasOpen.current && !open) nowPlaying.stop();
    wasOpen.current = open;
  }, [open]);
  const done = state === "folded" && id !== "make"; // Make it is never finished, so it keeps its number
  const mark = done ? (
    <span aria-hidden="true" className={`${MARK} bg-accent-soft text-primary`}>
      <svg viewBox="0 0 24 24" className="size-[15px]" fill="none" stroke="currentColor" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 12.5l4.5 4.5L19 7.5" />
      </svg>
    </span>
  ) : (
    <span aria-hidden="true" className={`${MARK} ${open ? "bg-primary text-primary-foreground" : "border border-border text-muted-foreground"}`}>{n}</span>
  );
  const onward = state === "folded" && id === "make"; // Make it is the next thing, not something to change
  const look = open ? "bg-card-elevated shadow-elevated" : state === "folded" ? "bg-card" : "bg-transparent";
  return (
    <section aria-labelledby={heading} data-state={state}
      className={`rounded-xl border border-border motion-safe:transition-[background-color,box-shadow] duration-200 ${look}`}>
      {state === "folded" ? (
        <h2 ref={headingRef} className="m-0 text-base font-normal">
          <button type="button" aria-label={onward ? copy.step.onward(title, summary) : copy.step.reopen(title, summary)} onClick={onOpen}
            className="flex min-h-14 w-full cursor-pointer items-center gap-3 rounded-xl px-3.5 py-2.5 text-left">
            {mark}
            <span className="flex min-w-0 flex-1 items-baseline gap-2.5">
              <span id={heading} className="flex-none font-serif text-[1.0625rem] font-medium">{title}</span>
              <span className={`min-w-0 font-sans text-sm text-muted-foreground ${id === "voice" ? "line-clamp-2 sm:line-clamp-none sm:truncate" : "truncate"}`}>{summary}</span>
            </span>
            <span className="flex flex-none items-center gap-1 font-sans text-[0.8125rem] font-medium text-muted-foreground">
              {onward ? copy.step.next : copy.step.change}
              {onward ? (
                <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                  <path d="M5 12h14M13 6l6 6-6 6" />
                </svg>
              ) : null}
            </span>
          </button>
        </h2>
      ) : (
        <div className={`flex items-center gap-3 ${open ? "px-[18px] pt-[18px] pb-1.5" : "min-h-14 px-3.5 py-2.5"}`}>
          {mark}
          <h2 id={heading} ref={headingRef} tabIndex={open ? -1 : undefined}
            className={`m-0 flex-none font-serif font-medium leading-tight ${open ? "text-[1.3125rem]" : "text-[1.0625rem] text-muted-foreground"}`}>
            {title}
          </h2>
          {state === "waiting" ? <p className="m-0 min-w-0 truncate text-sm text-muted-foreground">{summary}</p> : null}
        </div>
      )}
      {state === "waiting" && waitingAction ? <div className="px-3.5 pb-3 sm:pl-[58px]">{waitingAction}</div> : null}
      <div inert={!open} className={`grid motion-safe:transition-[grid-template-rows] duration-200 ${open ? "grid-rows-[1fr]" : "grid-rows-[0fr]"}`}>
        <div className="min-h-0 overflow-hidden">
          <div className="px-[18px] pt-2 pb-5 sm:pl-[58px]">{children}</div>
        </div>
      </div>
    </section>
  );
}
