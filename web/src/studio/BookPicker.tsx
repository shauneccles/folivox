import { useEffect, useState } from "react";
import { useApi } from "../api/client";
import type { Book } from "../api/types";
import { copy } from "../copy";

interface Props {
  /** The open book, left out of the list. */
  current: string | null;
  onPick: (book: Book) => void;
  /** The owner's list spans everyone's books, so each shows whose it is. */
  showPerson: boolean;
}

export function BookPicker({ current, onPick, showPerson }: Props) {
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
      <h2>{copy.book.yours}</h2>
      <ul>
        {others.map((b) => (
          <li key={b.book_id}>
            <button type="button" onClick={() => onPick(b)}>{b.title}</button>
            {b.author ? ` ${copy.book.by} ${b.author}` : ""}
            {showPerson ? ` (${b.person.name})` : ""}
          </li>
        ))}
      </ul>
    </section>
  );
}
