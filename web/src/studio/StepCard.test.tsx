import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { copy } from "../copy";
import { StepCard, type StepId, type StepState } from "./StepCard";

const SUMMARY = "The Lighthouse Apprentice · 4 chapters · English";

function card(state: StepState, summary = SUMMARY, onOpen = () => {}) {
  return render(
    <StepCard id="book" n={1} title="Your book" state={state} summary={summary} onOpen={onOpen}>
      <button type="button">Inside</button>
    </StepCard>,
  );
}

describe("StepCard", () => {
  it("waiting, its action sits outside the inert part and can be reached; open, it is not shown", async () => {
    const view = render(
      <StepCard id="voice" n={2} title="Voice" state="waiting" summary="Choose a book first." onOpen={() => {}} waitingAction={<button type="button">Act</button>}>
        <button type="button">Inside</button>
      </StepCard>,
    );
    expect(screen.getByRole("button", { name: "Act" }).closest("[inert]")).toBeNull();
    view.rerender(
      <StepCard id="voice" n={2} title="Voice" state="open" summary="s" onOpen={() => {}} waitingAction={<button type="button">Act</button>}>
        <button type="button">Inside</button>
      </StepCard>,
    );
    expect(screen.queryByRole("button", { name: "Act" })).toBeNull();
  });

  it("folded, it is one button naming the step and its summary; what it holds can't be tabbed to; a click opens it", async () => {
    const onOpen = vi.fn();
    card("folded", SUMMARY, onOpen);
    const summary = screen.getByRole("button", { name: `Your book: ${SUMMARY}. Change` });
    const inside = screen.getByRole("button", { name: "Inside" });
    const user = userEvent.setup();
    for (let i = 0; i < 4; i++) {
      await user.tab();
      expect(document.activeElement).not.toBe(inside);
    }
    await user.click(summary);
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("region", { name: "Your book" })).toBeTruthy(); // the step's title, not the button's words
  });

  it("a long summary is cut to one line on screen, and the button's name keeps all of it", () => {
    const long = "x".repeat(300);
    card("folded", long);
    expect(screen.getByText(long).classList.contains("truncate")).toBe(true);
    expect(screen.getByRole("button", { name: `Your book: ${long}. Change` })).toBeTruthy();
  });

  it("a folded Make it says Next", () => {
    render(
      <StepCard id="make" n={3} title="Make it" state="folded" summary="2 chapters" onOpen={() => {}}>
        <button type="button">Inside</button>
      </StepCard>,
    );
    const next = screen.getByRole("button", { name: copy.step.onward("Make it", "2 chapters") });
    expect(next.textContent).toContain(copy.step.next);
    expect(next.textContent).not.toContain(copy.step.change);
    expect(copy.step.onward("Make it", "2 chapters")).toBe("Make it: 2 chapters. Next");
  });

  it("a folded Voice summary may take two lines on a phone; the others stay on one", () => {
    const fold = (id: StepId, summary: string) => render(
      <StepCard id={id} n={2} title={id} state="folded" summary={summary} onOpen={() => {}}>
        <span />
      </StepCard>,
    );
    fold("voice", "a voice summary");
    expect(screen.getByText("a voice summary").className).toContain("line-clamp-2");
    fold("book", "a book summary");
    const book = screen.getByText("a book summary").className;
    expect(book).toContain("truncate");
    expect(book).not.toContain("line-clamp-2");
  });

  it("open, it shows its heading and what it holds, with no summary button", () => {
    card("open");
    expect(screen.getByRole("heading", { name: "Your book" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Inside" }).closest("[inert]")).toBeNull();
    expect(screen.queryByRole("button", { name: /Change$/ })).toBeNull();
  });

  it("waiting, it is a quiet heading with its line and no button", () => {
    card("waiting", "Choose a book first.");
    expect(screen.getByRole("heading", { name: "Your book" })).toBeTruthy();
    expect(screen.getByText("Choose a book first.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Change$/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Inside" }).closest("[inert]")).not.toBeNull();
  });
});
