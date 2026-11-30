interface Props {
  /** 0 to 100; undefined: how far along isn't known, so the bar only shows that something is going on. */
  value?: number;
  label: string;
}

/** A slim progress bar. Without a value it has no aria-valuenow and a slow shimmer, which is still under reduced motion. */
export function Progress({ value, label }: Props) {
  const known = value !== undefined;
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? value : undefined}
      className="h-1.5 overflow-hidden rounded-full bg-muted shadow-[inset_0_0_0_1px_var(--ui-border)]">
      <div className={`h-full rounded-full bg-primary ${known ? "" : "w-2/5 motion-safe:animate-shimmer"}`}
        style={known ? { width: `${value}%` } : undefined} />
    </div>
  );
}
