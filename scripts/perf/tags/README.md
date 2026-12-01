# tags: expressive tags

| Tool | Purpose | Runs |
| --- | --- | --- |
| `expressive_tags_spike.py` | which inline tags each audio.cpp engine (Fish S2, Fish Drama 3, CosyVoice 3) honours, ignores or reads aloud: `synth` (GPU), `transcribe` (CPU Whisper), `analyse` (duration, loudness, pauses, pitch, read-aloud words, QA score against the untagged twin), `plan-demo` | sandbox |
| `expressive_tags_cases.json` | 36 cases from Alice's Adventures in Wonderland (public domain), each with its plain twin and the words that mean a tag was read aloud | data |
| `autotag_spike.py` | rules and a language model propose tags for dialogue paragraphs; `score` against hand-tagged gold | any Python 3.11, CPU |
| `autotag_gold.json`, `autotag_gold_heldout.json` | the hand-tagged gold sets (110 and 50 paragraphs; Alice ch. VII, Little Women ch. 1, Pride and Prejudice ch. 1), sparse policy | data |

## Running

    python /w/scripts/perf/tags/expressive_tags_spike.py synth --engine fish-s2 --out /sb/runs/s2 --seeds 7,11
    python /w/scripts/perf/tags/expressive_tags_spike.py transcribe --run /sb/runs/s2
    python /w/scripts/perf/tags/expressive_tags_spike.py analyse --run /sb/runs/s2 --samples /sb/samples/s2
    python scripts/perf/tags/autotag_spike.py rules --texts texts/ --out rules.json
    OPENROUTER_API_KEY=... python scripts/perf/tags/autotag_spike.py llm --texts texts/ --model MODEL --out llm.json
    python scripts/perf/tags/autotag_spike.py score --gold scripts/perf/tags/autotag_gold.json --pred rules.json --pred llm.json

`--texts` is a folder of Project Gutenberg plain-text files (Alice #11, Little Women #514, Pride and Prejudice #1342):
download them; they are not committed. `synth` runs under the GPU locks after the studio guard; `analyse` writes short
m4a samples for listening, which stay out of the repository. The `llm` step sends public-domain paragraphs to the
chosen model's provider and costs money: check the key's budget first.
