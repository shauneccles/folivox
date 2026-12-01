# QA accuracy evals on a rented GPU (dstack)

`qa-eval.dstack.yml` runs one bench script over a take set on a rented 24 GB card, through homelab's dstack server (project
`narrate`, fleet `narrate-eval`, on Vast.ai). It is for accuracy only: WER, verdicts, catch rates. Speed and VRAM numbers come
from am5's own card. Takes are public-domain text and audio synthesised from it, never a guest's book or audio.

The project exists once the homelab change that declares it (homelab PR #1091) is merged and applied; until then the MCP refuses
project `narrate`.

## Caps

At most USD 0.60 an hour and 3 hours a run, and an hour of waiting or restarting on retry: USD 2.45 at worst. homelab's policy also
allows at most 2 active runs per project, images from `docker.io/pytorch/*`, the fork's own `ghcr.io` namespace and `nvcr.io/nvidia/*`, and 1 MiB
of inline text files per run. Every model on the bench's shortlist is public on Hugging Face, so the run needs no token.

## What the run takes

- `bench.py` (required): `python bench.py --takes DIR --out FILE [BENCH_ARGS]`. It reads the take set in DIR and writes its results
  as one JSON file to FILE. It must be self-contained (Folivox is not installed on the host); put what it needs in `requirements.txt`
  (pip) and `APT_PACKAGES` (Debian, for example `espeak-ng`). Models download from Hugging Face at run time, onto the host's disk.
- The take set, one of:
  - a small set inline: `tar -C SET -cz . | base64 -w 76 > takes.tar.gz.b64`, sent as the file `takes.tar.gz.b64`. It shares the 1 MiB
    with the other files, so it holds a few takes at most;
  - the whole set by URL: `TAKES_URL`, an HTTPS link to a `.tar` or `.tar.gz` of the set that needs no credential, and
    `TAKES_SHA256`, its sha256; the run refuses an archive that does not match. The 89-take eval set is about 67 MB of WAV, far
    over the inline limit. Where it is hosted is the owner's call (a release asset on the public fork suits public-domain takes).
    Never put a signed or tokened URL in the spec: the spec is stored with the run.

## Submitting through the dstack MCP

1. Copy the YAML and set `name` (one per submission: `qa-eval-<model>-<date>`, as a finished run's name is re-run), `BENCH_ARGS`,
   and `TAKES_URL` with `TAKES_SHA256` or nothing for an inline set.
2. `mcp__dstack__plan_run(project="narrate", spec_yaml=...)`: the offers and the worst-case cost; nothing runs.
3. `mcp__dstack__submit_run(project="narrate", spec_yaml=..., files={"bench.py": ..., "requirements.txt": ..., "takes.tar.gz.b64": ...})`
   returns the plan and a confirm token; a second `submit_run(project="narrate", spec_yaml=..., confirm=TOKEN)` starts it. The token is
   single use and lasts 10 minutes.
4. `mcp__dstack__get_run` or `list_runs` for its state and cost; `mcp__dstack__stop_run` to stop it early.
5. When it is done, read every page of `mcp__dstack__get_logs(project="narrate", run_name=..., limit=1000)`, passing each answer's
   `next_start_time` as the next `start_time` until a page comes back empty. Save the answers, in order, as a JSON list, then:

       python scripts/perf/dstack/decode_results.py logs.json --out results.json

   The results are the lines between `==QA-EVAL-RESULTS-BEGIN ...==` and `==QA-EVAL-RESULTS-END==`: base64 of the gzipped JSON,
   checked against the size and sha256 the begin line carries, so a missing page fails rather than giving partial results.

## Files

- `qa-eval.dstack.yml`: the task spec; `decode_results.py`: the results back from the logs (tested in
  `scripts/perf/tests`). The spec checker used before submitting imports the homelab dstack platform's policy code, so it
  stays in the owner's homelab repository.
- Safety: the run is the only GPU work here that leaves the AM5, and it is capped (above). It never receives a guest's
  book, audio or a credential.
