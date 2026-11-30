import { fireEvent, render as plainRender, screen } from "@testing-library/react";
import { createColorScheme, createLocalStorage } from "@ui-sdk/core";
import { Preferences } from "@ui-sdk/react/preferences";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { copy } from "../copy";
import type { Me } from "../api/types";
import { Header } from "./Header";
import { colorScheme } from "./scheme";

const GUEST: Me = {
  id: "g1", name: "Gina", role: "guest", engines: [], default_engine: "cosyvoice3", default_voice: "anna",
  may_design: false, can_describe: false, deliver_abs: false, allowance: { usd: 5, period: "once", left: 5 },
};
const OWNER: Me = { ...GUEST, id: "o1", name: "Olly", role: "owner" };

function systemPrefers(dark: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: dark && query.includes("dark"), media: query,
    addEventListener: () => {}, removeEventListener: () => {},
  }));
}

// Preferences is what puts the scheme on <html>, as main.tsx does
const render = (ui: ReactElement) => plainRender(<Preferences preferences={[colorScheme]}>{ui}</Preferences>);

beforeEach(() => {
  systemPrefers(false);
  colorScheme.set("system");
  localStorage.clear();
});
afterEach(() => vi.unstubAllGlobals());

describe("Header", () => {
  it("the toggle switches to the opposite scheme and says so", () => {
    render(<Header me={GUEST} />);
    fireEvent.click(screen.getByRole("button", { name: copy.scheme.toDark }));
    expect(document.documentElement.getAttribute("data-color-scheme")).toBe("dark");
    expect(screen.getByRole("button", { name: copy.scheme.toLight })).toBeTruthy();
  });

  it("starts from the device's scheme while nothing is chosen", () => {
    systemPrefers(true);
    render(<Header me={GUEST} />);
    expect(screen.getByRole("button", { name: copy.scheme.toLight })).toBeTruthy();
  });

  it("the choice is remembered", () => {
    const { unmount } = render(<Header me={GUEST} />);
    fireEvent.click(screen.getByRole("button", { name: copy.scheme.toDark }));
    expect(colorScheme.get().value).toBe("dark");
    const reloaded = createColorScheme({ global: true, storage: createLocalStorage("folivox.color-scheme") });
    expect(reloaded.get().value).toBe("dark");
    unmount();
    render(<Header me={GUEST} />);
    expect(screen.getByRole("button", { name: copy.scheme.toLight })).toBeTruthy();
  });

  it("the owner's name opens the menu", async () => {
    render(<Header me={OWNER} />);
    fireEvent.click(screen.getByRole("button", { name: OWNER.name }));
    for (const name of [copy.menu.people, copy.menu.queue, copy.menu.classic]) {
      expect(await screen.findByRole("menuitem", { name, hidden: true })).toBeTruthy();
    }
  });

  it("a guest's header has the name and the toggle only", () => {
    render(<Header me={GUEST} />);
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.getByText(GUEST.name)).toBeTruthy();
  });

  it("the tagline shows on the studio page only", () => {
    const { rerender } = render(<Header me={GUEST} />);
    expect(screen.getByText(copy.tagline)).toBeTruthy();
    rerender(<Header me={OWNER} brand />);
    expect(screen.queryByText(copy.tagline)).toBeNull();
  });
});
