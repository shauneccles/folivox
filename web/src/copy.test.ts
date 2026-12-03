import { describe, expect, it } from "vitest";
import { amount, copy, price } from "./copy";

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
  it("writes every price one way, dollars to the cent (review I7)", () => {
    expect(price(0.03)).toBe("$0.03");
    expect(price(0.0004)).toBe("$0.01"); // something that costs is never $0.00
    expect(price(0.07)).toBe("$0.07");
    expect(amount(0.019)).toBe("$0.01"); // what is left rounds down
    // a retake's sheet and the Make step say the same price the same way
    expect(copy.listen.againConfirm(0.03)).toBe("Make it again for $0.03");
    expect(copy.make.cost(0.03)).toBe("about $0.03");
    expect(copy.remake.confirm(0.004)).toBe("Re-make for $0.01");
    expect(copy.make.confirmCost(0.004, 1.2)).toBe("I agree to pay about $0.01 to preview · about $1.20 for the audiobook");
  });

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

  it("the recording check calls what is made audiobooks, never books (review M9)", () => {
    const said = [copy.check.remakeAsk("Bella"), copy.check.remakeFree(2, "5 min"), copy.check.remakePaid(2, 0.5, 1),
      copy.check.remakeUnknown(1), copy.check.queued(2, 1), copy.check.remaking(2, 1)];
    for (const text of said) expect(text, text).not.toMatch(/\bbooks?\b/);
    expect(copy.check.queued(1, 2)).toBe("Queued: 1 audiobook, 2nd in line. Follow it in Your audiobooks.");
  });

  it('"read by" names a voice, never a reader (review M8)', () => {
    expect(copy.make.previewOf("Bella", "Most natural")).toBe("Preview with Bella · Most natural");
    expect(copy.make.readBy("Bella")).toBe("read by Bella");
  });
});
