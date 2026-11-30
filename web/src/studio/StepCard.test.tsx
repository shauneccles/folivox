import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { StepCard, type StepState } from "./StepCard";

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
