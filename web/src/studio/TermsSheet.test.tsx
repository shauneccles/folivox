import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure, ApiProvider, type Api } from "../api/client";
import type { Terms } from "../api/types";
import { copy } from "../copy";
import { TermsSheet } from "./TermsSheet";

const TERMS: Terms = {
  id: "fish-research", name: "Fish Audio Research License", version: "2026-03-07", sha256: "aa7d92", readers: ["Fish S2 Pro"],
  text: "# FISH AUDIO RESEARCH LICENSE AGREEMENT\n\nThis Agreement is intended to allow research and non-commercial uses.",
  notice: "This model is licensed under the Fish Audio Research License, Copyright © 39 AI, INC. All Rights Reserved.",
  attribution: "Built with Fish Audio", page: "https://huggingface.co/fishaudio/s2-pro/blob/main/LICENSE.md",
  accepted: false, accepted_at: null,
};

function sheet(api: Partial<Api>, licenceId = "fish-research") {
  const onAccepted = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <ApiProvider api={api as Api}>
      <TermsSheet licenceId={licenceId} reader="Fish S2 Pro" attribution="Built with Fish Audio" open onOpenChange={onOpenChange} onAccepted={onAccepted} />
    </ApiProvider>,
  );
  return { onAccepted, onOpenChange };
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name, hidden: true }));

describe("TermsSheet", () => {
  it("shows the owner's notice, the short version, the full text with its notice, and Built with Fish Audio", async () => {
    sheet({ terms: async () => TERMS });
    expect(await screen.findByText(/This Agreement is intended to allow/)).toBeTruthy();
    expect(screen.getByText(copy.terms.heading("Fish S2 Pro"))).toBeTruthy();
    expect(screen.getByText(copy.terms.notice)).toBeTruthy();
    expect(screen.getByText("Books made with this reader are for personal, non-commercial use.")).toBeTruthy();
    for (const p of copy.terms.points["fish-research"]!) expect(screen.getByText(p)).toBeTruthy();
    expect(screen.getByText(TERMS.notice!)).toBeTruthy();
    expect(screen.getByText("Built with Fish Audio")).toBeTruthy();
  });

  it("Drama 3 shows its own licence's short version", async () => {
    sheet({ terms: async () => ({ ...TERMS, id: "fish-community", readers: ["Fish Drama 3"] }) }, "fish-community");
    for (const p of copy.terms.points["fish-community"]!) expect(await screen.findByText(p)).toBeTruthy();
    expect(screen.getByText(copy.terms.notice)).toBeTruthy();
  });

  it("I accept sends the hash of the text shown, then hands back", async () => {
    const acceptTerms = vi.fn(async () => ({ id: "fish-research", accepted: true, accepted_at: "2026-12-02T09:00:00Z" }));
    const { onAccepted } = sheet({ terms: async () => TERMS, acceptTerms });
    await screen.findByText(/This Agreement is intended to allow/);
    press(copy.terms.accept);
    await waitFor(() => expect(onAccepted).toHaveBeenCalled());
    expect(acceptTerms).toHaveBeenCalledWith("fish-research", "aa7d92");
  });

  it("I accept waits for the text; a text that can't be fetched says so, and Try again asks again", async () => {
    const terms = vi.fn().mockRejectedValueOnce(new ApiFailure("The terms can't be shown right now.", 503)).mockResolvedValue(TERMS);
    sheet({ terms });
    expect(await screen.findByText(copy.terms.failed)).toBeTruthy();
    expect((screen.getByRole("button", { name: copy.terms.accept, hidden: true }) as HTMLButtonElement).disabled).toBe(true);
    press(copy.terms.tryAgain);
    expect(await screen.findByText(/This Agreement is intended to allow/)).toBeTruthy();
    expect(terms).toHaveBeenCalledTimes(2);
  });

  it("a licence changed since it was shown is shown again", async () => {
    const terms = vi.fn(async () => TERMS);
    const acceptTerms = vi.fn(async () => { throw new ApiFailure("These terms have changed. Read them again.", 409); });
    const { onAccepted } = sheet({ terms, acceptTerms });
    await screen.findByText(/This Agreement is intended to allow/);
    press(copy.terms.accept);
    expect(await screen.findByText("These terms have changed. Read them again.")).toBeTruthy();
    await waitFor(() => expect(terms).toHaveBeenCalledTimes(2));
    expect(onAccepted).not.toHaveBeenCalled();
  });

  it("Not now closes it; at most three controls in a row", async () => {
    const { onOpenChange } = sheet({ terms: async () => TERMS });
    await screen.findByText(/This Agreement is intended to allow/);
    const row = screen.getByRole("button", { name: copy.terms.notNow, hidden: true }).parentElement!;
    expect(row.querySelectorAll("button, a, summary").length).toBeLessThanOrEqual(3);
    press(copy.terms.notNow);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
