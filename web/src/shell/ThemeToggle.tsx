import { Button } from "@ui-sdk/react/button";
import { copy } from "../copy";
import { colorScheme, useResolvedScheme } from "./scheme";

export function ThemeToggle() {
  const scheme = useResolvedScheme();
  const next = scheme === "dark" ? "light" : "dark";
  return (
    <Button
      aria-label={next === "dark" ? copy.scheme.toDark : copy.scheme.toLight}
      className="inline-flex size-11 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
      onClick={(event) => colorScheme.set(next, { reason: "press", event: event.nativeEvent })}
    >
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {scheme === "dark" ? (
          <>
            <circle cx="12" cy="12" r="4" />
            <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4" />
          </>
        ) : (
          <path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z" />
        )}
      </svg>
    </Button>
  );
}
