const BASE =
  "inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg border font-sans text-sm font-medium disabled:cursor-not-allowed disabled:opacity-(--disabled-opacity)";

/** The page's buttons. A disabled one keeps its shape and fades; it is never dashed. The small ones grow to 44 px on a
 *  phone, where a finger presses them. */
export const button = {
  primary: `${BASE} h-11 border-transparent bg-primary px-4 text-primary-foreground enabled:hover:bg-primary/90`,
  secondary: `${BASE} h-11 border-input bg-card-elevated px-4 text-foreground enabled:hover:bg-muted`,
  /** A fix beside a blocker, tinted to it. */
  destructive: `${BASE} h-9 max-sm:h-11 border-destructive/50 bg-card-elevated px-3 text-destructive enabled:hover:bg-destructive-soft`,
  quiet: `${BASE} h-9 max-sm:h-11 border-transparent bg-transparent px-3 text-foreground enabled:hover:bg-muted`,
  /** Shorter, for inside a card. */
  primarySmall: `${BASE} h-9 max-sm:h-11 border-transparent bg-primary px-3 text-primary-foreground enabled:hover:bg-primary/90`,
  secondarySmall: `${BASE} h-9 max-sm:h-11 border-input bg-card-elevated px-3 text-foreground enabled:hover:bg-muted`,
};
