import { fireEvent, render as plainRender, screen, waitFor } from "@testing-library/react";
import { Preferences } from "@ui-sdk/react/preferences";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { copy } from "../copy";
import { Header } from "./Header";
import { colorScheme } from "./scheme";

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
  it("the menu lists Appearance, then Classic studio", async () => {
    render(<Header />);
    fireEvent.click(screen.getByRole("button", { name: copy.menu.label }));
    const last = await screen.findByRole("menuitemradio", { name: copy.scheme.dark, hidden: true });
    for (const name of [copy.scheme.system, copy.scheme.light]) {
      expect(await screen.findByRole("menuitemradio", { name, hidden: true })).toBeTruthy();
    }
    const classic = screen.getByRole("menuitem", { name: copy.menu.classic, hidden: true });
    expect(last.compareDocumentPosition(classic) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(copy.menu.appearance)).toBeTruthy();
  });

  it("System, Light or Dark is chosen in the menu, and remembered", async () => {
    render(<Header />);
    fireEvent.click(screen.getByRole("button", { name: copy.menu.label }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: copy.scheme.dark, hidden: true }));
    await waitFor(() => expect(document.documentElement.getAttribute("data-color-scheme")).toBe("dark"));
    expect(screen.getByRole("menuitemradio", { name: copy.scheme.dark, hidden: true }).getAttribute("aria-checked")).toBe("true");
    expect(localStorage.getItem("folivox.color-scheme")).toContain("dark");
    fireEvent.click(screen.getByRole("menuitemradio", { name: copy.scheme.system, hidden: true }));
    await waitFor(() => expect(colorScheme.get().value).toBe("system"));
    expect(screen.getByRole("menuitemradio", { name: copy.scheme.system, hidden: true }).getAttribute("aria-checked")).toBe("true");
  });

  it("the wordmark is the page's heading, with the tagline under it", () => {
    render(<Header />);
    expect(screen.getByRole("heading", { level: 1, name: copy.title })).toBeTruthy();
    expect(screen.getByText(copy.tagline)).toBeTruthy();
  });
});
