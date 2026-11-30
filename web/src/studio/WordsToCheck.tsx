import { useCallback, useEffect, useRef, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { useApi } from "../api/client";
import type { Me, WordItem, WordList, WordSaved } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { shortReader } from "../shell/readers";
import { PronunciationText } from "./Pronunciations";
import { WordRow } from "./WordRow";

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/**
 * The names the reader might say wrong, each with a play button as written and a box to spell it as it sounds. Closed
 * until opened; its rows keep their drafts while it is folded.
 */
export function WordsToCheck({ bookId, engine, voice, me, pollMs = 1000 }: {
  bookId: string; engine: string; voice: string; me: Me; pollMs?: number;
}) {
  const api = useApi();
  const [list, setList] = useState<WordList | null>(null);
  const [failed, setFailed] = useState(false);
  const [all, setAll] = useState(false);
  /** Bumped to ask the server for the words again. */
  const [reload, setReload] = useState(0);
  /** Words the person added that the server does not list yet (it keeps one only once it has a respelling). */
  const [added, setAdded] = useState<WordItem[]>([]);
  const [typed, setTyped] = useState("");
  const [announced, setAnnounced] = useState("");
  const [focusWord, setFocusWord] = useState<string | null>(null);
  const rows = useRef<HTMLUListElement>(null);
  const speak = useRef<number | undefined>(undefined);
  // cleared first, so a message said twice in a row is announced twice
  const announce = useCallback((text: string) => {
    clearTimeout(speak.current);
    setAnnounced("");
    speak.current = window.setTimeout(() => setAnnounced(text), 50);
  }, []);
  useEffect(() => () => clearTimeout(speak.current), []);

  useEffect(() => { setList(null); setAll(false); setAdded([]); }, [bookId]);
  useEffect(() => {
    let live = true;
    setFailed(false);
    (all ? api.words(bookId, engine, true) : api.words(bookId, engine)).then(
      (l) => { if (live) setList(l); },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [api, bookId, engine, all, reload]);

  const shown = [...added.filter((a) => !list?.words.some((w) => same(w.word, a.word))), ...(list?.words ?? [])];
  const n = shown.length + (list?.more ?? 0);

  useEffect(() => {
    if (focusWord === null) return;
    const li = Array.from(rows.current?.children ?? []).find((c) => (c as HTMLElement).dataset.word === focusWord);
    const box = li?.querySelector("input");
    if (!box) return;
    box.focus();
    setFocusWord(null);
  }, [focusWord, shown.length]);

  function saved(out: WordSaved) {
    const { warnings: _, ...item } = out; // eslint-disable-line @typescript-eslint/no-unused-vars
    setList((l) => (l ? { ...l, words: l.words.map((w) => (w.word === item.word ? item : w)) } : l));
    setAdded((a) => a.map((w) => (w.word === item.word ? item : w)));
  }

  function add() {
    const word = typed.trim();
    if (!word) return;
    setTyped("");
    const there = shown.find((w) => same(w.word, word));
    if (!there) setAdded((a) => [{ word, count: 0, say: "", from: null, heard: false }, ...a]);
    setFocusWord(there?.word ?? word);
  }

  const caps = me.engines.find((e) => e.name === engine);
  const cost = caps?.paid && list?.clip_usd != null ? copy.words.paidNote(shortReader(caps.label), list.clip_usd) : null;
  return (
    <Collapsible className="mt-4">
      <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">
        {n > 0 ? copy.words.headingCount(n) : copy.words.heading}
      </CollapsibleTrigger>
      <CollapsiblePanel keepMounted>
        <p className="my-2 text-sm text-muted-foreground">{copy.words.intro}</p>
        {cost ? <p className="my-2 text-sm text-muted-foreground">{cost}</p> : null}
        {failed ? <p className="my-2 text-sm text-destructive">{copy.somethingWentWrong}</p> : null}
        {list && shown.length === 0 ? <p className="my-2 text-sm">{copy.words.none}</p> : null}
        <ul data-words="" ref={rows} className="m-0 list-none p-0">
          {shown.map((w) => (
            <WordRow key={`${bookId}:${w.word}`} item={w} bookId={bookId} engine={engine} voice={voice} pollMs={pollMs}
              onSaved={saved} announce={announce} />
          ))}
        </ul>
        {list && list.more > 0 ? (
          <button type="button" className={`${button.secondary} mt-2`} onClick={() => setAll(true)}>{copy.words.showAll(n)}</button>
        ) : null}
        <div className="mt-3 flex items-end gap-2">
          <Field className="min-w-0 flex-1">
            <FieldLabel>{copy.words.add}</FieldLabel>
            <Input className={input} value={typed} autoComplete="off" spellCheck={false} onChange={(e) => setTyped(e.currentTarget.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
          </Field>
          <button type="button" className={button.secondary} onClick={add}>{copy.words.addButton}</button>
        </div>
        {me.role === "owner" ? (
          <Collapsible className="mt-3">
            <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">{copy.words.editAsText}</CollapsibleTrigger>
            <CollapsiblePanel keepMounted>
              <PronunciationText key={bookId} bookId={bookId} onSaved={() => setReload((n) => n + 1)} />
            </CollapsiblePanel>
          </Collapsible>
        ) : null}
        <p aria-live="polite" className="sr-only">{announced}</p>
      </CollapsiblePanel>
    </Collapsible>
  );
}
