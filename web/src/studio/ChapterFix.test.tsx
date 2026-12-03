import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Book, BookChapters, Chapter } from "../api/types";
import { copy } from "../copy";
import { BookStep } from "./BookStep";

const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [], depth: 2,
  person: { id: "g1", name: "Gina" },
};

const chaptersOf = (n: number): Chapter[] => Array.from({ length: n }, (_, i) => ({ n: i + 1, title: `Chapter ${i + 1}`, chars: 100, seconds: 60 }));

function answer(over: Partial<BookChapters> = {}): BookChapters {
  return {
    book_id: "b1", title: "Moby", author: "Melville", lang: "en", lang_name: "English", chars: 1000, estimated_seconds: 60,
    chapters: chaptersOf(4), warnings: [], depth: 2, cover: "", has_cover: false, detected: null, marked_stale: {}, ...over,
  };
}

function open(api: Partial<Api>, { onBook = vi.fn(), onChapters = vi.fn() } = {}) {
  const full = { books: async () => [], chapters: async () => answer(), ...api } as unknown as Api;
  render(<ApiProvider api={full}><BookStep book={BOOK} onBook={onBook} onChapters={onChapters} /></ApiProvider>);
  return { onBook, onChapters };
}

async function unfold() {
  const toggle = await screen.findByRole("button", { name: copy.book.chaptersWrong });
  fireEvent.click(toggle);
  return toggle;
}

const radio = (label: string | undefined) => screen.getByRole("radio", { name: label! });

describe("Chapters look wrong?", () => {
  it("choosing More, shorter saves depth 3, and the new chapters come all chosen", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 3, chapters: chaptersOf(7) }));
    const { onBook, onChapters } = open({ putBookSettings });
    await unfold();
    expect(radio(copy.book.splits[2]).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(radio(copy.book.splits[3]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 3 }));
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(7));
    expect(onChapters).toHaveBeenLastCalledWith([1, 2, 3, 4, 5, 6, 7]);
    expect(onBook).toHaveBeenCalledWith({ ...BOOK, depth: 3, lang: "en" });
  });

  it("a split that leaves marked chapters stale asks first, naming how many; Keep it sends nothing", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 1, chapters: chaptersOf(2) }));
    open({ putBookSettings, chapters: async () => answer({ marked_stale: { "1": 4, "2": 0, "3": 0 } }) } as Partial<Api>);
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    expect(await screen.findByText(copy.book.staleAsk(4))).toBeTruthy();
    expect(copy.book.staleAsk(4)).toBe("4 marked chapters will be read without their cast and tags.");
    fireEvent.click(screen.getByRole("button", { name: copy.book.staleNo }));
    expect(putBookSettings).not.toHaveBeenCalled();
    expect(screen.queryByText(copy.book.staleAsk(4))).toBeNull();
    fireEvent.click(radio(copy.book.splits[1]));
    fireEvent.click(await screen.findByRole("button", { name: copy.book.staleYes }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 1 }));
  });

  it("a book split deeper on the classic page shows no choice, and More, shorter moves it to 3 (review m3)", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 3, chapters: chaptersOf(5) }));
    open({ putBookSettings, chapters: async () => answer({ depth: 5 }) } as Partial<Api>);
    await unfold();
    expect(screen.getAllByRole("radio").map((r) => r.getAttribute("aria-checked"))).toEqual(["false", "false", "false"]);
    fireEvent.click(radio(copy.book.splits[3]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 3 }));
  });

  it("a split with nothing stale saves at once", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 1, chapters: chaptersOf(2) }));
    open({ putBookSettings, chapters: async () => answer({ marked_stale: { "1": 0, "2": 0, "3": 0 } }) } as Partial<Api>);
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 1 }));
    expect(screen.queryByRole("button", { name: copy.book.staleYes })).toBeNull();
  });

  it("the language the text reads as is listed first", async () => {
    open({ chapters: async () => answer({ detected: "de" }) } as Partial<Api>);
    await unfold();
    fireEvent.click(screen.getByRole("combobox", { name: copy.voice.language }));
    const names = (await screen.findAllByRole("option", { hidden: true })).filter((o) => !o.id.startsWith("chapter-row-"))
      .map((o) => o.textContent);
    expect(names.slice(0, 2)).toEqual(["German", "English"]);
  });

  it("choosing a language saves it and reports the book's new language", async () => {
    const putBookSettings = vi.fn(async () => answer({ lang: "de", lang_name: "Deutsch" }));
    const { onBook } = open({ putBookSettings, chapters: async () => answer({ detected: "de" }) } as Partial<Api>);
    await unfold();
    fireEvent.click(screen.getByRole("combobox", { name: copy.voice.language }));
    fireEvent.click(await screen.findByRole("option", { name: "German", hidden: true }));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { lang: "de" }));
    await waitFor(() => expect(onBook).toHaveBeenCalledWith({ ...BOOK, depth: 2, lang: "de" }));
  });

  it("a known reading note shows in words, an unknown code not at all", async () => {
    open({ chapters: async () => answer({ lang: "ru", warnings: ["lang_uk", "odd_code"] }) } as Partial<Api>);
    await unfold();
    expect(screen.getByText(copy.book.warnings.lang_uk!)).toBeTruthy();
    expect(screen.queryByText(/odd_code/)).toBeNull();
  });

  it("a refused change says the server's words and keeps the old choice", async () => {
    const putBookSettings = vi.fn(async () => {
      throw new ApiFailure("This book's cast and tags are being made. Try again when they're done.", 409);
    });
    open({ putBookSettings });
    await unfold();
    fireEvent.click(radio(copy.book.splits[3]));
    expect((await screen.findByRole("alert")).textContent).toBe("This book's cast and tags are being made. Try again when they're done.");
    expect(radio(copy.book.splits[2]).getAttribute("aria-checked")).toBe("true");
  });

  it("folded, it is one control: no split and no language until it opens", async () => {
    open({});
    const toggle = await screen.findByRole("button", { name: copy.book.chaptersWrong });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    fireEvent.click(toggle);
    expect(within(screen.getByRole("radiogroup", { name: copy.book.split })).getAllByRole("radio").map((r) => r.textContent?.trim() || r.closest("label")?.textContent))
      .toEqual([copy.book.splits[1], copy.book.splits[2], copy.book.splits[3]]);
  });
});
