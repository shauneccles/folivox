#!/usr/bin/env bash
# In the sandbox container: one turn of the Drama 3 chapter trial. trial-render.sh CONFIG VOICE
# CONFIG one (the batch: one generation a fragment, chunk 600, max_tokens 1400) or c200 (today's 200-character chunks,
# DRAMA3_ONE_GENERATION off). The render resumes from its journal turn after turn; the server's log for the turn is kept.
set -u
cfg=$1 voice=$2 name=$1-$2
T=/work/trial; D=$T/$name
mkdir -p "$D"
cp -n /ship/inputs/chapter.txt "$T/chapter.txt"
LOG=/data/share/folivox/native/logs/audiocpp_server.log
rm -f "$LOG"
if [ "$cfg" = c200 ]; then
  py=(python -c "import sys, folivox.tts.native as n; n.DRAMA3_ONE_GENERATION = False; from folivox.cli import app; sys.argv[0] = 'folivox'; app()")
else
  py=(folivox)
fi
timeout -k 10 490 "${py[@]}" render "$T/chapter.txt" --tts fish-drama3 --tts-build drama3-native-q3 --voice "$voice" \
  --no-markup --lang en --mp3 -o "$D/out" --work-dir "$D/work" > "$D/render.$(date +%s).log" 2>&1
rc=$?
[ -f "$LOG" ] && cp "$LOG" "$D/server.$(date +%s).log"
echo "trial-render $name exit=$rc"
exit $rc
