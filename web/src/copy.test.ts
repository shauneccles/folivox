import { describe, expect, it } from "vitest";
import { copy } from "./copy";

/** Words a guest never reads (Wave 2, "two words used carefully"): the studio says "part", never the code's words. */
const JARGON = /\b(fragments?|takes?|CER|phonemes?|scores?|thresholds?)\b/i;

/** Sample arguments for a copy function, by its parameter names: numbers for counts, words for the rest. */
function sample(fn: (...args: never[]) => unknown): unknown[] {
  const params = /^[^(]*\(([^)]*)\)|^\s*(\w+)\s*=>/.exec(fn.toString());
  const names = (params?.[1] ?? params?.[2] ?? "").split(",").map((p) => p.trim().split(/[:=\s]/)[0]!).filter(Boolean);
  return names.map((name) => {
    if (/^(n|i|min|ch|chapter|tries|pos|usd|count|parts|left|seconds|s|place|percent|total|done|fragment|minute|mins)$/i.test(name)) return 2;
    if (name === "list") return [{ title: "Alice", parts: 3 }];
    if (name === "found") return ["a word to fix"];
    if (/^(tags|words|names)$/.test(name)) return ["laugh", "sigh"];
    return "Telemachus";
  });
}

/** Arguments a name alone can't guess. */
const SAMPLES: Record<string, unknown[]> = {
  "make.confirmCost": [0.4, 3.2],
  "words.loaded": [{ added: 2, replaced: 1, kept: 1, refused: [{ row: 3, word: "Telemachus", reason: "empty" }] }],
};

/** Every string a group says, its functions called with sample arguments; nested groups walked too. */
function strings(group: unknown, path: string, out: [string, string][] = []): [string, string][] {
  if (typeof group === "string") out.push([path, group]);
  else if (typeof group === "function") {
    let said: unknown;
    try {
      said = (group as (...a: unknown[]) => unknown)(...(SAMPLES[path] ?? sample(group as (...args: never[]) => unknown)));
    } catch (e) {
      throw new Error(`${path}: give it sample arguments in SAMPLES (${String(e)})`);
    }
    if (typeof said === "string") out.push([path, said]);
  } else if (group && typeof group === "object") {
    for (const [k, v] of Object.entries(group)) strings(v, `${path}.${k}`, out);
  }
  return out;
}

describe("copy", () => {
  it("no guest string says fragment, take, CER, phoneme, score or threshold", () => {
    const said = (["listen", "remake", "tones", "words", "make", "terms"] as const).flatMap((g) => strings(copy[g], g));
    expect(said.length).toBeGreaterThan(80);
    expect(said.filter(([path]) => path.startsWith("words.inBook.")).length).toBeGreaterThan(20);
    const bad = said.filter(([, text]) => JARGON.test(text)).map(([path, text]) => `${path}: ${text}`);
    expect(bad, bad.join("\n")).toEqual([]);
  });

  it("the guard finds the words it guards against", () => {
    for (const text of ["May sound different in chapter 3, fragment 12.", "the best take", "CER 0.08", "a phoneme check", "score -1.6", "threshold"]) {
      expect(JARGON.test(text), text).toBe(true);
    }
    expect(JARGON.test("The studio tried this part 3 times, and this was the closest.")).toBe(false);
  });
});
