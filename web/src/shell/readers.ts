/** A reader's name without what follows its dash: "Fish S2 Pro — your own voices only" is "Fish S2 Pro". */
export function shortReader(label: string): string {
  return label.split(" — ")[0]!.trim();
}
