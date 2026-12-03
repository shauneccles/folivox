import { useId, useRef, useState } from "react";
import { Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, type DialogController } from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { Input } from "@ui-sdk/react/input";
import { Textarea } from "@ui-sdk/react/textarea";
import { useApi, words } from "../api/client";
import type { Book, BookMeta, CoverKind } from "../api/types";
import { copy } from "../copy";
import { Needs } from "../Needs";
import { button } from "../shell/buttons";
import { input, stack, textarea } from "../shell/fields";

const BLANK: BookMeta = { title: "", author: "", narrator: "", series: "", series_part: "", year: "", genre: "", description: "" };
/** The cover picker takes what an audiobook's cover may be (the server also takes GIF, for the classic page). */
const IMAGES = "image/jpeg,image/png,image/webp";
const OWNER_ID = "owner";

interface Props {
  book: Book;
  onBook: (book: Book) => void;
  controller: DialogController;
  /** The owner's dialog has its Cover open and says whose a guest's book is. */
  owner: boolean;
}

/**
 * The book's details as the audiobook carries them: title and author, a cover (set at once, as the classic page does)
 * and, folded, the rest (narrator, series, year, genre, description). A blank narrator is credited to the voice.
 */
export function BookDetails({ book, onBook, controller, owner }: Props) {
  const api = useApi();
  const [meta, setMeta] = useState<BookMeta>({ ...BLANK, title: book.title, author: book.author });
  const [cover, setCover] = useState<CoverKind>(book.cover ?? "");
  const [hasCover, setHasCover] = useState(book.has_cover ?? false);
  const [stamp, setStamp] = useState(() => Date.now());
  const [broken, setBroken] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  /** The saved details arrived: until then Save would write blanks over them (review m1). */
  const [loaded, setLoaded] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const needs = useId();
  const ids = useId();

  function load() {
    setFailed(null);
    api.bookDetails(book.book_id).then((d) => { setMeta(d.meta); setLoaded(true); }, () => setFailed(copy.somethingWentWrong));
    api.book(book.book_id).then((b) => { setCover(b.cover ?? ""); setHasCover(b.has_cover ?? false); }, () => {});
  }

  function shown(next: BookMeta) {
    setMeta(next);
    onBook({ ...book, title: next.title, author: next.author });
  }

  async function save() {
    setFailed(null);
    const trimmed = Object.fromEntries(Object.entries(meta).map(([k, v]) => [k, v.trim()])) as unknown as BookMeta;
    try {
      shown((await api.putBookMeta(book.book_id, trimmed)).meta);
    } catch (e) {
      setFailed(words(e, copy.somethingWentWrong));
      throw e; // keeps the dialog open
    }
  }

  async function reset() {
    setFailed(null);
    try {
      shown((await api.putBookMeta(book.book_id, { reset: true })).meta);
    } catch (e) {
      setFailed(words(e, copy.somethingWentWrong));
    }
  }

  async function setTo(image: File | "book" | "none") {
    setFailed(null);
    try {
      setCover((await api.putCover(book.book_id, image)).cover);
      setBroken(false);
      setStamp(Date.now());
    } catch (e) {
      setFailed(words(e, copy.somethingWentWrong));
    }
  }

  const text = (key: keyof BookMeta, label: string, placeholder?: string) => (
    <Field>
      <FieldLabel>{label}</FieldLabel>
      <Input className={input} value={meta[key]} placeholder={placeholder} onChange={(e) => { const v = e.currentTarget.value; setMeta((m) => ({ ...m, [key]: v })); }} />
    </Field>
  );
  const pictured = (cover === "custom" || cover === "book") && !broken;
  const covers = (
    <div className="flex items-center gap-3">
      <div className="grid size-16 flex-none place-items-center overflow-hidden rounded-lg bg-muted text-center text-[0.8125rem] text-muted-foreground">
        {pictured ? <img alt="" className="size-full object-cover" src={api.coverUrl(book.book_id, stamp)} onError={() => setBroken(true)} /> : copy.book.coverEmpty}
      </div>
      <div className="flex flex-wrap gap-2">
        <input ref={picker} type="file" accept={IMAGES} hidden aria-label={copy.book.coverChoose}
          onChange={(e) => { const f = e.currentTarget.files?.[0]; e.currentTarget.value = ""; if (f) void setTo(f); }} />
        <button type="button" className={button.secondarySmall} onClick={() => picker.current?.click()}>{copy.book.coverChoose}</button>
        {hasCover && cover !== "book" ? <button type="button" className={button.secondarySmall} onClick={() => void setTo("book")}>{copy.book.coverBook}</button> : null}
        {cover !== "none" && cover !== "" ? <button type="button" className={button.secondarySmall} onClick={() => void setTo("none")}>{copy.book.coverNone}</button> : null}
      </div>
    </div>
  );
  const fold = "rounded-lg border border-border px-3 py-2 [&>summary]:cursor-pointer [&>summary]:font-medium";
  return (
    <Dialog controller={controller} onOpenChange={(open) => { if (open) load(); }}>
      <DialogBackdrop />
      <DialogContent className="max-sm:h-[100dvh] max-sm:max-h-none overflow-y-auto">
        <DialogTitle>{copy.book.detailsHeading}</DialogTitle>
        <div className={`${stack} my-4`}>
          {text("title", copy.book.title)}
          {text("author", copy.book.author)}
          {owner ? (
            <section aria-labelledby={`${ids}-cover`} className="grid gap-2">
              <p id={`${ids}-cover`} className="m-0 font-medium">{copy.book.cover}</p>
              {covers}
            </section>
          ) : (
            <details className={fold}>
              <summary>{copy.book.cover}</summary>
              <div className="mt-2">{covers}</div>
            </details>
          )}
          <details className={fold}>
            <summary>{copy.book.moreDetails}</summary>
            <div className={`${stack} mt-2`}>
              {owner && book.person.id !== OWNER_ID ? <p className="m-0 text-sm text-muted-foreground">{copy.book.belongsTo(book.person.name)}</p> : null}
              {text("narrator", copy.book.narrator, copy.book.narratorBlank)}
              <div className="grid grid-cols-[1fr_6rem] gap-3">
                {text("series", copy.book.series)}
                {text("series_part", copy.book.seriesPart)}
              </div>
              <div className="grid grid-cols-2 gap-3">
                {text("year", copy.book.year)}
                {text("genre", copy.book.genre)}
              </div>
              <Field>
                <FieldLabel>{copy.book.description}</FieldLabel>
                <Textarea className={`${textarea} min-h-24`} value={meta.description} onChange={(e) => { const v = e.currentTarget.value; setMeta((m) => ({ ...m, description: v })); }} />
              </Field>
              <button type="button" className={`${button.quiet} justify-self-start`} onClick={() => void reset()}>{copy.book.reset}</button>
            </div>
          </details>
        </div>
        {failed ? <p role="alert" className="text-destructive">{failed}</p> : null}
        <DialogClose className={`${button.primary} w-full`} action={save} disabled={!loaded || !meta.title.trim()} aria-describedby={meta.title.trim() ? undefined : needs}>{copy.book.save}</DialogClose>
        <Needs id={needs} text={meta.title.trim() ? null : copy.needs([copy.book.needTitle])} />
        <DialogClose className={`${button.quiet} mt-3 w-full`} action={() => setFailed(null)}>{copy.book.cancel}</DialogClose>
      </DialogContent>
    </Dialog>
  );
}
