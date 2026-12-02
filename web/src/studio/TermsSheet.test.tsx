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
  it("says once what books are for, then the short version, the full text with its notice, and Built with Fish Audio", async () => {
    sheet({ terms: async () => TERMS });
    expect(await screen.findByText(/This Agreement is intended to allow/)).toBeTruthy();
    expect(screen.getByText(copy.terms.heading("Fish S2 Pro"))).toBeTruthy();
    expect(screen.getByText(copy.terms.check)).toBeTruthy();
    // S2's licence is non-commercial: the studio says so, once
    expect(screen.getAllByText("Books made with this reader are for personal, non-commercial use.")).toHaveLength(1);
    expect(document.body.textContent!.match(/personal/g)).toHaveLength(1);
    for (const p of copy.terms.points["fish-research"]!) expect(screen.getByText(p)).toBeTruthy();
    expect(screen.getByText(TERMS.notice!)).toBeTruthy();
    expect(screen.getByText("Built with Fish Audio")).toBeTruthy();
  });

  it("Drama 3 shows its own licence's short version, and never calls that licence non-commercial", async () => {
    sheet({ terms: async () => ({ ...TERMS, id: "fish-community", readers: ["Fish Drama 3"], text: "# FISH AUDIO COMMUNITY LICENSE AGREEMENT",
      notice: "These Fish Audio Materials are licensed under the Fish Audio Community License, Version 1.0." }) }, "fish-community");
    for (const p of copy.terms.points["fish-community"]!) expect(await screen.findByText(p)).toBeTruthy();
    expect(screen.getByText("Books made with this reader are for personal use.")).toBeTruthy();
    expect(screen.getByText("Please check you're keeping to this reader's licence.")).toBeTruthy();
    expect(screen.getByText(/sexual content/)).toBeTruthy(); // the licence's IV(b)(iii)
    expect(document.body.textContent).not.toMatch(/non-commercial/);
  });

  it("the full licence reads as formatted text, not Markdown", async () => {
    const text = "# FISH AUDIO RESEARCH LICENSE AGREEMENT\n\n**Last Updated: March 7, 2026**\n\n## I. INTRODUCTION\n\n"
      + "This Agreement is intended to allow\nresearch uses.\n\n- **Website:** [https://fish.audio](https://fish.audio)\n"
      + "- **Email:** business@fish.audio\n\n[a trap](javascript:alert(1))";
    sheet({ terms: async () => ({ ...TERMS, text }) });
    const region = await screen.findByRole("region", { name: TERMS.name, hidden: true });
    expect(region.querySelector("h3")!.textContent).toBe("FISH AUDIO RESEARCH LICENSE AGREEMENT");
    expect(region.querySelector("h4")!.textContent).toBe("I. INTRODUCTION");
    expect(region.querySelector("strong")!.textContent).toBe("Last Updated: March 7, 2026");
    expect(region.textContent).toContain("This Agreement is intended to allow research uses.");
    expect(region.querySelectorAll("li")).toHaveLength(2);
    expect(region.querySelector("a")!.getAttribute("href")).toBe("https://fish.audio");
    expect(region.querySelectorAll("a")).toHaveLength(1); // a javascript: link stays text
    expect(region.textContent).not.toMatch(/[#*]|\]\(/);
  });

  it("I accept sends back the licence's pinned hash the server gave with the text, then hands back", async () => {
    const acceptTerms = vi.fn(async () => ({ id: "fish-research", accepted: true, accepted_at: "2026-12-02T09:00:00Z" }));
    const { onAccepted } = sheet({ terms: async () => TERMS, acceptTerms });
    await screen.findByText(/This Agreement is intended to allow/);
    press(copy.terms.accept);
    await waitFor(() => expect(onAccepted).toHaveBeenCalled());
    expect(acceptTerms).toHaveBeenCalledWith("fish-research", "aa7d92");
  });

  it("I accept waits for the text; a text that can't be fetched says why, and Try again asks again", async () => {
    const said = "The terms can't be shown right now. Ask the studio's owner.";
    const terms = vi.fn().mockRejectedValueOnce(new ApiFailure(said, 503)).mockResolvedValue(TERMS);
    sheet({ terms });
    expect(await screen.findByText(said)).toBeTruthy();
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
