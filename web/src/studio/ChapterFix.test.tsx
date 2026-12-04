import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Book, BookChapters, Chapter } from "../api/types";
import { copy } from "../copy";
import { chapterTitle } from "../shell/format";
import { BookStep } from "./BookStep";

const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [], depth: 2, voices: "one",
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
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 3, chosen: [1, 2, 3, 4] }));
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(7));
    expect(onChapters).toHaveBeenLastCalledWith([1, 2, 3, 4, 5, 6, 7]);
    expect(onBook).toHaveBeenCalledWith({ ...BOOK, depth: 3, lang: "en" });
  });

  it("the split warning names the chapters it leaves stale (decision 3)", async () => {
    open({ chapters: async () => answer({ marked_stale: { "1": 2, "2": 0, "3": 0 }, marked_stale_names: { "1": ["Chapter 1", "Chapter 3"], "2": [], "3": [] } }) } as Partial<Api>);
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    expect(await screen.findByText(copy.book.staleAsk(2, ["Chapter 1", "Chapter 3"]))).toBeTruthy();
    expect(copy.book.staleAsk(2, ["Chapter 1", "Chapter 3"])).toBe("Chapter 1 and Chapter 3 will be read without their cast and tags until they're marked again.");
    expect(copy.book.staleAsk(5, ["A", "B", "C", "D", "E"])).toBe("A, B, C and 2 more will be read without their cast and tags until they're marked again.");
  });

  it("names chapters in capitals as the chapter list shows them, in plain case (review L5)", async () => {
    expect(chapterTitle("PART ONE. CHAPTER 1")).toBe("Part one. Chapter 1");
    expect(chapterTitle("CHAPTER IV: THE MILL")).toBe("Chapter IV: The mill");
    expect(chapterTitle("Chapter 1. The NATO summit")).toBe("Chapter 1. The NATO summit"); // not all capitals: as it is
    const shouting = [1, 2].map((n) => ({ n, title: `PART ONE. CHAPTER ${n}`, chars: 100, seconds: 60 }));
    open({ chapters: async () => answer({ chapters: shouting, marked_stale: { "1": 2, "2": 0, "3": 0 },
      marked_stale_names: { "1": ["PART ONE. CHAPTER 1", "PART ONE. CHAPTER 2"], "2": [], "3": [] } }) } as Partial<Api>);
    expect(await screen.findByText("1. Part one. Chapter 1")).toBeTruthy();
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    expect(await screen.findByText(copy.book.staleAsk(2, ["Part one. Chapter 1", "Part one. Chapter 2"]))).toBeTruthy();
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
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 1, chosen: [1, 2, 3, 4] }));
  });

  it("a book split deeper on the classic page shows no choice, and More, shorter moves it to 3 (review m3)", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 3, chapters: chaptersOf(5) }));
    open({ putBookSettings, chapters: async () => answer({ depth: 5 }) } as Partial<Api>);
    await unfold();
    expect(screen.getAllByRole("radio").map((r) => r.getAttribute("aria-checked"))).toEqual(["false", "false", "false"]);
    fireEvent.click(radio(copy.book.splits[3]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 3, chosen: [1, 2, 3, 4] }));
  });

  it("a coarser split keeps the chosen text, and says so when that makes more (review N1)", async () => {
    const parts: Chapter[] = [{ n: 1, title: "Part One", chars: 300, seconds: 180 }, { n: 2, title: "Part Two", chars: 100, seconds: 60 }];
    const putBookSettings = vi.fn(async () => answer({ depth: 1, chapters: parts, chosen: [1], grew: true }));
    const { onChapters } = open({ putBookSettings });
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(4));
    fireEvent.click(screen.getByRole("checkbox", { name: copy.book.allChapters }));
    fireEvent.click(screen.getAllByRole("option")[1]!);
    expect(onChapters).toHaveBeenLastCalledWith([2]);
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 1, chosen: [2] }));
    const said = "Your chosen chapter is now part of Part One, so this makes 1 chapter (about 2 min more).";
    await waitFor(() => expect(onChapters).toHaveBeenLastCalledWith([1], said));
  });

  it("a split that holds just the chosen text says nothing more", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 3, chapters: chaptersOf(6), chosen: [3, 4], grew: false }));
    const { onChapters } = open({ putBookSettings });
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(4));
    fireEvent.click(screen.getByRole("checkbox", { name: copy.book.allChapters }));
    fireEvent.click(screen.getAllByRole("option")[1]!);
    await unfold();
    fireEvent.click(radio(copy.book.splits[3]));
    await waitFor(() => expect(onChapters).toHaveBeenLastCalledWith([3, 4], undefined));
  });

  it("a split with nothing stale saves at once", async () => {
    const putBookSettings = vi.fn(async () => answer({ depth: 1, chapters: chaptersOf(2) }));
    open({ putBookSettings, chapters: async () => answer({ marked_stale: { "1": 0, "2": 0, "3": 0 } }) } as Partial<Api>);
    await unfold();
    fireEvent.click(radio(copy.book.splits[1]));
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { depth: 1, chosen: [1, 2, 3, 4] }));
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
    await waitFor(() => expect(putBookSettings).toHaveBeenCalledWith("b1", { lang: "de", chosen: [1, 2, 3, 4] }));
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
