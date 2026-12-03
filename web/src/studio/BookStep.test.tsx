import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Book, Chapter } from "../api/types";
import { copy } from "../copy";
import { BookStep, pastedTitle } from "./BookStep";

const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [], depth: 2, voices: "one",
  person: { id: "g1", name: "Gina" },
};

function chaptersOf(count: number): Chapter[] {
  return Array.from({ length: count }, (_, i) => ({ n: i + 1, title: `Chapter ${i + 1}`, chars: 100, seconds: 60 }));
}

function fake(extra: Partial<Api> = {}, count = 5): Api {
  return {
    books: async () => [],
    chapters: async (id: string) => ({ book_id: id, chapters: chaptersOf(count) }),
    ...extra,
  } as unknown as Api;
}

function open(api: Api, book: Book | null = BOOK, onBook: (b: Book) => void = () => {}, owner = false) {
  const view = render(<ApiProvider api={api}><BookStep book={book} onBook={onBook} owner={owner} /></ApiProvider>);
  return view;
}

const boxes = () => screen.getAllByRole("option");
const row = (n: number) => document.getElementById(`chapter-row-${n}`)!;
const on = (el: HTMLElement) => el.getAttribute("aria-selected") === "true";
const allBox = () => screen.getByRole("checkbox", { name: copy.book.allChapters });
/** Picks an item of the Book menu. */
async function fromBookMenu(item: string) {
  fireEvent.click(screen.getByRole("button", { name: copy.book.menu }));
  fireEvent.click(await screen.findByRole("menuitem", { name: item, hidden: true }));
}
/** Opens "Change book", where a book that is open keeps upload, paste and the other books. */
async function changeBook() {
  await fromBookMenu(copy.book.changeItem);
  return titled(copy.book.change);
}
/** The open dialog with this title (jsdom gives a popover dialog no accessible name, so its title is read). */
function titled(title: string) {
  return waitFor(() => {
    const found = screen.queryAllByRole("dialog", { hidden: true })
      .find((d) => document.getElementById(d.getAttribute("aria-labelledby") ?? "")?.textContent === title);
    if (!found) throw new Error(`no dialog titled ${title}`);
    return found;
  });
}

describe("BookStep", () => {
  it("upload calls uploadBook and opens the result", async () => {
    const uploadBook = vi.fn(async (_f: File) => BOOK);
    const onBook = vi.fn();
    const { container } = open(fake({ uploadBook }), null, onBook);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["x"], "moby.epub");
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() => expect(onBook).toHaveBeenCalledWith(BOOK));
    expect(uploadBook).toHaveBeenCalledWith(file);
  });

  it("a wrong file type is refused with the plain sentence and not sent", async () => {
    const uploadBook = vi.fn(async (_f: File) => BOOK);
    const { container } = open(fake({ uploadBook }), null);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "song.mp3")] } });
    expect((await screen.findByRole("alert")).textContent).toBe(copy.book.badType);
    expect(uploadBook).not.toHaveBeenCalled();
  });

  it("paste dialog posts title and text", async () => {
    const pasteText = vi.fn(async (_t: string, _title?: string) => BOOK);
    const onBook = vi.fn();
    open(fake({ pasteText }), null, onBook);
    fireEvent.click(screen.getByRole("button", { name: copy.book.paste }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.change(within(dialog).getByLabelText(copy.book.pasteTitle), { target: { value: "My story" } });
    fireEvent.change(within(dialog).getByLabelText(copy.book.pasteText), { target: { value: "Once upon a time." } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.book.pasteUse, hidden: true }));
    await waitFor(() => expect(pasteText).toHaveBeenCalledWith("Once upon a time.", "My story"));
    await waitFor(() => expect(onBook).toHaveBeenCalledWith(BOOK));
  });

  it("the drop zone lists its formats, and Paste text is a button beside Choose a file", () => {
    open(fake(), null);
    expect(screen.getByText(copy.book.formats)).toBeTruthy();
    const choose = screen.getByRole("button", { name: copy.book.choose });
    const paste = screen.getByRole("button", { name: copy.book.paste });
    expect(choose.parentElement).toBe(paste.parentElement);
  });

  it("the paste dialog puts the text first and offers the derived title", async () => {
    const pasteText = vi.fn(async (_t: string, _title?: string) => BOOK);
    open(fake({ pasteText }), null);
    fireEvent.click(screen.getByRole("button", { name: copy.book.paste }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    const boxes = within(dialog).getAllByRole("textbox", { hidden: true });
    expect(boxes[0]).toBe(within(dialog).getByLabelText(copy.book.pasteText));
    expect(boxes[1]).toBe(within(dialog).getByLabelText(copy.book.pasteTitle));
    fireEvent.change(boxes[0]!, { target: { value: "\n  The Lighthouse  \nIt was dark." } });
    expect((boxes[1] as HTMLInputElement).placeholder).toBe("The Lighthouse");
    fireEvent.click(within(dialog).getByRole("button", { name: copy.book.pasteUse, hidden: true }));
    await waitFor(() => expect(pasteText).toHaveBeenCalledWith("\n  The Lighthouse  \nIt was dark.", undefined));
  });

  it.each([
    ["a".repeat(70), "a".repeat(60)],
    ["   \n\n", ""],
    ["word ".repeat(12), "word ".repeat(12).slice(0, 60).trimEnd()],
    ["\n\n  First line  \nsecond", "First line"],
    ['A/B: "C" - D', "A B   C  – D"],
    ["...", "Pasted text"],
    [" . \nreal", "Pasted text"],
  ])("pastedTitle %j is the title the server stores", (text, title) => {
    expect(pastedTitle(text)).toBe(title);
  });

  it("a book that comes in is announced with its chapters", async () => {
    open(fake({}, 2), BOOK);
    expect((await screen.findByText("Moby is in: 2 chapters.")).getAttribute("role")).toBe("status");
  });

  it("a one-chapter book is announced in the singular, and the note goes when the book does", async () => {
    const api = fake({}, 1);
    const view = open(api, BOOK);
    await screen.findByText("Moby is in: 1 chapter.");
    view.rerender(<ApiProvider api={api}><BookStep book={null} onBook={() => {}} /></ApiProvider>);
    await waitFor(() => expect(screen.queryByText(/is in:/)).toBeNull());
  });

  it("the owner's list is All books, with a filter by person; a guest's is Your books", async () => {
    const mine = { ...BOOK, book_id: "b2", title: "Emma", person: { id: "o", name: "Olly" } };
    const theirs = { ...BOOK, book_id: "b3", title: "Dracula", person: { id: "g2", name: "Hal" } };
    const view = open(fake({ books: async () => [mine, theirs, { ...theirs, book_id: "b4", title: "Carmilla" }] }), null, () => {}, true);
    expect(await screen.findByRole("heading", { name: copy.book.all })).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Dracula" })).toBeTruthy();
    fireEvent.click(screen.getByRole("combobox", { name: copy.book.whose }));
    const options = (await screen.findAllByRole("option", { hidden: true })).map((o) => o.textContent);
    expect(options).toEqual([copy.book.everyone, "Olly", "Hal"]);
    fireEvent.click(screen.getByRole("option", { name: "Hal", hidden: true }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Emma" })).toBeNull());
    expect(screen.getByRole("button", { name: "Dracula" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Carmilla" })).toBeTruthy();
    view.unmount();
    open(fake({ books: async () => [mine] }), null);
    expect(await screen.findByRole("heading", { name: copy.book.yours })).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: copy.book.whose })).toBeNull();
  });

  it("Use this text names what it needs while it is off", async () => {
    open(fake(), null);
    fireEvent.click(screen.getByRole("button", { name: copy.book.paste }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    const use = within(dialog).getByRole("button", { name: copy.book.pasteUse, hidden: true });
    const line = within(dialog).getByText(copy.needs([copy.book.needText]));
    expect(use.getAttribute("aria-describedby")).toBe(line.id);
    fireEvent.change(within(dialog).getByLabelText(copy.book.pasteText), { target: { value: "Once." } });
    expect(within(dialog).queryByText(copy.needs([copy.book.needText]))).toBeNull();
  });

  it("chapters all selected by default; the All chapters box clears; shift-click selects range", async () => {
    open(fake());
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(boxes().every(on)).toBe(true);
    expect(allBox().getAttribute("aria-checked")).toBe("true");
    fireEvent.click(allBox());
    expect(boxes().some(on)).toBe(false);
    expect(allBox().getAttribute("aria-checked")).toBe("false");
    fireEvent.click(boxes()[1]!);
    fireEvent.click(boxes()[3]!, { shiftKey: true });
    expect(boxes().map(on)).toEqual([false, true, true, true, false]);
    expect(allBox().getAttribute("aria-checked")).toBe("mixed");
    fireEvent.click(allBox());
    expect(boxes().every(on)).toBe(true);
    expect(allBox().getAttribute("aria-checked")).toBe("true");
  });

  it("reports the chosen chapters", async () => {
    const onChapters = vi.fn();
    render(<ApiProvider api={fake()}><BookStep book={BOOK} onBook={() => {}} onChapters={onChapters} /></ApiProvider>);
    await waitFor(() => expect(onChapters).toHaveBeenCalledWith([1, 2, 3, 4, 5]));
    fireEvent.click(allBox());
    expect(onChapters).toHaveBeenLastCalledWith([]);
  });

  it("300 chapters: All responds and only visible rows render", async () => {
    open(fake({}, 300));
    await waitFor(() => expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy());
    expect(boxes().length).toBeLessThan(40);
    fireEvent.click(allBox());
    expect(screen.getByText(copy.book.selected(0, 300))).toBeTruthy();
    fireEvent.click(allBox());
    expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy();
    const list = screen.getByRole("listbox", { name: copy.book.chapters });
    list.scrollTop = 36 * 200;
    fireEvent.scroll(list);
    expect(screen.getByText("201. Chapter 201")).toBeTruthy();
    expect(screen.queryByText("2. Chapter 2")).toBeNull(); // row 1 stays: it is the current row
  });

  it("300 chapters: End then Space toggles the last; ArrowUp moves to 299, rendered and current", async () => {
    open(fake({}, 300));
    await waitFor(() => expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy());
    const list = screen.getByRole("listbox");
    list.focus();
    fireEvent.keyDown(list, { key: "End" });
    fireEvent.keyDown(list, { key: " " });
    expect(screen.getByText(copy.book.selected(299, 300))).toBeTruthy();
    expect(on(row(300))).toBe(false);
    fireEvent.keyDown(list, { key: "ArrowUp" });
    expect(row(299)).toBeTruthy();
    expect(list.getAttribute("aria-activedescendant")).toBe(row(299).id);
    expect(document.activeElement).toBe(list);
    expect(boxes().length).toBeLessThan(40);
    fireEvent.keyDown(list, { key: "Home" });
    expect(list.getAttribute("aria-activedescendant")).toBe("chapter-row-1");
    // Shift+Arrow extends from the last toggled chapter (300) to the current one, so 300 is selected again
    fireEvent.keyDown(list, { key: "ArrowDown", shiftKey: true });
    expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy();
  });

  it("clears the reported chapters when the book changes or goes", async () => {
    const onChapters = vi.fn();
    const api = fake();
    const view = render(<ApiProvider api={api}><BookStep book={BOOK} onBook={() => {}} onChapters={onChapters} /></ApiProvider>);
    await waitFor(() => expect(onChapters).toHaveBeenLastCalledWith([1, 2, 3, 4, 5]));
    view.rerender(<ApiProvider api={api}><BookStep book={null} onBook={() => {}} onChapters={onChapters} /></ApiProvider>);
    await waitFor(() => expect(onChapters).toHaveBeenLastCalledWith([]));
  });

  it("paste fields are empty again after a successful paste", async () => {
    open(fake({ pasteText: async () => BOOK }), null);
    fireEvent.click(screen.getByRole("button", { name: copy.book.paste }));
    let dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.change(within(dialog).getByLabelText(copy.book.pasteText), { target: { value: "Once." } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.book.pasteUse, hidden: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: copy.book.paste }));
    dialog = await screen.findByRole("dialog", { hidden: true });
    expect((within(dialog).getByLabelText(copy.book.pasteText) as HTMLTextAreaElement).value).toBe("");
  });

  it("a guest finds the split and the language only behind Chapters look wrong?", async () => {
    open(fake());
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.book.chaptersWrong }));
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getAllByRole("combobox", { name: copy.voice.language })).toHaveLength(1);
  });

  it("lists the other books, with each person for the owner", async () => {
    const other: Book = { ...BOOK, book_id: "b2", title: "Emma", author: "Austen", person: { id: "g2", name: "Sam" } };
    const onBook = vi.fn();
    open(fake({ books: async () => [BOOK, other] }), BOOK, onBook, true);
    const change = await changeBook();
    const list = await within(change).findByRole("region", { name: copy.book.all, hidden: true });
    expect(list.textContent).toContain("(Sam)");
    expect(within(list).queryByText("Moby")).toBeNull();
    fireEvent.click(within(list).getByRole("button", { name: "Emma", hidden: true }));
    expect(onBook).toHaveBeenCalledWith(other);
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull()); // picking closes it
  });

  it("with no book open the books are listed on the page", async () => {
    open(fake({ books: async () => [BOOK] }), null);
    const list = await screen.findByRole("region", { name: copy.book.yours });
    expect(within(list).getByRole("button", { name: "Moby" })).toBeTruthy();
  });

  it("with a book open, one Book menu holds Change book…, Edit details… and Remove this book", async () => {
    open(fake(), BOOK);
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(screen.queryByRole("button", { name: copy.book.change })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.book.detailsItem })).toBeNull();
    const menu = screen.getByRole("button", { name: copy.book.menu });
    expect(menu.parentElement!.textContent).toContain(BOOK.title);
    fireEvent.click(menu);
    const items = (await screen.findAllByRole("menuitem", { hidden: true })).map((i) => i.textContent);
    expect(items).toEqual([copy.book.changeItem, copy.book.detailsItem, copy.book.removeItem]);
  });

  it("with a book open, upload and paste wait behind Change book…", async () => {
    const pasteText = vi.fn(async (_t: string, _title?: string) => BOOK);
    const onBook = vi.fn();
    open(fake({ pasteText }), BOOK, onBook);
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(screen.queryByRole("button", { name: copy.book.choose })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.book.paste })).toBeNull();
    const change = await changeBook();
    expect(within(change).getByRole("button", { name: copy.book.choose, hidden: true })).toBeTruthy();
    expect(within(change).queryByRole("button", { name: copy.book.detailsItem, hidden: true })).toBeNull();
    fireEvent.click(within(change).getByRole("button", { name: copy.book.paste, hidden: true }));
    const paste = await titled(copy.book.paste);
    fireEvent.change(within(paste).getByLabelText(copy.book.pasteText), { target: { value: "Once." } });
    fireEvent.click(within(paste).getByRole("button", { name: copy.book.pasteUse, hidden: true }));
    await waitFor(() => expect(pasteText).toHaveBeenCalledWith("Once.", undefined));
    await waitFor(() => expect(onBook).toHaveBeenCalledWith(BOOK));
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull()); // a new book closes it
  });
});


const EMMA: Book = { ...BOOK, book_id: "b2", title: "Emma", author: "Austen" };

/** A BookStep whose parent closes and opens books as the Studio does. */
function removable(extra: Partial<Api> = {}, undoMs = 60_000) {
  const onBook = vi.fn();
  const onClose = vi.fn();
  const deleteBook = vi.fn(async (_id: string) => {});
  const api = fake({ deleteBook, books: async () => [BOOK, EMMA], ...extra });
  function Studio() {
    const [book, setBook] = useState<Book | null>(BOOK);
    return <BookStep book={book} onBook={(b) => { onBook(b); setBook(b); }} onClose={() => { onClose(); setBook(null); }} undoMs={undoMs} />;
  }
  render(<ApiProvider api={api}><Studio /></ApiProvider>);
  return { onBook, onClose, deleteBook: (extra.deleteBook as typeof deleteBook | undefined) ?? deleteBook };
}

async function removeIt() {
  await waitFor(() => expect(boxes()).toHaveLength(5));
  await fromBookMenu(copy.book.removeItem);
}

describe("Remove this book", () => {
  it("closes the book, offers Undo, and sends the removal when the time is up", async () => {
    const { onClose, deleteBook } = removable({}, 300);
    await removeIt();
    expect(onClose).toHaveBeenCalled();
    expect(await screen.findByText(copy.book.removed("Moby"))).toBeTruthy();
    expect(copy.book.removed("Moby")).toBe("Removed “Moby”. Audiobooks made from it stay.");
    expect(deleteBook).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: copy.book.undoFor("Moby") }));
    await waitFor(() => expect(deleteBook).toHaveBeenCalledWith("b1"), { timeout: 2000 });
    await waitFor(() => expect(screen.queryByText(copy.book.removed("Moby"))).toBeNull());
  });

  it("Undo brings the book back and sends nothing", async () => {
    const { onBook, deleteBook } = removable();
    await removeIt();
    fireEvent.click(await screen.findByRole("button", { name: copy.book.undoFor("Moby") }));
    expect(onBook).toHaveBeenLastCalledWith(BOOK);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: copy.book.menu })));
    expect(deleteBook).not.toHaveBeenCalled();
  });

  it("a refused removal brings the book back with the server's words", async () => {
    const words = "This book is being made into an audiobook. Stop it first.";
    const deleteBook = vi.fn(async () => { throw new ApiFailure(words, 409); });
    const { onBook } = removable({ deleteBook } as Partial<Api>, 50);
    await removeIt();
    await waitFor(() => expect(onBook).toHaveBeenLastCalledWith(BOOK));
    expect((await screen.findByRole("alert")).textContent).toBe(words);
  });

  it("the book being removed isn't among Your books", async () => {
    removable();
    await removeIt();
    const list = await screen.findByRole("region", { name: copy.book.yours });
    await waitFor(() => expect(within(list).getByRole("button", { name: "Emma" })).toBeTruthy());
    expect(within(list).queryByRole("button", { name: "Moby" })).toBeNull();
  });

  it("a second removal in the same visit is sent too, and its Undo line goes (review H2)", async () => {
    const { deleteBook } = removable({}, 100);
    await removeIt();
    await waitFor(() => expect(deleteBook).toHaveBeenCalledWith("b1"));
    await waitFor(() => expect(screen.queryByText(copy.book.removed("Moby"))).toBeNull());
    const list = await screen.findByRole("region", { name: copy.book.yours });
    fireEvent.click(await within(list).findByRole("button", { name: "Emma" }));
    await removeIt();
    await waitFor(() => expect(deleteBook).toHaveBeenCalledWith("b2"), { timeout: 2000 });
    await waitFor(() => expect(screen.queryByText(copy.book.removed("Emma"))).toBeNull());
  });

  it("opening another book during Undo still removes the first", async () => {
    const { deleteBook, onBook } = removable();
    await removeIt();
    const list = await screen.findByRole("region", { name: copy.book.yours });
    fireEvent.click(await within(list).findByRole("button", { name: "Emma" }));
    expect(onBook).toHaveBeenLastCalledWith(EMMA);
    await waitFor(() => expect(deleteBook).toHaveBeenCalledWith("b1"));
  });
});
