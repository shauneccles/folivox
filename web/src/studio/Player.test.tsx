import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import type { Entry } from "../api/types";
import { copy } from "../copy";
import { Player } from "./Player";

const failed: Entry = {
  id: "p1", pid: "g1", kind: "preview", label: "Moby", book_id: "b1", created: 0, state: "error", job_id: null,
  error: "HTTP 429 Too Many Requests from api.example", cause: "busy", person: { id: "g1", name: "Gina" }, job: null,
  position: null, status: null, kept: null,
};

describe("Player", () => {
  it("a failed preview says its cause as the rows do, never raw and red (review M15)", () => {
    const { container } = render(<ApiProvider api={{} as Api}><Player made={{ entryId: "p1", voiceName: "Bella", engineLabel: "Most natural" }} entry={failed} /></ApiProvider>);
    expect(screen.getByText(copy.failure.causes.busy!)).toBeTruthy();
    expect(container.textContent).not.toContain("api.example");
    expect(container.querySelector(".text-destructive")).toBeNull();
  });
});
