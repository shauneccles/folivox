import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Book, BookMeta } from "../api/types";
import { copy } from "../copy";
import { BookStep } from "./BookStep";

const BOOK: Book = {
  book_id: "b1", title: "Moby", author: "Melville", lang: "en", chars: 1000, name: "moby.epub", used: 0, warnings: [], depth: 2, voices: "one",
  person: { id: "g1", name: "Gina" },
};
const OWN: BookMeta = {
  title: "Moby", author: "Melville", narrator: "", series: "", series_part: "", year: "1851", genre: "Audiobook",
  description: "A whale.",
};
const SAVED: BookMeta = { ...OWN, title: "Moby-Dick", narrator: "Anna", series: "Sea", series_part: "1" };

function fake(extra: Partial<Api> = {}, cover: { cover: string; has_cover: boolean } = { cover: "", has_cover: false }): Api {
  return {
    books: async () => [],
    book: async () => ({ ...BOOK, ...cover }),
    chapters: async (id: string) => ({ book_id: id, chapters: [{ n: 1, title: "One", chars: 10, seconds: 6 }] }),
    bookDetails: async () => ({ meta: SAVED, defaults: OWN }),
    putBookMeta: async () => ({ meta: SAVED, defaults: OWN }),
    putCover: async () => ({ cover: "custom" }),
    coverUrl: (bid: string, stamp: number) => `/cover/${bid}?v=${stamp}`,
    ...extra,
  } as unknown as Api;
}

function open(api: Api, { onBook = () => {}, owner = false, book = BOOK }: { onBook?: (b: Book) => void; owner?: boolean; book?: Book } = {}) {
  return render(<ApiProvider api={api}><BookStep book={book} onBook={onBook} owner={owner} /></ApiProvider>);
}

/** Opens Edit details from the Book menu and waits for the saved details to fill it. */
async function details(): Promise<HTMLElement> {
  fireEvent.click(screen.getByRole("button", { name: copy.book.menu }));
  fireEvent.click(await screen.findByRole("menuitem", { name: copy.book.detailsItem, hidden: true }));
  const dialog = await waitFor(() => {
    const found = screen.queryAllByRole("dialog", { hidden: true })
      .find((d) => document.getElementById(d.getAttribute("aria-labelledby") ?? "")?.textContent === copy.book.detailsHeading);
    if (!found) throw new Error("no details dialog");
    return found;
  });
  await waitFor(() => expect((within(dialog).getByLabelText(copy.book.title) as HTMLInputElement).value).toBe("Moby-Dick"));
  return dialog;
}

const field = (dialog: HTMLElement, label: string) => within(dialog).getByLabelText(label) as HTMLInputElement;
const button = (dialog: HTMLElement, name: string) => within(dialog).queryByRole("button", { name, hidden: true });

describe("Edit details", () => {
  it("Save waits for the saved details: one that never came can't blank them (review m1)", async () => {
    const putBookMeta = vi.fn(async () => ({ meta: SAVED, defaults: OWN }));
    open(fake({ putBookMeta, bookDetails: async () => { throw new ApiFailure("Not now", 503); } } as Partial<Api>));
    fireEvent.click(screen.getByRole("button", { name: copy.book.menu }));
    fireEvent.click(await screen.findByRole("menuitem", { name: copy.book.detailsItem, hidden: true }));
    const alert = await screen.findByRole("alert", { hidden: true });
    expect(alert.textContent).toBe(copy.somethingWentWrong);
    const dialog = alert.closest("[role=dialog]") as HTMLElement;
    const save = button(dialog, copy.book.save) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(save);
    expect(putBookMeta).not.toHaveBeenCalled();
  });

  it("opens with the saved details and saves every field", async () => {
    const putBookMeta = vi.fn(async () => ({ meta: { ...SAVED, title: "Moby-Dick II", author: "H. M." }, defaults: OWN }));
    const onBook = vi.fn();
    open(fake({ putBookMeta } as Partial<Api>), { onBook });
    const dialog = await details();
    expect(field(dialog, copy.book.narrator).value).toBe("Anna");
    const typed: [string, string][] = [
      [copy.book.title, "Moby-Dick II"], [copy.book.author, "H. M."], [copy.book.narrator, "Ann"], [copy.book.series, "Sea"],
      [copy.book.seriesPart, "2"], [copy.book.year, "1852"], [copy.book.genre, "Novel"], [copy.book.description, "Whale."],
    ];
    for (const [label, value] of typed) fireEvent.change(field(dialog, label), { target: { value } });
    fireEvent.click(button(dialog, copy.book.save)!);
    await waitFor(() => expect(putBookMeta).toHaveBeenCalledWith("b1", {
      title: "Moby-Dick II", author: "H. M.", narrator: "Ann", series: "Sea", series_part: "2", year: "1852", genre: "Novel",
      description: "Whale.",
    }));
    await waitFor(() => expect(onBook).toHaveBeenCalledWith({ ...BOOK, title: "Moby-Dick II", author: "H. M." }));
  });

  it("More details is folded; the narrator's placeholder says the voice's name is used", async () => {
    open(fake());
    const dialog = await details();
    const more = within(dialog).getByText(copy.book.moreDetails).closest("details")!;
    expect(more.open).toBe(false);
    expect(more.contains(field(dialog, copy.book.narrator))).toBe(true);
    expect(field(dialog, copy.book.narrator).placeholder).toBe(copy.book.narratorBlank);
  });

  it("a guest's Cover is folded; the owner's is open", async () => {
    const guest = open(fake());
    let dialog = await details();
    expect(within(dialog).getByText(copy.book.cover).closest("details")!.open).toBe(false);
    guest.unmount();
    open(fake(), { owner: true });
    dialog = await details();
    const owners = within(dialog).getByText(copy.book.cover).closest("details");
    expect(owners === null || owners.open).toBe(true);
  });

  it("choosing an image sends it at once and shows it", async () => {
    const putCover = vi.fn(async () => ({ cover: "custom" as const }));
    open(fake({ putCover } as Partial<Api>));
    const dialog = await details();
    const input = dialog.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input.accept).toBe("image/jpeg,image/png,image/webp");
    const image = new File(["x"], "c.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [image] } });
    await waitFor(() => expect(putCover).toHaveBeenCalledWith("b1", image));
    await waitFor(() => expect(dialog.querySelector("img")?.getAttribute("src")).toMatch(/^\/cover\/b1\?v=/));
  });

  it("Use the book's own shows only when the book has one, and No cover sends none", async () => {
    const putCover = vi.fn(async () => ({ cover: "none" as const }));
    const first = open(fake({ putCover } as Partial<Api>, { cover: "custom", has_cover: true }));
    const dialog = await details();
    await waitFor(() => expect(button(dialog, copy.book.coverBook)).toBeTruthy());
    fireEvent.click(button(dialog, copy.book.coverNone)!);
    await waitFor(() => expect(putCover).toHaveBeenCalledWith("b1", "none"));
    first.unmount();
    open(fake({}, { cover: "", has_cover: false }));
    const plain = await details();
    expect(button(plain, copy.book.coverBook)).toBeNull();
  });

  it("Reset sends reset and shows the book's own details", async () => {
    const putBookMeta = vi.fn(async () => ({ meta: OWN, defaults: OWN }));
    const onBook = vi.fn();
    open(fake({ putBookMeta } as Partial<Api>), { onBook });
    const dialog = await details();
    fireEvent.click(button(dialog, copy.book.reset)!);
    await waitFor(() => expect(putBookMeta).toHaveBeenCalledWith("b1", { reset: true }));
    await waitFor(() => expect(field(dialog, copy.book.title).value).toBe("Moby"));
    expect(field(dialog, copy.book.narrator).value).toBe("");
    expect(onBook).toHaveBeenCalledWith({ ...BOOK, title: "Moby", author: "Melville" });
  });

  it("the owner reads whose book a guest's book is, under More details; a guest doesn't", async () => {
    const owners = open(fake(), { owner: true });
    let dialog = await details();
    const whose = within(dialog).getByText(copy.book.belongsTo("Gina"));
    expect(whose.closest("details")?.textContent).toContain(copy.book.moreDetails);
    owners.unmount();
    open(fake());
    dialog = await details();
    expect(within(dialog).queryByText(copy.book.belongsTo("Gina"))).toBeNull();
  });

  it("a failed save keeps the dialog open and says why", async () => {
    const putBookMeta = vi.fn(async () => { throw new ApiFailure("title is longer than 300 characters", 400); });
    open(fake({ putBookMeta } as Partial<Api>));
    const dialog = await details();
    fireEvent.click(button(dialog, copy.book.save)!);
    expect(await within(dialog).findByRole("alert", { hidden: true })).toHaveProperty("textContent", "title is longer than 300 characters");
    expect(dialog.isConnected).toBe(true);
  });

  it("Save waits for a title, and says so", async () => {
    open(fake());
    const dialog = await details();
    fireEvent.change(field(dialog, copy.book.title), { target: { value: " " } });
    expect(within(dialog).getByText(copy.needs([copy.book.needTitle])).textContent).toBe("Add a title to continue.");
  });
});
