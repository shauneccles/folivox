import { useCallback, useEffect, useRef, useState } from "react";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/react/collapsible";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { FileInput, FileInputTrigger } from "@ui-sdk/react/file-input";
import { Input } from "@ui-sdk/react/input";
import { ApiFailure, useApi } from "../api/client";
import type { ImportResult, Me, Remake, WordItem, WordList, WordSaved } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";
import { input } from "../shell/fields";
import { readerInSentence } from "../shell/readers";
import { PronunciationText } from "./Pronunciations";
import { InBookSheet } from "./InBookSheet";
import { ListenSheet } from "./ListenSheet";
import { WordRow } from "./WordRow";
import { useRemakes } from "./useRemakes";

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
/** A re-make shows on this book's rows only when it re-makes this book (review I9). */
const touches = (r: Remake, bookId: string) => r.books.some((b) => (b.book_id ?? r.book_id) === bookId);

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
  /** Added words saved so far: a list fetched after the save counts them itself. */
  const kept = useRef(new Set<string>());
  const [typed, setTyped] = useState("");
  const [announced, setAnnounced] = useState("");
  const [focusWord, setFocusWord] = useState<string | null>(null);
  /** The last file loaded, with what became of it; `replace` asks the same file again. */
  const [loaded, setLoaded] = useState<{ file: File; result: ImportResult } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const rows = useRef<HTMLUListElement>(null);
  const remakes = useRemakes(pollMs);
  /** The render and word whose places the review sheet shows (from a row's Listen pill). */
  const [listening, setListening] = useState<{ entry: string; title: string; word: string } | null>(null);
  /** The word whose Hear it in the book sheet is open. */
  const [inBook, setInBook] = useState<string | null>(null);
  const speak = useRef<number | undefined>(undefined);
  // cleared first, so a message said twice in a row is announced twice
  const announce = useCallback((text: string) => {
    clearTimeout(speak.current);
    setAnnounced("");
    speak.current = window.setTimeout(() => setAnnounced(text), 50);
  }, []);
  useEffect(() => () => clearTimeout(speak.current), []);

  useEffect(() => { setList(null); setAll(false); setAdded([]); kept.current.clear(); setLoaded(null); setLoadError(null); }, [bookId]);
  useEffect(() => {
    let live = true;
    setFailed(false);
    const saved = new Set(kept.current);
    (all ? api.words(bookId, engine, true) : api.words(bookId, engine)).then(
      (l) => {
        if (!live) return;
        setList(l);
        setAdded((a) => a.filter((w) => !saved.has(w.word)));
        saved.forEach((w) => kept.current.delete(w));
      },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [api, bookId, engine, all, reload]);

  const shown = [...added.filter((a) => !list?.words.some((w) => same(w.word, a.word))), ...(list?.words ?? [])];
  const n = shown.length + (list?.more ?? 0);
  /** The person whose list the rows read, when that isn't the reader: the owner on a guest's book. */
  const whose = me.role === "owner" && list?.person && list.person.id !== me.id ? list.person : null;

  useEffect(() => {
    if (focusWord === null) return;
    const li = Array.from(rows.current?.children ?? []).find((c) => (c as HTMLElement).dataset.word === focusWord);
    const box = li?.querySelector("input");
    if (!box) return;
    box.focus();
    setFocusWord(null);
  }, [focusWord, shown.length]);

  function saved(out: WordSaved) {
    const { warnings: _, remake, ...item } = out; // eslint-disable-line @typescript-eslint/no-unused-vars
    remakes.add(remake);
    setList((l) => (l ? { ...l, words: l.words.map((w) => (w.word === item.word ? item : w)) } : l));
    setAdded((a) => a.map((w) => (w.word === item.word ? item : w)));
    if (item.from !== null) kept.current.add(item.word); else kept.current.delete(item.word);
  }

  function add() {
    const word = typed.trim();
    if (!word) return;
    setTyped("");
    const there = shown.find((w) => same(w.word, word));
    if (!there) setAdded((a) => [{ word, count: 0, say: "", from: null, heard: false }, ...a]);
    setFocusWord(there?.word ?? word);
  }

  async function loadFile(file: File, replace: boolean) {
    setLoadError(null);
    try {
      const result = await (whose ? api.importWords(file, replace, whose.id) : api.importWords(file, replace));
      setLoaded({ file, result });
      announce(copy.words.loaded(result));
      setReload((n) => n + 1);
    } catch (e) {
      setLoaded(null);
      setLoadError(e instanceof ApiFailure && e.said ? e.message : copy.words.loadFailed);
    }
  }

  /** A flagged word's Listen pill, in its Hear it in the book sheet: the latest render's places (the server lists it first). */
  function listenOf(w: WordItem): { places: number; open: () => void } | undefined {
    const first = w.listen?.find((l) => l.entry);
    if (!first) return undefined;
    const places = w.listen!.filter((l) => l.entry === first.entry).length;
    return { places, open: () => { setInBook(null); setListening({ entry: first.entry!, title: first.title ?? "", word: w.word }); } };
  }

  const caps = me.engines.find((e) => e.name === engine);
  const cost = caps?.paid && list?.clip_usd != null ? copy.words.paidNote(readerInSentence(engine, caps, me.role === "owner"), list.clip_usd) : null;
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
              onSaved={saved} announce={announce} whose={whose?.name}
              onListen={(entry, title) => setListening({ entry, title, word: w.word })} onOpen={() => setInBook(w.word)}
              remake={remakes.items.filter((r) => same(r.word, w.word) && touches(r, bookId)).at(-1) ?? null} />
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
            <CollapsibleTrigger className="flex min-h-11 cursor-pointer items-center border-0 bg-transparent px-0 font-sans text-sm font-medium text-foreground">{copy.words.asText}</CollapsibleTrigger>
            <CollapsiblePanel keepMounted>
              <PronunciationText key={bookId} bookId={bookId} onSaved={() => setReload((n) => n + 1)} />
            </CollapsiblePanel>
          </Collapsible>
        ) : null}
        {me.role === "owner" && !list ? null : (
          <div data-words-portable="" className="mt-3">
            <div className="flex flex-wrap gap-2">
              <a href={whose ? api.wordsExport("csv", bookId, whose.id) : api.wordsExport("csv", bookId)} download className={button.secondary}>
                {whose ? copy.words.downloadFor(whose.name) : copy.words.download}
              </a>
              <FileInput className="w-auto max-w-none" accept=".csv,.pls,.xml,text/csv,application/pls+xml" value={[]}
                onValueChange={(f) => { if (f[0]) void loadFile(f[0], false); }} onReject={() => setLoadError(copy.words.loadFailed)}>
                <FileInputTrigger className={button.secondary}>{whose ? copy.words.loadFor(whose.name) : copy.words.load}</FileInputTrigger>
              </FileInput>
            </div>
            {loaded ? (
              <>
                <p role="status" className="mb-0 mt-2 text-sm text-muted-foreground">{copy.words.loaded(loaded.result)}</p>
                {loaded.result.refused.length > 0 ? (
                  <ul className="m-0 mt-1 list-none p-0 text-sm">
                    {loaded.result.refused.map((r) => <li key={`${r.row}:${r.word}`} className="text-destructive">{copy.words.refusedRow(r.row, r.word, r.reason)}</li>)}
                  </ul>
                ) : null}
                {loaded.result.kept > 0 ? (
                  <button type="button" className={`${button.quiet} mt-1`} onClick={() => void loadFile(loaded.file, true)}>
                    {copy.words.replaceKept(loaded.result.kept)}
                  </button>
                ) : null}
              </>
            ) : null}
            {loadError ? <p role="alert" className="mb-0 mt-2 text-sm text-destructive">{loadError}</p> : null}
          </div>
        )}
        <p aria-live="polite" className="sr-only">{announced}</p>
        {inBook && shown.some((w) => same(w.word, inBook)) ? (
          <InBookSheet bookId={bookId} item={shown.find((w) => same(w.word, inBook))!} engine={engine} voice={voice} pollMs={pollMs}
            onSaved={saved} announce={announce} onClose={() => setInBook(null)} listen={listenOf(shown.find((w) => same(w.word, inBook))!)} />
        ) : null}
        {listening ? (
          <ListenSheet open word={listening.word} onOpenChange={(o) => { if (!o) setListening(null); }} onSaved={saved} pollMs={pollMs}
            entry={{ id: listening.entry, label: listening.title, book_id: bookId, plan: { chapters: [], engine, voice, options: {} } }} />
        ) : null}
      </CollapsiblePanel>
    </Collapsible>
  );
}
