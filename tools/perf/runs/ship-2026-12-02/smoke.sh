#!/usr/bin/env bash
# In the sandbox container: the ship smoke for one engine. smoke.sh s2|d3|cv
# s2 renders twice in two processes (so two servers): the second must read the voice's reference codes from disk.
set -u
e=$1; T=/work/smoke; mkdir -p "$T"
LOG=/data/share/folivox/native/logs/audiocpp_server.log
case $e in
  s2) eng=(--tts fish-s2 --tts-build s2pro-native-q8) ;;
  d3) eng=(--tts fish-drama3 --tts-build drama3-native-q3) ;;
  cv) eng=(--tts cosyvoice3 --runtime native) ;;
esac
one() {  # one render of TEXT as NAME, then its server log
  local name=$1 text=$2
  rm -f "$LOG"; cp "/ship/inputs/$text" "$T/$name.txt"
  timeout -k 10 230 folivox render "$T/$name.txt" "${eng[@]}" --voice en-ben-tucker --no-markup --lang en --mp3 \
    -o "$T/$name-out" --work-dir "$T/$name-work" > "$T/$name.render.log" 2>&1
  echo "smoke $name exit=$?"
  [ -f "$LOG" ] && cp "$LOG" "$T/$name.server.log"
}
one "$e-a" smoke-a.txt
[ "$e" = s2 ] && one "$e-b" smoke-b.txt
exit 0
