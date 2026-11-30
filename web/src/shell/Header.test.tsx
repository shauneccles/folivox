import { fireEvent, render as plainRender, screen, waitFor } from "@testing-library/react";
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

  it("the owner's menu lists Studio, People and Queue with the current page checked, then Appearance, then Classic studio", async () => {
    render(<Header me={OWNER} page="people" />);
    fireEvent.click(screen.getByRole("button", { name: OWNER.name }));
    const checked = async (name: string) => (await screen.findByRole("menuitemradio", { name, hidden: true })).getAttribute("aria-checked");
    expect(await checked(copy.menu.people)).toBe("true");
    expect(await checked(copy.menu.studio)).toBe("false");
    expect(await checked(copy.menu.queue)).toBe("false");
    const last = await screen.findByRole("menuitemradio", { name: copy.scheme.dark, hidden: true });
    for (const name of [copy.scheme.system, copy.scheme.light]) {
      expect(await screen.findByRole("menuitemradio", { name, hidden: true })).toBeTruthy();
    }
    const classic = screen.getByRole("menuitem", { name: copy.menu.classic, hidden: true });
    expect(last.compareDocumentPosition(classic) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(copy.menu.appearance)).toBeTruthy();
  });

  it("the owner chooses System, Light or Dark in the menu, and has no toggle", async () => {
    render(<Header me={OWNER} page="studio" />);
    expect(screen.queryByRole("button", { name: copy.scheme.toDark })).toBeNull();
    expect(screen.queryByRole("button", { name: copy.scheme.toLight })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: OWNER.name }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: copy.scheme.dark, hidden: true }));
    await waitFor(() => expect(document.documentElement.getAttribute("data-color-scheme")).toBe("dark"));
    expect(screen.getByRole("menuitemradio", { name: copy.scheme.dark, hidden: true }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("menuitemradio", { name: copy.scheme.system, hidden: true }));
    await waitFor(() => expect(colorScheme.get().value).toBe("system"));
    expect(screen.getByRole("menuitemradio", { name: copy.scheme.system, hidden: true }).getAttribute("aria-checked")).toBe("true");
  });

  it("a guest's header has the name and the toggle only", () => {
    render(<Header me={GUEST} />);
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.getByText(GUEST.name)).toBeTruthy();
  });

  it("the tagline shows on the studio page only", () => {
    const { rerender } = render(<Header me={GUEST} />);
    expect(screen.getByText(copy.tagline)).toBeTruthy();
    rerender(<Header me={OWNER} page="people" />);
    expect(screen.queryByText(copy.tagline)).toBeNull();
  });
});
