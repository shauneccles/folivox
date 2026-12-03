import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { copy } from "../copy";
import { COSY, GUEST, FREE, entry, problem, fake, make, button, enabled, S2 } from "./makeStep.testkit";

// Make it with a reader whose licence is due.

afterEach(() => { window.location.hash = ""; });

describe("MakeStep and a reader's licence", () => {
  it("a guest reads and accepts the licence from the check, which then runs again", async () => {
    let accepted = false;
    const terms = problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", "read_terms");
    const preflight = vi.fn(async () => ({ problems: accepted ? [] : [terms], estimate: FREE }));
    const acceptTerms = vi.fn(async () => { accepted = true; return { id: "fish-research", accepted: true, accepted_at: "2026-12-02T09:00:00Z" }; });
    const onTermsAccepted = vi.fn();
    make(fake({
      preflight, acceptTerms,
      terms: async () => ({ id: "fish-research", name: "Fish Audio Research License", version: "2026-03-07", sha256: "aa7d92",
        text: "LICENCE TEXT", notice: null, attribution: "Built with Fish Audio", page: "", accepted: false, accepted_at: null }),
    }), { me: { ...GUEST, engines: [COSY, S2] }, engine: "fish-s2", voice: "mine", onTermsAccepted });
    expect(await screen.findByText(terms.message)).toBeTruthy();
    expect(button(copy.make.render).disabled).toBe(true);
    fireEvent.click(button(copy.make.fixes.read_terms));
    expect(await screen.findByText("LICENCE TEXT")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: copy.terms.accept, hidden: true }));
    await waitFor(() => expect(onTermsAccepted).toHaveBeenCalled());
    expect(acceptTerms).toHaveBeenCalledWith("fish-research", "aa7d92");
    await enabled();
  });

  it("no licence to read on a reader without one: the fix is a plain note", async () => {
    const terms = problem("terms_needed", "Before your first book with this reader, read its terms and accept them.", "read_terms");
    make(fake({ preflight: async () => ({ problems: [terms], estimate: FREE }) }));
    expect(await screen.findByText(terms.message)).toBeTruthy();
    expect(screen.queryByRole("button", { name: copy.make.fixes.read_terms })).toBeNull();
  });

  it("a book made with Fish S2 Pro says Built with Fish Audio on its row and when it is done", async () => {
    const plan = (engine: string, voice: string) => ({ chapters: [1], engine, voice, options: {} });
    const s2 = entry({ state: "done", job_id: "j1", plan: plan("fish-s2", "mine") });
    const cosy = entry({ id: "e2", label: "Alice", book_id: "b2", state: "done", job_id: "j2", plan: plan("cosyvoice3", "bella") });
    make(fake({ jobs: async () => [s2, cosy] }), { me: { ...GUEST, engines: [COSY, S2] }, engine: "fish-s2", voice: "mine", chapters: [1] });
    const row = (await screen.findByText("Moby")).closest("li")!;
    expect(within(row).getByText("Built with Fish Audio")).toBeTruthy();
    expect(within(screen.getByText("Alice").closest("li")!).queryByText("Built with Fish Audio")).toBeNull();
    expect(await screen.findByText(copy.make.done)).toBeTruthy();
    expect(screen.getAllByText("Built with Fish Audio")).toHaveLength(1); // on the row only, never twice (review M18)
  });
});
