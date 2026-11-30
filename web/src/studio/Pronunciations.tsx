import { useEffect, useRef, useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Textarea } from "@ui-sdk/react/textarea";
import { ApiFailure, useApi } from "../api/client";
import { copy } from "../copy";

/**
 * The owner's view of the book's pronunciations: the stored "word = respelling" text itself. It is saved when it loses
 * the focus; "Saved." stays until the next edit. Saves go one after another, and an answer for another book than the
 * one shown is dropped.
 */
export function PronunciationText({ bookId, onSaved }: { bookId: string; onSaved?: () => void }) {
  const api = useApi();
  const [raw, setRaw] = useState("");
  const [status, setStatus] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  /** The text the server last holds, so leaving the box unchanged sends nothing. */
  const stored = useRef("");
  /** Bumped by every edit: a save's answer replaces the text only when nothing was typed while it was on its way. */
  const edits = useRef(0);
  /** Saves go one after another, so the server keeps the last one made. */
  const saving = useRef<Promise<void>>(Promise.resolve());
  /** The book shown now; a save for another one finds it changed. */
  const shown = useRef(bookId);
  shown.current = bookId;

  useEffect(() => {
    let live = true;
    setRaw("");
    setStatus([]);
    setError(null);
    stored.current = "";
    api.getPronounce(bookId).then(
      (p) => { if (live) { stored.current = p.text; setRaw(p.text); setStatus(p.warnings); } },
      () => { if (live) setError(copy.somethingWentWrong); },
    );
    return () => { live = false; };
  }, [api, bookId]);

  function save(text: string) {
    const book = bookId;
    saving.current = saving.current.then(() => send(book, text));
  }

  async function send(book: string, text: string) {
    if (book !== shown.current || text === stored.current) return;
    const at = edits.current;
    setError(null);
    try {
      const out = await api.putPronounce(book, text);
      if (book !== shown.current) return;
      stored.current = out.text;
      if (edits.current === at) setRaw(out.text);
      setStatus([copy.words.saved, ...out.warnings]);
      onSaved?.();
    } catch (e) {
      if (book === shown.current) setError(e instanceof ApiFailure ? e.message : copy.somethingWentWrong);
    }
  }

  return (
    <div>
      <Field>
        <FieldLabel>{copy.pron.raw}</FieldLabel>
        <Textarea value={raw}
          onChange={(e) => {
            setRaw(e.currentTarget.value);
            edits.current += 1;
            setStatus((s) => s.filter((x) => x !== copy.words.saved));
          }}
          onBlur={() => save(raw)} />
        <p>{copy.pron.rawHint}</p>
      </Field>
      {status.map((s) => <p key={s} role="status" className="mb-0 mt-2 text-sm text-muted-foreground">{s}</p>)}
      {error ? <p role="alert" className="mb-0 mt-2 text-destructive">{error}</p> : null}
    </div>
  );
}
