import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Book, Chapter } from "../api/types";
import { copy } from "../copy";
import { BookStep } from "./BookStep";

const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [],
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

  it("the pencil saves title and author and shows them", async () => {
    const putBookMeta = vi.fn(async () => ({ meta: { title: "Moby-Dick", author: "H. Melville" } }));
    const onBook = vi.fn();
    open(fake({ putBookMeta }), BOOK, onBook);
    fireEvent.click(screen.getByRole("button", { name: copy.book.edit }));
    const dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.change(within(dialog).getByLabelText(copy.book.title), { target: { value: "Moby-Dick" } });
    fireEvent.change(within(dialog).getByLabelText(copy.book.author), { target: { value: "H. Melville" } });
    fireEvent.click(within(dialog).getByRole("button", { name: copy.book.save, hidden: true }));
    await waitFor(() => expect(putBookMeta).toHaveBeenCalledWith("b1", { title: "Moby-Dick", author: "H. Melville" }));
    await waitFor(() => expect(onBook).toHaveBeenCalledWith({ ...BOOK, title: "Moby-Dick", author: "H. Melville" }));
  });

  it("chapters all selected by default; None clears; shift-click selects range", async () => {
    open(fake());
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(boxes().every(on)).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: copy.book.none }));
    expect(boxes().some(on)).toBe(false);
    fireEvent.click(boxes()[1]!);
    fireEvent.click(boxes()[3]!, { shiftKey: true });
    expect(boxes().map(on)).toEqual([false, true, true, true, false]);
    fireEvent.click(screen.getByRole("button", { name: copy.book.all }));
    expect(boxes().every(on)).toBe(true);
  });

  it("reports the chosen chapters", async () => {
    const onChapters = vi.fn();
    render(<ApiProvider api={fake()}><BookStep book={BOOK} onBook={() => {}} onChapters={onChapters} /></ApiProvider>);
    await waitFor(() => expect(onChapters).toHaveBeenCalledWith([1, 2, 3, 4, 5]));
    fireEvent.click(screen.getByRole("button", { name: copy.book.none }));
    expect(onChapters).toHaveBeenLastCalledWith([]);
  });

  it("300 chapters: All responds and only visible rows render", async () => {
    open(fake({}, 300));
    await waitFor(() => expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy());
    expect(boxes().length).toBeLessThan(40);
    fireEvent.click(screen.getByRole("button", { name: copy.book.none }));
    expect(screen.getByText(copy.book.selected(0, 300))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.book.all }));
    expect(screen.getByText(copy.book.selected(300, 300))).toBeTruthy();
    const list = document.querySelector(".chapter-list") as HTMLElement;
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

  it("guest sees no split depth or language controls", async () => {
    open(fake());
    await waitFor(() => expect(boxes()).toHaveLength(5));
    expect(screen.queryByLabelText(/depth|split|language/i)).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("lists the other books, with each person for the owner", async () => {
    const other: Book = { ...BOOK, book_id: "b2", title: "Emma", author: "Austen", person: { id: "g2", name: "Sam" } };
    const onBook = vi.fn();
    open(fake({ books: async () => [BOOK, other] }), BOOK, onBook, true);
    const list = await screen.findByRole("region", { name: copy.book.yours });
    expect(list.textContent).toContain("(Sam)");
    expect(within(list).queryByText("Moby")).toBeNull();
    fireEvent.click(within(list).getByRole("button", { name: "Emma" }));
    expect(onBook).toHaveBeenCalledWith(other);
  });
});
