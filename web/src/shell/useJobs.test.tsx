import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiProvider, type Api } from "../api/client";
import { JobsProvider, useJobs } from "./useJobs";

function Reader({ id }: { id: string }) {
  const feed = useJobs(10);
  return <p data-testid={id}>{feed ? feed.entries.length : "…"}</p>;
}

describe("useJobs", () => {
  it("the parts of a page share one /jobs poll (review M17)", async () => {
    const jobs = vi.fn(async () => []);
    render(<ApiProvider api={{ jobs } as unknown as Api}><JobsProvider pollMs={20}><Reader id="a" /><Reader id="b" /></JobsProvider></ApiProvider>);
    await act(async () => { await new Promise((done) => setTimeout(done, 70)); });
    // one poll: a call now and one per 20 ms, not two of each
    expect(jobs.mock.calls.length).toBeGreaterThan(1);
    expect(jobs.mock.calls.length).toBeLessThanOrEqual(5);
  });

  it("a part on its own polls for itself", async () => {
    const jobs = vi.fn(async () => []);
    render(<ApiProvider api={{ jobs } as unknown as Api}><Reader id="a" /></ApiProvider>);
    await act(async () => { await new Promise((done) => setTimeout(done, 30)); });
    expect(jobs).toHaveBeenCalled();
  });
});
