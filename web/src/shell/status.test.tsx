import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Avatar, initials } from "./status";

describe("initials", () => {
  it("take the first letter of the first two words that start with a letter", () => {
    expect(initials("Gwen (G1)")).toBe("G");
    expect(initials("[A1] Guest")).toBe("G");
    expect(initials("Ruth Marlow")).toBe("RM");
    expect(initials("  ruth  anne marlow ")).toBe("RA");
    expect(initials("élodie (2)")).toBe("É");
    expect(initials("(1) [2]")).toBe("");
  });

  it("the avatar shows them, hidden from screen readers", () => {
    const { container } = render(<Avatar name="Gwen (Look)" />);
    const badge = container.firstElementChild!;
    expect(badge.textContent).toBe("G");
    expect(badge.getAttribute("aria-hidden")).toBe("true");
  });
});
