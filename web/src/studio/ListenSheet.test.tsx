import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, Blocked, type Api } from "../api/client";
import type { Entry, Place, Places } from "../api/types";
import { copy } from "../copy";
import { ListenSheet } from "./ListenSheet";

const ENTRY: Entry = {
  id: "e1", pid: "g1", kind: "render", label: "The Odyssey · Book I", book_id: "b1", created: 0, state: "done", job_id: "j1",
  error: null, person: { id: "g1", name: "Gina" }, job: null, position: null, status: null, kept: null, listen: 2,
  plan: { chapters: [1], engine: "cosyvoice3", voice: "bella", options: {} },
};
const NAME: Place = {
  kind: "name", key: "aaaaaaaaaaaaaaaa", chapter: 1, minute: 4, before: "Then ", word: "Telemachus",
  after: " rose from his seat and spoke to the suitors.", say: "tel-em-a-kus", heard: null, book_word: null, tries: 1,
  gone: false, parts: 14, stored: "tel-em-a-kus", stored_plain: "tel-em-a-kus", from: "yours",
};
const WORD: Place = {
  kind: "word", key: "bbbbbbbbbbbbbbbb", chapter: 1, minute: 11, before: "The house stood on the ", word: "hill",
  after: " above the harbour.", say: "", heard: "hall", book_word: "hill", tries: 3, gone: false,
};

function fake(places: Place[] = [NAME, WORD], details: string[] | null = null) {
  const spies = {
    listen: vi.fn(async (): Promise<Places> => ({ places, owner_details: details })),
    listenAudio: vi.fn((e: string, k: string) => `/api/v2/jobs/${e}/listen/${k}/audio`),
    soundsRight: vi.fn(async () => undefined),
    retake: vi.fn(async () => ({ ...ENTRY, id: "e2", state: "waiting" as const, remake_of: "e1" })),
    putWord: vi.fn(async (_b: string, word: string, say: string) => ({ word, say, count: 14, from: "yours" as const, heard: true, warnings: [], remake: null })),
    clip: vi.fn(), clipState: vi.fn(), cancelClip: vi.fn(),
  };
  return spies as unknown as Api & typeof spies;
}

async function sheet(api: Api, word?: string) {
  const onOpenChange = vi.fn();
  render(<ApiProvider api={api}><ListenSheet entry={ENTRY} word={word} open onOpenChange={onOpenChange} pollMs={10} /></ApiProvider>);
  const dialog = await screen.findByRole("dialog", { hidden: true });
  await within(dialog).findByText(/Chapter 1 ·/);
  return { dialog, onOpenChange };
}
const q = (el: HTMLElement) => ({
  button: (name: string | RegExp) => within(el).getByRole("button", { name, hidden: true }),
  maybe: (name: string | RegExp) => within(el).queryByRole("button", { name, hidden: true }),
});

describe("ListenSheet", () => {
  it("stepping moves to the next place and puts the focus on where it is", async () => {
    const { dialog } = await sheet(fake());
    expect(within(dialog).getByText("Place 1 of 2")).toBeTruthy();
    expect(within(dialog).getByText(copy.listen.where(1, 4))).toBeTruthy();
    fireEvent.click(q(dialog).button(copy.listen.next));
    const where = within(dialog).getByText(copy.listen.where(1, 11));
    expect(where.tabIndex).toBe(-1); // the focus target of a step (jsdom keeps focus out of a closed <dialog>)
    expect(within(dialog).getByText("Place 2 of 2")).toBeTruthy();
    fireEvent.keyDown(where, { key: "ArrowLeft", altKey: true });
    expect(within(dialog).getByText(copy.listen.where(1, 4))).toBeTruthy();
    expect((q(dialog).button(copy.listen.previous) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a name place shows the say box and its parts count", async () => {
    const api = fake();
    const { dialog } = await sheet(api);
    const group = within(dialog).getByRole("group", { name: copy.listen.group(1, "Telemachus"), hidden: true });
    expect(within(group).getByText("Telemachus", { selector: "mark" })).toBeTruthy();
    expect(within(group).getByText(copy.listen.marked("Telemachus"))).toBeTruthy();
    expect(within(group).getByRole("note", { hidden: true }).textContent).toBe(copy.listen.name("Telemachus", "tel-em-a-kus").replace(/\*\*/g, ""));
    expect(within(group).getByText(copy.listen.sayAnother)).toBeTruthy();
    const box = within(group).getByRole("textbox", { hidden: true }) as HTMLInputElement;
    expect(box.value).toBe("tel-em-a-kus");
    fireEvent.change(box, { target: { value: "tel-em-uh-kus" } });
    fireEvent.blur(box);
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Telemachus", "tel-em-uh-kus", "yours"));
    expect(await within(group).findByText(copy.listen.parts("Telemachus", 14))).toBeTruthy();
    expect(q(group).maybe(copy.listen.again)).toBeNull(); // a name is fixed by saying it another way
  });

  it("a word place shows what was heard and Make this part again", async () => {
    const api = fake([WORD]);
    const { dialog } = await sheet(api);
    expect(within(dialog).getByRole("note", { hidden: true }).textContent).toBe(copy.listen.word("hall", "hill", 3).replace(/\*\*/g, ""));
    expect(within(dialog).queryByRole("textbox", { hidden: true })).toBeNull();
    fireEvent.click(q(dialog).button(copy.listen.again));
    await waitFor(() => expect(api.retake).toHaveBeenCalledWith("e1", [WORD.key]));
    expect(await within(dialog).findByText(copy.listen.againQueued)).toBeTruthy();
  });

  it("Details only for the owner", async () => {
    const { dialog } = await sheet(fake([WORD]));
    expect(within(dialog).queryByText(copy.listen.details)).toBeNull();
    cleanup();
    const { dialog: owner } = await sheet(fake([WORD], ["heard: “hall” · word check, threshold 0.08 · 3 takes, best kept"]));
    expect(within(owner).getByText(copy.listen.details)).toBeTruthy();
    expect(within(owner).getByText(/word check, threshold/)).toBeTruthy();
  });

  it("sounds right on the last place shows Nothing left to listen to", async () => {
    const api = fake([WORD]);
    const { dialog, onOpenChange } = await sheet(api);
    fireEvent.click(q(dialog).button(copy.listen.soundsRight));
    await waitFor(() => expect(api.soundsRight).toHaveBeenCalledWith("e1", WORD.key, "hill"));
    expect(await within(dialog).findByText(copy.listen.done, { selector: "p.font-semibold" })).toBeTruthy();
    expect(within(dialog).getByText(copy.listen.doneShare)).toBeTruthy();
    fireEvent.click(q(dialog).button(copy.listen.doneButton));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("a gone part says its sound is no longer kept", async () => {
    const api = fake([{ ...NAME, gone: true }]);
    const { dialog } = await sheet(api);
    expect(within(dialog).getByText(copy.listen.gone)).toBeTruthy();
    expect(q(dialog).maybe(copy.listen.hear)).toBeNull();
    fireEvent.click(q(dialog).button(copy.listen.again));
    await waitFor(() => expect(api.retake).toHaveBeenCalledWith("e1", [NAME.key]));
  });

  it("nothing plays before a click, then the part's own take", async () => {
    const api = fake();
    const { dialog } = await sheet(api);
    expect(dialog.querySelector("audio")).toBeNull();
    fireEvent.click(q(dialog).button(copy.listen.hear));
    await waitFor(() => expect(dialog.querySelector("audio")?.getAttribute("src")).toBe(`/api/v2/jobs/e1/listen/${NAME.key}/audio`));
    expect(api.clip).not.toHaveBeenCalled();
  });

  it("keeps only one word's places when opened from Words to check", async () => {
    const { dialog } = await sheet(fake(), "hill");
    expect(within(dialog).queryByText("Place 1 of 2")).toBeNull();
    expect(within(dialog).getByText("hill", { selector: "mark" })).toBeTruthy();
  });

  it("a load failure says so and tries again", async () => {
    const api = fake();
    api.listen.mockRejectedValueOnce(new Error("down"));
    render(<ApiProvider api={api}><ListenSheet entry={ENTRY} open onOpenChange={() => {}} /></ApiProvider>);
    const dialog = await screen.findByRole("dialog", { hidden: true });
    fireEvent.click(await within(dialog).findByRole("button", { name: copy.listen.tryAgain, hidden: true }));
    expect(await within(dialog).findByText(copy.listen.where(1, 4))).toBeTruthy();
  });

  it("the box starts from the saved entry and saves to the list it came from, phonemes kept until edited", async () => {
    const api = fake([{ ...NAME, say: "tel-em-a-kus", stored: "/T EH0 L EH1 M AH0 K AH0 S/ | tel-em-a-kus", stored_plain: "tel-em-a-kus", from: "book" }]);
    const { dialog } = await sheet(api);
    expect(within(dialog).getByRole("note", { hidden: true }).textContent).toBe(copy.listen.name("Telemachus", "tel-em-a-kus").replace(/\*\*/g, ""));
    const box = within(dialog).getByRole("textbox", { hidden: true }) as HTMLInputElement;
    expect(box.value).toBe("/T EH0 L EH1 M AH0 K AH0 S/ | tel-em-a-kus");
    fireEvent.blur(box);
    await new Promise((r) => setTimeout(r, 20));
    expect(api.putWord).not.toHaveBeenCalled(); // left as it was: the phonemes stay
    fireEvent.change(box, { target: { value: "tel-em-uh-kus" } });
    fireEvent.blur(box);
    await waitFor(() => expect(api.putWord).toHaveBeenCalledWith("b1", "Telemachus", "tel-em-uh-kus", "book"));
  });

  it("a flagged name with nothing saved says so plainly, with an empty box", async () => {
    const { dialog } = await sheet(fake([{ ...NAME, say: "Telemachus", stored: "", stored_plain: null, from: null }]));
    expect(within(dialog).getByRole("note", { hidden: true }).textContent).toBe(copy.listen.nameAsWritten("Telemachus").replace(/\*\*/g, ""));
    expect((within(dialog).getByRole("textbox", { hidden: true }) as HTMLInputElement).value).toBe("");
  });

  it("a paid reader's part made again shows its price and asks first", async () => {
    const api = fake([WORD]);
    api.retake.mockRejectedValueOnce(new Blocked([{ code: "confirm_cost", message: "x", blocking: true, fix: null }], { usd: 0.004, engine: "elevenlabs" }));
    const { dialog } = await sheet(api);
    fireEvent.click(q(dialog).button(copy.listen.again));
    // the server sends the engine's id, and a guest's sentence names no model (review I1)
    expect(await within(dialog).findByText("Making this part again costs about $0.01 with this reader, from your allowance.")).toBeTruthy();
    expect(dialog.textContent).not.toMatch(/ElevenLabs|elevenlabs|— paid/);
    fireEvent.click(q(dialog).button(copy.listen.againConfirm(0.004)));
    await waitFor(() => expect(api.retake).toHaveBeenLastCalledWith("e1", [WORD.key], true));
    expect(await within(dialog).findByText(copy.listen.againQueued)).toBeTruthy();
  });

  it("a paid reader whose price can't be known still asks", async () => {
    const api = fake([WORD]);
    api.retake.mockRejectedValueOnce(new Blocked([{ code: "confirm_cost", message: "x", blocking: true, fix: null }], { usd: null, engine: "elevenlabs" }));
    const { dialog } = await sheet(api);
    fireEvent.click(q(dialog).button(copy.listen.again));
    expect(await within(dialog).findByText(copy.listen.againPaidUnknown("this reader"))).toBeTruthy();
    expect(q(dialog).button(copy.listen.againConfirm(null))).toBeTruthy();
    fireEvent.click(q(dialog).button(copy.listen.notNow));
    expect(within(dialog).queryByText(copy.listen.againPaidUnknown("this reader"))).toBeNull();
  });

  it("a part made again while a re-make runs says it waits for it", async () => {
    const api = fake([WORD]);
    api.retake.mockResolvedValueOnce({ ...ENTRY, after_remake: true } as never);
    const { dialog } = await sheet(api);
    fireEvent.click(q(dialog).button(copy.listen.again));
    expect(await within(dialog).findByText(copy.listen.againAfter)).toBeTruthy();
  });
});
