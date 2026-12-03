import { useContext } from "react";
import type { EngineCaps } from "../api/types";
import { copy } from "../copy";
import { MeContext } from "./useMe";

/** A reader as a person reads its name: the owner by its model's name; a guest by what it is good at (reader choice,
 *  owner decision 2026-12-03), else by where it runs. A guest reads model names only under Details. */
export function readerName(name: string, caps: EngineCaps | undefined, owner: boolean): string {
  if (owner) return caps?.label ?? name;
  return copy.readers.trait[name] ?? (caps?.local === false ? copy.readers.online : copy.readers.local);
}

/** A reader as a sentence names it: the owner by its model's name, a guest as "this reader". A trait ("Most natural")
 *  is a label for a card, never the subject of a sentence (review I2). */
export function readerInSentence(name: string, caps: EngineCaps | undefined, owner: boolean): string {
  return owner ? caps?.label ?? name : copy.readers.thisReader;
}

/** readerInSentence for the signed-in person. Without one known (a part shown on its own) it says "this reader", so
 *  no model's name can reach a guest (review I1). */
export function useReaderInSentence(): (engine: string) => string {
  const me = useContext(MeContext);
  return (engine) => readerInSentence(engine, me?.engines.find((e) => e.name === engine), me?.role === "owner");
}
