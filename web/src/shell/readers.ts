import type { EngineCaps } from "../api/types";
import { copy } from "../copy";

/** A reader's name without what follows its dash: "Fish S2 Pro — your own voices only" is "Fish S2 Pro". */
export function shortReader(label: string): string {
  return label.split(" — ")[0]!.trim();
}

/** A reader as a person reads its name: the owner by its model's name; a guest by what it is good at (reader choice,
 *  owner decision 2026-12-03), else by where it runs. A guest reads model names only under Details. */
export function readerName(name: string, caps: EngineCaps | undefined, owner: boolean): string {
  if (owner) return shortReader(caps?.label ?? name);
  return copy.readers.trait[name] ?? (caps?.local === false ? copy.readers.online : copy.readers.local);
}
