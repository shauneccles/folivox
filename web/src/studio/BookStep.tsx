import { useEffect, useId, useImperativeHandle, useRef, useState, type ReactNode, type Ref } from "react";
import { Button } from "@ui-sdk/react/button";
import {
  createDialogController, Dialog, DialogBackdrop, DialogClose, DialogContent, DialogTitle, DialogTrigger, type DialogController,
} from "@ui-sdk/react/dialog";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { FileInput, FileInputDropzone, FileInputTrigger } from "@ui-sdk/react/file-input";
import { Input } from "@ui-sdk/react/input";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@ui-sdk/react/menu";
import { Textarea } from "@ui-sdk/react/textarea";
import { useApi, words } from "../api/client";
import type { Book, BookChapters, Chapter } from "../api/types";
import { copy } from "../copy";
import { Needs } from "../Needs";
import { button } from "../shell/buttons";
import { duration } from "../shell/format";
import { UNDO_MS, useUndoRemove } from "../shell/jobs";
import { input, stack, textarea } from "../shell/fields";
import { BookDetails } from "./BookDetails";
import { BookPicker } from "./BookPicker";
import { ChapterFix } from "./ChapterFix";
import { ChapterList } from "./ChapterList";
import { OPEN_STEP, StepCard, type StepView } from "./StepCard";
import { languageName } from "./VoiceList";

/** What the make step's fixes ask of this step. */
export interface BookStepHandle {
  /** Chooses every chapter and puts the focus on All chapters. */
  selectAll(): void;
  /** Saves the book's language (Before you start's "Use Greek"); the chosen chapters stay chosen. */
  setLanguage(lang: string): void;
  /** Opens Chapters look wrong? with the focus on the book's language (Before you start's "Choose the language"). */
  chooseLanguage(): void;
}

interface Props {
  ref?: Ref<BookStepHandle>;
  book: Book | null;
  onBook: (book: Book) => void;
  /** Chapter numbers chosen for the work, reported on every change and once a book's chapters arrive. */
  /** `note`: said on Make it when a new split made the choice hold more than was chosen (review N1). */
  onChapters?: (selected: number[], note?: string) => void;
  /** The owner's book list names each book's person. */
  owner?: boolean;
  /** The open book was removed (its removal waits out the Undo time): the page has no book open now. */
  onClose?: () => void;
  /** How long Remove offers Undo (ms). */
  undoMs?: number;
  card?: StepView;
}

/** The title the server will give pasted text left untitled (folivox.ui.media.pasted_title, tested on the same cases): the
 *  first line, cut to 60 and cleaned for a file name. */
export function pastedTitle(text: string): string {
  const first = text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).map((l) => l.trim()).find(Boolean);
  if (first === undefined) return "";
  const cut = Array.from(first).slice(0, 60).join("").trimEnd();
  return cut.replace(/[\\/:*?"<>|]/g, " ").replaceAll(" - ", " – ").replace(/^[ .]+|[ .]+$/g, "") || "Pasted text";
}

export function BookStep({ ref, book, onBook, onChapters, owner = false, onClose, undoMs = UNDO_MS, card = OPEN_STEP }: Props) {
  const api = useApi();
  const [chapters, setChapters] = useState<Chapter[]>([]);
  /** The open book's chapters as the server sent them, with its split and language. */
  const [info, setInfo] = useState<BookChapters | null>(null);
  const [askLanguage, setAskLanguage] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** Said once a book's chapters have arrived; empty until then. */
  const [announcement, setAnnouncement] = useState("");
  /** The Change book dialog, open while another book is being chosen for the open one. */
  const [changing, setChanging] = useState(false);
  // the Book menu's dialogs live outside it, opened through their controllers, so closing one returns the focus to Book
  const [changeDialog] = useState(() => createDialogController());
  const [detailsDialog] = useState(() => createDialogController());
  const bookId = book?.book_id ?? null;
  /** The book removed and waiting out its Undo time. */
  const [pending, setPending] = useState<Book | null>(null);
  const pendingRef = useRef<Book | null>(null);
  /** Why a removal was refused, kept for the book it reopens. */
  const refused = useRef<string | null>(null);
  pendingRef.current = pending;
  const menuButton = useRef<HTMLButtonElement>(null);
  const removal = useUndoRemove(pending?.book_id ?? "", {
    undoMs,
    send: () => api.deleteBook(pendingRef.current!.book_id),
    onRemoved: () => setPending(null),
    onFailed: (words) => { // the book comes back, with why it couldn't go
      const back = pendingRef.current;
      setPending(null);
      refused.current = words; // said once the book is open again (opening clears the step's words)
      if (back) onBook(back);
      else setError(words);
    },
    row: menuButton,
  });

  // another book opened while one waits to be removed: it goes now
  useEffect(() => {
    if (pending && bookId && bookId !== pending.book_id) removal.now();
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  function removeBook() {
    if (!book) return;
    setError(null);
    setPending(book);
    removal.remove();
    onClose?.();
  }

  function undoRemove() {
    const back = pending;
    removal.undo();
    setPending(null);
    if (back) onBook(back);
  }

  useEffect(() => {
    setInfo(null);
    setChapters([]);
    setSelected([]);
    setError(refused.current);
    refused.current = null;
    setAnnouncement("");
    onChapters?.([]);
    if (bookId === null) return;
    let live = true;
    api.chapters(bookId).then(
      (c) => {
        if (!live) return;
        setInfo(c);
        arrived(c.chapters);
      },
      () => { if (live) setError(copy.somethingWentWrong); },
    );
    return () => { live = false; };
    // onChapters is the parent's callback and is read once per book on purpose
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, bookId]);

  /** A book's chapters arrived (opened, or split anew): all of them are chosen. */
  function arrived(list: Chapter[]) {
    const all = list.map((ch) => ch.n);
    setChapters(list);
    setSelected(all);
    setAnnouncement(copy.book.isIn(book?.title ?? "", all.length));
    onChapters?.(all);
  }

  /** The split or the language changed: the book's chapters as they now are, the chosen text still chosen (said on
   *  Make it when that is now more), and the book as it now reads. */
  function resplit(next: BookChapters) {
    setInfo(next);
    if (next.chosen === undefined) arrived(next.chapters);
    else {
      const now = next.chosen;
      const seconds = (list: Chapter[], picked: number[]) => list.filter((c) => picked.includes(c.n)).reduce((s, c) => s + c.seconds, 0);
      const more = seconds(next.chapters, now) - seconds(chapters, selected);
      const into = next.chapters.find((c) => c.n === now[0]);
      const note = !next.grew || more <= 0 ? undefined : selected.length === 1 && now.length === 1 && into
        ? copy.book.grewOne(into.title, 1, duration(more)) : copy.book.grewMany(now.length, duration(more));
      setChapters(next.chapters);
      setSelected(now);
      setAnnouncement(copy.book.isIn(book?.title ?? "", next.chapters.length));
      onChapters?.(now, note);
    }
    if (book) onBook({ ...book, depth: next.depth, lang: next.lang });
  }

  async function bring(work: () => Promise<Book>): Promise<boolean> {
    setError(null);
    setBusy(true);
    try {
      onBook(await work());
      return true;
    } catch (e) {
      setError(words(e, copy.somethingWentWrong));
      return false;
    } finally {
      setBusy(false);
    }
  }

  function upload(files: File[]) {
    const file = files[0];
    if (file) void bring(() => api.uploadBook(file)).then((ok) => { if (ok) changeDialog.close(); });
  }

  function change(next: number[]) {
    setSelected(next);
    onChapters?.(next);
  }

  const all = useRef<HTMLButtonElement>(null);
  useImperativeHandle(ref, () => ({
    selectAll: () => {
      change(chapters.map((c) => c.n));
      all.current?.focus();
    },
    setLanguage: (lang: string) => {
      if (!bookId) return;
      setError(null);
      api.putBookSettings(bookId, { lang, chosen: selected }).then(resplit, (e: unknown) => setError(words(e, copy.somethingWentWrong)));
    },
    chooseLanguage: () => setAskLanguage((n) => n + 1),
  }));

  const notes = (
    <>
      {busy ? <p role="status" className="my-2 text-sm text-muted-foreground">{copy.book.reading}</p> : null}
      {error ? <p role="alert" className="my-2 text-sm text-destructive">{error}</p> : null}
    </>
  );
  const bringing = (
    <>
      <FileInput className="max-w-none" accept=".epub,.fb2,.docx,.pdf,.txt,.zip" value={[]} onValueChange={(f) => upload(f)} onReject={() => setError(copy.book.badType)}>
        <FileInputDropzone className="flex flex-col items-center gap-2 rounded-xl border-2 border-dashed border-input bg-transparent p-6 text-center">
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="size-7 text-muted-foreground">
            <path d="M12 16V4M7 9l5-5 5 5M5 20h14" />
          </svg>
          <p className="m-0 text-sm text-muted-foreground">{copy.book.formats}</p>
          <p className="m-0 hidden text-muted-foreground pointer-fine:block">{copy.book.drop}</p>
          <div className="flex flex-wrap justify-center gap-2.5">
            <FileInputTrigger className={button.primary}>{copy.book.choose}</FileInputTrigger>
            <PasteDialog
              onPaste={async (title, text) => {
                const ok = await bring(() => api.pasteText(text, title || undefined));
                if (ok) changeDialog.close();
                return ok;
              }}
            />
          </div>
        </FileInputDropzone>
      </FileInput>
    </>
  );

  const summary = book
    ? [book.title, selected.length ? copy.make.chapters(selected.length) : copy.make.noChaptersChosen, languageName(book.lang)].join(" · ")
    : "";
  const step = (body: ReactNode) => (
    <StepCard id="book" n={1} title={copy.book.heading} summary={summary} {...card}>{body}</StepCard>
  );

  // With no book open the ways to bring one are on the page; with one open they wait behind "Change book".
  if (!book) {
    return step(
      <>
        {pending && removal.removing ? (
          <div className="mb-3 flex flex-wrap items-center gap-2.5">
            <p className="m-0 min-w-0 flex-1">{copy.book.removed(pending.title)}</p>
            <button ref={removal.undoButton} type="button" aria-label={copy.book.undoFor(pending.title)} className={button.secondarySmall} onClick={undoRemove}>
              {copy.make.undo}
            </button>
          </div>
        ) : null}
        {bringing}
        {notes}
        <BookPicker current={pending?.book_id ?? null} onPick={onBook} showPerson={owner} />
      </>,
    );
  }
  return step(
    <>
      <div className="mb-3 flex items-start gap-3">
        <p className="m-0 min-w-0 flex-1 text-sm text-muted-foreground">
          <strong className="font-serif text-xl font-medium text-foreground">{book.title}</strong>
          {book.author ? ` ${copy.book.by} ${book.author}` : ""}
        </p>
        <Menu>
          <MenuTrigger ref={menuButton} className={button.quiet}>{copy.book.menu}</MenuTrigger>
          <MenuContent>
            <MenuItem value="change" onSelect={() => { void changeDialog.open(); }}>{copy.book.changeItem}</MenuItem>
            <MenuItem value="details" onSelect={() => { void detailsDialog.open(); }}>{copy.book.detailsItem}</MenuItem>
            <MenuItem value="remove" onSelect={removeBook}>{copy.book.removeItem}</MenuItem>
          </MenuContent>
        </Menu>
      </div>
      <BookDetails key={book.book_id} book={book} onBook={onBook} controller={detailsDialog} owner={owner} />
      <Dialog controller={changeDialog} onOpenChange={(open) => { setChanging(open); setError(null); }}>
        <DialogBackdrop />
        <DialogContent>
          <DialogTitle>{copy.book.change}</DialogTitle>
          <BookPicker current={bookId} onPick={(b) => { onBook(b); changeDialog.close(); }} showPerson={owner} />
          {bringing}
          {notes}
          <DialogClose className={`${button.quiet} mt-3 w-full`}>{copy.book.close}</DialogClose>
        </DialogContent>
      </Dialog>
      {changing ? null : notes}
      <p role="status" className="sr-only">{announcement}</p>
      <ChapterList chapters={chapters} selected={selected} onChange={change} allRef={all} />
      {info ? <ChapterFix bookId={book.book_id} info={info} onChanged={resplit} chosen={selected} ask={askLanguage} /> : null}
    </>,
  );
}

function PasteDialog({ onPaste }: { onPaste: (title: string, text: string) => Promise<boolean> }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const needs = useId();
  return (
    <Dialog>
      {/* inside the drop zone, a click here must not also open the file picker */}
      <DialogTrigger className={button.secondary} onClick={(e) => e.stopPropagation()}>{copy.book.paste}</DialogTrigger>
      <DialogBackdrop />
      <DialogContent className="max-sm:h-[100dvh] max-sm:max-h-none" onClick={(e) => e.stopPropagation()}>
        <DialogTitle>{copy.book.paste}</DialogTitle>
        <div className={`${stack} my-4`}>
          <Field>
            <FieldLabel>{copy.book.pasteText}</FieldLabel>
            <Textarea className={`${textarea} min-h-64 font-serif text-base`} value={text} onChange={(e) => setText(e.currentTarget.value)} />
          </Field>
          <Field>
            <FieldLabel>{copy.book.pasteTitle}</FieldLabel>
            <Input className={input} value={title} placeholder={pastedTitle(text)} onChange={(e) => setTitle(e.currentTarget.value)} />
          </Field>
        </div>
        <DialogClose
          className={`${button.primary} w-full`}
          action={async () => {
            if (await onPaste(title.trim(), text)) {
              setTitle("");
              setText("");
            }
          }}
          disabled={!text.trim()} aria-describedby={text.trim() ? undefined : needs}>{copy.book.pasteUse}</DialogClose>
        <Needs id={needs} text={text.trim() ? null : copy.needs([copy.book.needText])} />
        <DialogClose className={`${button.quiet} mt-3 w-full`}>{copy.book.cancel}</DialogClose>
      </DialogContent>
    </Dialog>
  );
}
