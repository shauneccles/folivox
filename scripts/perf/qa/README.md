# qa: quality-control eval sets, benches and scoring

Measures Folivox's speech-recognition quality control: how fast it checks a take, which bad takes it catches, which
good takes it fails, and whether word-level and phoneme checks catch misread words and names.

## Eval sets (public-domain text, committed)

| File | Contents |
| --- | --- |
| `qa_evalset.json` | 20 fragments (Aesop, Krylov, La Fontaine; en, ru, fr), 19 spoken bad variants (skipped sentence, swapped word, mispronounced name, repeated clause), 2 seeds; `qa_takes.py` adds signal-level failures (truncation, a cut, wrong fragment, slowed or rushed speech, silence, noise) |
| `qa_heldout.json` | the held-out set: 15 fragments, 13 variants, 12 listed-name cases |
| `qa_word_evalset.json` | the word-check set: names, swapped words and native non-English takes (en, ru, fr, de, es), read with the stock catalog voices |

The takes (audio) are not committed. Render them again inside a sandbox (studio image, data read-only at `/data`, this
checkout at `/w`, a writable `/sb`) under the GPU locks:

    python /w/scripts/perf/qa/qa_takes.py --out /sb/evalset                                   # 89 takes, CosyVoice 3
    python /w/scripts/perf/qa/qa_takes.py --out /sb/heldout --evalset /w/scripts/perf/qa/qa_heldout.json --no-derived
    python /w/scripts/perf/qa/qa_word_takes.py --out /sb/wordset --engine cosyvoice3 --part all
    python /w/scripts/perf/qa/qa_word_takes.py --out /sb/wordset --engine fish_audio --part good

`qa_takes.py` clones the reference voice in `FOLIVOX_PERF_VOICE`; `qa_word_takes.py` uses Folivox's bundled catalog
voices (public-domain LibriVox readers). Each writes `takes/<id>.wav` and a `manifest.json`.

## Benches and scoring

| Tool | Purpose | Runs |
| --- | --- | --- |
| `qa_bench.py` | Whisper QA speed and verdicts per variant (the live call, no timestamps, temperature 0, ...) | sandbox, GPU |
| `qa_parakeet.py` | Parakeet TDT 0.6B v3 through audio.cpp as the recogniser, against Whisper's verdicts | sandbox, GPU |
| `asr_prep.py` | a take set post-processed and resampled as a render does, so other environments need no Folivox | sandbox, CPU |
| `asr_run.py` | one recogniser (faster-whisper, audio.cpp ASR families, Canary through transformers) over a prepared set | its own env, GPU |
| `asr_score.py` | WER/CER, verdicts per level, false fails by group, catch rate per bad-take kind, agreement with a baseline | Folivox env, CPU |
| `qa_word_bench.py` | transcripts with word timestamps, prompted and windowed second passes | sandbox, GPU |
| `qa_word_window.py` | each must-hear word's window transcribed alone | sandbox, GPU |
| `qa_word_eval.py` | word-level verdicts against the CER check, from recorded transcripts | CPU |
| `phoneme_check.py` | listed-word pronunciation with a wav2vec2 phoneme recogniser against espeak-ng (PER and GOP) | GPU or CPU |
| `qa_phoneme_eval.py`, `qa_phoneme_report.py` | the phoneme check over the misread-name set through Folivox's own path, and its catches and false flags | GPU or CPU |
| `phoneme_wordcheck.py` | the two-stage verdict: word check at high OR phoneme check, per GOP threshold | CPU |

Each tool's header gives its command line. Outputs are JSON results (`results.json`, `score.json`) under `/sb`.
The word-check and phoneme tools import `folivox.qa.words` and `folivox.qa.phonemes` from the qa-word-check work;
on a checkout without them, put that code first on `PYTHONPATH`.

## Safety

GPU tools run in a sandbox, one short turn at a time under the GPU locks, after the studio guard
([../README.md](../README.md#safety-rules-wsl2-gpu)); GPU memory is read with NVML or once per turn, never polled.
`qa_word_takes.py` stops at its own budget and goes on where it stopped on the next call. Never use a guest's book
or audio as a take: the sets are public-domain text so their takes can be shared (dstack/README.md).

`qa_word_evalset.json` here reads "Zarathustra" where the 2026-12-01 run's set had another Zoroastrian name; numbers
for that name in the dated reports came from the earlier set.
