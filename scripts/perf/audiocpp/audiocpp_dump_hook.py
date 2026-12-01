"""Usage: python3 scripts/perf/audiocpp/audiocpp_dump_hook.py AUDIO_CPP_CHECKOUT

Adds the local AUDIOCPP_FISH_DUMP_CODES hook to src/models/fish_audio/ar.cpp (2026-12-01): each generate call appends
"<frames> <code>..." to the named file, which s2_token_check.py compares across builds. Measurement builds only; it
is never part of an upstream branch. Commit the result on a local branch (e.g. meas/<name>) before building.
"""
import sys
from pathlib import Path

FN = '''// Debug aid: AUDIOCPP_FISH_DUMP_CODES=<file> appends each request's generated codes
// ("<frames> <code>..." in codebook-major order) so two builds can be checked for
// identical tokens on the same seed.
void dump_codes_if_requested(const engine::codecs::FishDacCodes & codes) {
    const char * path = std::getenv("AUDIOCPP_FISH_DUMP_CODES");
    if (path == nullptr || *path == '\\0') {
        return;
    }
    std::ofstream out(path, std::ios::app);
    out << codes.frames;
    for (const int32_t code : codes.codes) {
        out << ' ' << code;
    }
    out << '\\n';
}

'''


def replace_once(text, old, new):
    if text.count(old) != 1:
        sys.exit(f"anchor found {text.count(old)} times: {old[:60]!r}")
    return text.replace(old, new)


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
    path = Path(sys.argv[1]) / "src/models/fish_audio/ar.cpp"
    text = path.read_text()
    if "dump_codes_if_requested" in text:
        sys.exit("hook already present")
    if "#include <fstream>\n" not in text:
        text = replace_once(text, "#include <cstring>\n", "#include <cstring>\n#include <fstream>\n")
    if "#include <cstdlib>\n" not in text:
        text = replace_once(text, "#include <cstring>\n", "#include <cstdlib>\n#include <cstring>\n")
    text = replace_once(text, "struct SampleCandidate {\n", FN + "struct SampleCandidate {\n")
    text = replace_once(text, "        log_profile(profile);\n        return out;\n",
                        "        dump_codes_if_requested(out);\n        log_profile(profile);\n        return out;\n")
    path.write_text(text)


if __name__ == "__main__":
    main()
