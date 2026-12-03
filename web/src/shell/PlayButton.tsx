import { useId, type Ref } from "react";

const PLAY = <path d="M8 5.5v13l11-6.5z" />;
const STOP = <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" />;

/**
 * The one round play button (review M3): ▶, ■ while its sound plays, a spinner while it is made or waits. With `text` it
 * is a pill with the words beside the icon. Disabled is aria-disabled, so the reason can be read and the button still
 * found; a press then does nothing.
 */
export function PlayButton({ on, busy = false, label, stopLabel, text, disabled = false, reason, onPress, buttonRef }: {
  on: boolean;
  busy?: boolean;
  label: string;
  stopLabel?: string;
  text?: string;
  disabled?: boolean;
  /** Why it is disabled, read with it and shown on hover. */
  reason?: string;
  onPress: () => void;
  buttonRef?: Ref<HTMLButtonElement>;
}) {
  const hint = useId();
  return (
    <>
      <button ref={buttonRef} type="button" aria-label={on ? stopLabel ?? label : label} aria-pressed={on} aria-busy={busy || undefined}
        aria-disabled={disabled || undefined} aria-describedby={disabled && reason ? hint : undefined} title={disabled ? reason : undefined}
        onClick={() => { if (!disabled) onPress(); }}
        className={`flex flex-none cursor-pointer items-center justify-center gap-1.5 rounded-full border border-border font-sans text-sm font-medium aria-disabled:cursor-not-allowed aria-disabled:opacity-(--disabled-opacity) aria-disabled:text-(--ui-disabled-foreground) ${text ? "h-11 px-4" : "size-11"} ${on ? "border-primary bg-primary text-primary-foreground" : "bg-card text-primary"}`}>
        {busy ? (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none motion-safe:animate-spin" fill="none" stroke="currentColor" strokeWidth="3">
            <circle cx="12" cy="12" r="9" opacity="0.25" />
            <path d="M21 12a9 9 0 0 0-9-9" strokeLinecap="round" />
          </svg>
        ) : (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4 flex-none" fill="currentColor">{on ? STOP : PLAY}</svg>
        )}
        {text}
      </button>
      {disabled && reason ? <span id={hint} className="sr-only">{reason}</span> : null}
    </>
  );
}
