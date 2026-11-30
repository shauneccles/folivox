import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const ours = read("./styles.css");
const sdk = read("../node_modules/@ui-sdk/core/dist/web.css");

// The UI SDK's own colour tokens, read from its stylesheet so an upgrade that adds one fails here.
const sdkRoot = sdk.match(/:where\(:root, :host\)\s*\{([^}]*)\}/)?.[1] ?? "";
const sdkColourTokens = [...sdkRoot.matchAll(/(--ui-[a-z-]+):\s*([^;]+);/g)]
  .filter(([, , value]) => /light-dark\(|oklch\(|var\(--ui-/.test(value ?? ""))
  .map(([, name]) => name ?? "");

const rootBlock = ours.match(/:root\s*\{([^}]*)\}/)?.[1] ?? "";

describe("studio theme", () => {
  it("finds the SDK's colour tokens", () => {
    expect(sdkColourTokens).toEqual(expect.arrayContaining(["--ui-background", "--ui-primary", "--ui-ring-border"]));
  });

  it.each(sdkColourTokens.filter((name) => name !== "--ui-shadow"))("sets %s for both schemes on :root", (name) => {
    expect(rootBlock).toMatch(new RegExp(`${name}:\\s*light-dark\\(`));
  });

  it("sets the shadow once per scheme", () => {
    expect(ours.match(/--ui-shadow:/g)?.length).toBeGreaterThanOrEqual(2);
  });
});
