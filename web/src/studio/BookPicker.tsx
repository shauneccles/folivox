import { useEffect, useState } from "react";
import { useApi } from "../api/client";
import type { Book } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";

interface Props {
  /** The open book, left out of the list. */
  current: string | null;
  onPick: (book: Book) => void;
}

export function BookPicker({ current, onPick }: Props) {
  const api = useApi();
  const [books, setBooks] = useState<Book[]>([]);
  useEffect(() => {
    let live = true;
    api.books().then((b) => { if (live) setBooks(b); }, () => {});
    return () => { live = false; };
  }, [api, current]);
  const others = books.filter((b) => b.book_id !== current);
  if (others.length === 0) return null;
  return (
    <section aria-label={copy.book.yours}>
      <h2 className="mb-2.5 mt-6 border-t border-border pt-4 font-serif text-[1.0625rem] font-medium">{copy.book.yours}</h2>
      <ul className="m-0 grid list-none gap-2 p-0">
        {others.map((b) => (
          <li key={b.book_id} className="flex flex-wrap items-center gap-x-1 rounded-lg border border-border bg-card-elevated px-2 py-1 text-sm text-muted-foreground">
            <button type="button" className={`${button.quiet} h-auto min-h-9 py-1.5 text-left font-serif text-base`} onClick={() => onPick(b)}>{b.title}</button>
            {b.author ? ` ${copy.book.by} ${b.author}` : ""}
          </li>
        ))}
      </ul>
    </section>
  );
}
