import { useEffect, useState } from "react";
import { Field, FieldLabel } from "@ui-sdk/react/field";
import { selectTrigger } from "../shell/fields";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@ui-sdk/react/select";
import { useApi } from "../api/client";
import type { Book, PersonRef } from "../api/types";
import { copy } from "../copy";
import { button } from "../shell/buttons";

interface Props {
  /** The open book, left out of the list. */
  current: string | null;
  onPick: (book: Book) => void;
  /** The owner's list spans everyone's books: "All books", each saying whose it is, with a filter by person. */
  showPerson: boolean;
}

const EVERYONE = "";

export function BookPicker({ current, onPick, showPerson }: Props) {
  const api = useApi();
  const [books, setBooks] = useState<Book[]>([]);
  const [whose, setWhose] = useState(EVERYONE);
  useEffect(() => {
    let live = true;
    api.books().then((b) => { if (live) setBooks(b); }, () => {});
    return () => { live = false; };
  }, [api, current]);
  const others = books.filter((b) => b.book_id !== current);
  if (others.length === 0) return null;
  const people = [...new Map(others.map((b): [string, PersonRef] => [b.person.id, b.person])).values()];
  const shown = others.filter((b) => whose === EVERYONE || b.person.id === whose);
  const heading = showPerson ? copy.book.all : copy.book.yours;
  const choices = [{ value: EVERYONE, label: copy.book.everyone }, ...people.map((p) => ({ value: p.id, label: p.name }))];
  return (
    <section aria-label={heading}>
      <h2 className="mb-2.5 mt-6 border-t border-border pt-4 font-serif text-[1.0625rem] font-medium">{heading}</h2>
      {showPerson ? (
        <Field>
          <FieldLabel>{copy.book.whose}</FieldLabel>
          <Select items={choices} value={whose} onValueChange={(next) => setWhose(String(next ?? EVERYONE))}>
            <SelectTrigger className={selectTrigger}><SelectValue className="min-w-0 truncate" /></SelectTrigger>
            <SelectContent>
              {choices.map((c) => <SelectItem key={c.value} value={c.value}>{c.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </Field>
      ) : null}
      <ul className="m-0 grid list-none gap-2 p-0">
        {shown.map((b) => (
          <li key={b.book_id} className="flex flex-wrap items-center gap-x-1 rounded-lg border border-border bg-card-elevated px-2 py-1 text-sm text-muted-foreground">
            <button type="button" className={`${button.quiet} h-auto min-h-9 py-1.5 text-left font-serif text-base`} onClick={() => onPick(b)}>{b.title}</button>
            {b.author ? ` ${copy.book.by} ${b.author}` : ""}
            {showPerson ? ` (${b.person.name})` : ""}
          </li>
        ))}
      </ul>
    </section>
  );
}
