import { act, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiFailure, ApiProvider, Blocked, Unauthorized, httpApi, useApi, useEnded, type Api } from "./client";
import type { PlanBody, Problem } from "./types";

const PLAN: PlanBody = { book_id: "b1", chapters: [0], engine: "cosyvoice3", voice: "anna" };

/** A fetch that answers every request with one canned JSON response, remembering the requests. */
function answering(status: number, body: unknown) {
  const seen: { url: string; init?: RequestInit }[] = [];
  const fetchFn = (async (url: string, init?: RequestInit) => {
    seen.push({ url, init });
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }) as unknown as typeof fetch;
  return { api: httpApi(fetchFn), seen };
}

describe("httpApi word lists", () => {
  it("wordsExport is an href for the person's list, with the book's language when a book is open", () => {
    const { api } = answering(200, {});
    expect(api.wordsExport("csv")).toBe("/api/v2/words/export?format=csv");
    expect(api.wordsExport("pls", "b 1")).toBe("/api/v2/words/export?format=pls&book_id=b%201");
  });

  it("importWords posts the file as a form with whether to replace, and returns the server's counts", async () => {
    const result = { added: 1, replaced: 0, kept: 0, refused: [] };
    const { api, seen } = answering(200, result);
    const file = new File(["word,say\r\n"], "words.csv");
    expect(await api.importWords(file, true)).toEqual(result);
    const req = seen[0]!;
    const form = req.init?.body as FormData;
    expect(req.url).toBe("/api/v2/words/import");
    expect(req.init?.method).toBe("POST");
    expect(form.get("file")).toBe(file);
    expect(form.get("replace")).toBe("true");
  });

  it("the owner names whose list with person, on the download and the load", async () => {
    const { api, seen } = answering(200, { added: 0, replaced: 0, kept: 0, refused: [] });
    expect(api.wordsExport("csv", "b1", "p 1")).toBe("/api/v2/words/export?format=csv&book_id=b1&person=p%201");
    await api.importWords(new File([""], "w.csv"), false, "p 1");
    expect(seen[0]!.url).toBe("/api/v2/words/import?person=p%201");
  });
});

describe("httpApi errors", () => {
  it("submitJob throws Blocked with the server's problems on 422", async () => {
    const problems: Problem[] = [
      { code: "no_chapters", message: "Pick at least one chapter.", blocking: true, fix: "pick_all_chapters" },
    ];
    const { api } = answering(422, { problems });
    const error = await api.submitJob(PLAN).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(Blocked);
    expect((error as Blocked).problems).toEqual(problems);
  });

  it("any call throws Unauthorized on 401", async () => {
    const { api } = answering(401, { error: "Missing or wrong token" });
    await expect(api.me()).rejects.toBeInstanceOf(Unauthorized);
    await expect(api.books()).rejects.toBeInstanceOf(Unauthorized);
  });

  it("ApiFailure carries the server's error string and status", async () => {
    const { api } = answering(404, { error: "Unknown book" });
    const error = await api.book("nope").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiFailure);
    expect((error as ApiFailure).message).toBe("Unknown book");
    expect((error as ApiFailure).status).toBe(404);
  });

  it("a refusal that is not JSON still fails with the status", async () => {
    const fetchFn = (async () => new Response("<html>bad gateway</html>", { status: 502 })) as unknown as typeof fetch;
    await expect(httpApi(fetchFn).me()).rejects.toMatchObject({ name: "ApiFailure", status: 502 });
  });
});

describe("httpApi requests", () => {
  it("unwraps the wrapped lists", async () => {
    const book = { book_id: "b1", title: "T" };
    expect(await answering(200, { books: [book] }).api.books()).toEqual([book]);
    expect(await answering(200, { voices: [{ id: "v" }] }).api.voices()).toEqual([{ id: "v" }]);
    expect(await answering(200, { jobs: [{ id: "j" }] }).api.jobs()).toEqual([{ id: "j" }]);
    expect(await answering(200, { jobs: [{ id: "q" }] }).api.queue()).toEqual([{ id: "q" }]);
  });

  it("removes an ended job with DELETE on its entry, and a live one is refused in the server's words", async () => {
    const { api, seen } = answering(200, { ok: true });
    await expect(api.removeJob("e 1")).resolves.toBeUndefined();
    expect(seen[0]!.url).toBe("/api/v2/jobs/e%201");
    expect(seen[0]!.init?.method).toBe("DELETE");
    await expect(answering(409, { error: "Stop it first." }).api.removeJob("e1")).rejects.toMatchObject({ message: "Stop it first.", status: 409 });
  });

  it("tries an ended job again with POST, refused with every reason, and downloads each job's own audio", async () => {
    const { api, seen } = answering(202, { id: "e2" });
    expect(await api.againJob("e 1")).toEqual({ id: "e2" });
    expect(seen[0]!.url).toBe("/api/v2/jobs/e%201/again");
    expect(seen[0]!.init?.method).toBe("POST");
    expect(seen[0]!.init?.body).toBeUndefined(); // nothing agreed to
    await api.againJob("e1", true);
    expect(seen[1]!.init?.body).toBe(JSON.stringify({ confirm_cost: true }));
    const problems: Problem[] = [{ code: "over_allowance", message: "No money left.", blocking: true, fix: null }];
    await expect(answering(422, { problems }).api.againJob("e1")).rejects.toBeInstanceOf(Blocked);
    expect(api.jobDownload("e 1")).toBe("/api/v2/jobs/e%201/download");
  });

  it("saves a book's title and author to its meta route", async () => {
    const { api, seen } = answering(200, { meta: { title: "T", author: "A" } });
    await api.putBookMeta("b 1", { title: "T", author: "A" });
    expect(seen[0]!.url).toBe("/api/v2/books/b%201/meta");
    expect(seen[0]!.init?.method).toBe("PUT");
    expect(seen[0]!.init?.body).toBe(JSON.stringify({ title: "T", author: "A" }));
  });

  it("reads a book's details and saves any of them, or resets them", async () => {
    const { api, seen } = answering(200, { meta: {}, defaults: {} });
    await api.bookDetails("b 1");
    await api.putBookMeta("b1", { narrator: "Anna", series: "Saga" });
    await api.putBookMeta("b1", { reset: true });
    expect(seen.map((s) => [s.url, s.init?.method, s.init?.body])).toEqual([
      ["/api/v2/books/b%201/meta", undefined, undefined],
      ["/api/v2/books/b1/meta", "PUT", JSON.stringify({ narrator: "Anna", series: "Saga" })],
      ["/api/v2/books/b1/meta", "PUT", JSON.stringify({ reset: true })]]);
  });

  it("sends a cover image as a form, a cover mode as JSON, and names the cover's address", async () => {
    const { api, seen } = answering(200, { cover: "custom" });
    const image = new File(["x"], "c.png", { type: "image/png" });
    expect(await api.putCover("b1", image)).toEqual({ cover: "custom" });
    await api.putCover("b1", "none");
    expect(seen[0]!.url).toBe("/api/v2/books/b1/cover");
    expect(seen[0]!.init?.method).toBe("PUT");
    expect((seen[0]!.init?.body as FormData).get("file")).toBe(image);
    expect([seen[1]!.init?.method, seen[1]!.init?.body]).toEqual(["PUT", JSON.stringify({ mode: "none" })]);
    expect(api.coverUrl("b 1", 42)).toBe("/api/v2/books/b%201/cover?v=42");
  });

  it("saves a book's split and language to its settings", async () => {
    const { api, seen } = answering(200, { depth: 3, chapters: [] });
    expect((await api.putBookSettings("b1", { depth: 3 })).depth).toBe(3);
    expect([seen[0]!.url, seen[0]!.init?.method, seen[0]!.init?.body]).toEqual(
      ["/api/v2/books/b1/settings", "PUT", JSON.stringify({ depth: 3 })]);
  });

  it("sends the plan as JSON to the preflight route", async () => {
    const { api, seen } = answering(200, { problems: [], estimate: { seconds: 1, usd: null } });
    const out = await api.preflight(PLAN);
    expect(out.estimate.usd).toBeNull();
    expect(seen[0]?.url).toBe("/api/v2/preflight");
    expect(seen[0]?.init?.method).toBe("POST");
    expect(JSON.parse(String(seen[0]?.init?.body))).toEqual(PLAN);
    expect(new Headers(seen[0]?.init?.headers).get("Content-Type")).toBe("application/json");
  });

  it("encodes ids in paths and asks for a voice list of an engine", async () => {
    const { api, seen } = answering(200, { voices: [] });
    await api.voices("fish-s2");
    await api.renameVoice("a b", "Anna");
    expect(seen.map((s) => s.url)).toEqual(["/api/v2/voices?engine=fish-s2", "/api/v2/voices/a%20b"]);
  });

  it("lists the owner's own voices and shares one", async () => {
    const { api, seen } = answering(200, { voices: [] });
    await api.ownVoices();
    await api.shareVoice("a b", true);
    expect(seen.map((s) => [s.url, s.init?.method, s.init?.body])).toEqual([
      ["/api/v2/voices?own=1", undefined, undefined], ["/api/v2/voices/a%20b", "PATCH", '{"shared":true}']]);
  });

  it("gives audio addresses for an audio element", () => {
    const { api } = answering(200, {});
    expect(api.jobChapter("e1", 3)).toBe("/api/v2/jobs/e1/chapters/3");
    expect(api.voiceSample("anna")).toBe("/api/v2/voices/anna/sample");
    expect(api.designTake("e1", 2)).toBe("/api/v2/voices/design/e1/takes/2");
  });
});

describe("ApiProvider", () => {
  function Probe() {
    const api = useApi();
    const ended = useEnded();
    return (
      <>
        <p>{ended ? "ended" : "running"}</p>
        <button onClick={() => api.me().catch(() => undefined)}>ask</button>
      </>
    );
  }

  it("sets the ended signal when any call is Unauthorized, and not for other failures", async () => {
    const failing = (error: Error) => ({ me: () => Promise.reject(error) }) as unknown as Api;
    const other = render(
      <ApiProvider api={failing(new ApiFailure("busy", 503))}>
        <Probe />
      </ApiProvider>,
    );
    await act(async () => screen.getByText("ask").click());
    expect(screen.getByText("running")).toBeTruthy();
    other.unmount();

    render(
      <ApiProvider api={failing(new Unauthorized())}>
        <Probe />
      </ApiProvider>,
    );
    await act(async () => screen.getByText("ask").click());
    expect(screen.getByText("ended")).toBeTruthy();
  });
});

describe("httpApi events", () => {
  class FakeEventSource {
    static CLOSED = 2;
    static last: FakeEventSource;
    readyState = 1;
    onmessage: ((m: { data: string }) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(readonly url: string) {
      FakeEventSource.last = this;
    }
    close() {
      this.readyState = FakeEventSource.CLOSED;
    }
  }

  it("ignores a malformed message and keeps delivering the good ones", () => {
    const original = globalThis.EventSource;
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    try {
      const got: unknown[] = [];
      httpApi().events("e1", (e) => got.push(e));
      FakeEventSource.last.onmessage!({ data: "{not json" });
      FakeEventSource.last.onmessage!({ data: '{"type":"progress"}' });
      expect(got).toEqual([{ type: "progress" }]);
    } finally {
      globalThis.EventSource = original;
    }
  });
});

describe("ApiProvider identity", () => {
  it("keeps the api object the same when the session ends", async () => {
    const api = { me: async () => { throw new Unauthorized(); } } as unknown as Api;
    const seen: Api[] = [];
    function Probe() {
      seen.push(useApi());
      useEnded(); // rerenders when the session ends
      return null;
    }
    function Caller() {
      const a = useApi();
      return <button onClick={() => a.me().catch(() => {})}>go</button>;
    }
    render(<ApiProvider api={api}><Probe /><Caller /></ApiProvider>);
    await act(async () => {
      screen.getByText("go").click();
    });
    expect(seen.length).toBeGreaterThan(1);
    expect(new Set(seen).size).toBe(1);
  });
});
