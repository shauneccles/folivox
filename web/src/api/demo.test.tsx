import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import { copy } from "../copy";
import { ApiProvider } from "./client";
import { demoApi } from "./demo";

describe("the demo api", () => {
  it("opens a book, picks a voice and makes a preview, all in the page", async () => {
    render(<ApiProvider api={demoApi()}><App /></ApiProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "The Odyssey" }));
    await waitFor(() => expect(screen.getByRole("radio", { name: /Ada/ }).getAttribute("aria-checked")).toBe("true"), { timeout: 3000 });
    fireEvent.click(await screen.findByRole("button", { name: /^Make it: / }));
    const preview = await screen.findByRole("button", { name: copy.make.preview }) as HTMLButtonElement;
    await waitFor(() => expect(preview.disabled).toBe(false), { timeout: 3000 });
    fireEvent.click(preview);
    expect(await screen.findByRole("region", { name: copy.make.previewHeading })).toBeTruthy();
  });

  it("refuses a paid plan until its cost is agreed, in the preflight's shape", async () => {
    const api = demoApi();
    const plan = { book_id: "odyssey", chapters: [1], engine: "openai", voice: "alloy" };
    const { problems } = await api.preflight(plan);
    expect(problems.map((p) => p.fix)).toContain("confirm_cost");
    await expect(api.submitJob(plan)).rejects.toMatchObject({ name: "Blocked" });
    await expect(api.submitJob({ ...plan, confirm_cost: true })).resolves.toMatchObject({ state: "waiting", label: "The Odyssey" });
  });
});
