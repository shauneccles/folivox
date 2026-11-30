import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { copy } from "../copy";
import { Failure, plainFailure } from "./Failure";

const SHOT_06 = "The native runtime was requested but the native engine is not installed. Install it with folivox runtime install, or use --runtime pytorch.";

describe("Failure", () => {
  it("plain words for the known causes", () => {
    expect(plainFailure(SHOT_06)).toBe(copy.failure.nativeMissing);
    expect(plainFailure("CUDA out of memory. Tried to allocate 2.00 GiB")).toBe(copy.failure.outOfMemory);
    expect(plainFailure("HTTP 401 Unauthorized")).toBe(copy.failure.noKey);
    expect(plainFailure("429 Too Many Requests")).toBe(copy.failure.busy);
    expect(plainFailure("boom")).toBe(copy.failure.unknown);
  });

  it("a bad key is read from an HTTP status, not from any 401 or 403 in the text", () => {
    for (const raw of ["HTTP 401 Unauthorized", "Error code: 401 - invalid api key", "status 403", "HTTP/1.1 403", "status code 401"]) {
      expect(plainFailure(raw)).toBe(copy.failure.noKey);
    }
    for (const raw of ["Syntax error on line 401", "Wrote 403 chunks before the disk filled"]) {
      expect(plainFailure(raw)).toBe(copy.failure.unknown);
    }
  });

  it("the owner gets the raw text only under Details", () => {
    const { container } = render(<Failure raw={SHOT_06} owner />);
    expect(screen.getByText(copy.failure.nativeMissing)).toBeTruthy();
    expect(screen.queryByText(SHOT_06)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.failure.details }));
    expect(screen.getByText(SHOT_06).className).toContain("font-mono");
    const red = [...container.querySelectorAll("*")].filter((el) => String(el.getAttribute("class")).includes("text-destructive"));
    expect(red.filter((el) => el.tagName.toLowerCase() !== "svg")).toEqual([]);
  });

  it("a guest gets a plain known cause, out of memory first, and never the raw text or Details", () => {
    for (const raw of ["CUDA out of memory. Tried to allocate 2.00 GiB", "The studio's computer ran out of memory. Try again later, or with fewer chapters."]) {
      const { unmount } = render(<Failure raw={raw} owner={false} />);
      expect(screen.getByText(copy.failure.guestOom)).toBeTruthy();
      expect(screen.queryByText(raw === copy.failure.guestOom ? "never" : raw)).toBeNull();
      expect(screen.queryByRole("button")).toBeNull();
      unmount();
    }
  });

  it("a guest reads the server's words as they are, with no Details", () => {
    const raw = "Something went wrong making this audio. Try again, or ask the studio's owner.";
    render(<Failure raw={raw} owner={false} />);
    expect(screen.getByText(raw)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
