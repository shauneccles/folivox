import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { copy } from "../copy";
import { Failure, failureWords } from "./Failure";

const SHOT_06 = "The native runtime was requested but the native engine is not installed. Install it with folivox runtime install, or use --runtime pytorch.";

describe("Failure", () => {
  it("words the server's cause, one wording for everyone (review I5)", () => {
    expect(failureWords("native_missing")).toBe(copy.failure.causes.native_missing);
    expect(failureWords("out_of_memory")).toBe("The studio's computer ran out of memory. Try again later, or with fewer chapters.");
    expect(failureWords(undefined)).toBe(copy.failure.causes.failed); // an older server: the general line
  });

  it("the owner gets the cause's words, and the raw text only under Details", () => {
    const { container } = render(<Failure cause="native_missing" raw={SHOT_06} owner />);
    expect(screen.getByText(copy.failure.causes.native_missing!)).toBeTruthy();
    expect(screen.queryByText(SHOT_06)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.failure.details }));
    expect(screen.getByText(SHOT_06).className).toContain("font-mono");
    const red = [...container.querySelectorAll("*")].filter((el) => String(el.getAttribute("class")).includes("text-destructive"));
    expect(red.filter((el) => el.tagName.toLowerCase() !== "svg")).toEqual([]);
  });

  it("a guest reads the same words for the same cause, never the raw text or Details", () => {
    const raw = "Something went wrong making this audio. Try again, or ask the studio's owner.";
    render(<Failure cause="out_of_memory" raw={raw} owner={false} />);
    expect(screen.getByText(copy.failure.causes.out_of_memory!)).toBeTruthy();
    expect(screen.queryByText(raw)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
