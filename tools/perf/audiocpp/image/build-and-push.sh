#!/usr/bin/env bash
# Build ghcr.io/shauneccles/audiocpp-bench on am5 and push it (perf hunt, 2026-12-02). README.md beside this file says what is in it.
#
#   ~/.claude/skills/machine-load/slots.sh -n 8 -- tools/perf/audiocpp/image/build-and-push.sh [--variant NAME=[OWNER/REPO@]REF]...
#       [--no-push]
#
# Every variant in variants.tsv, plus any --variant (OWNER/REPO defaults to shauneccles/audio.cpp; a bare REF is also its name),
# each pinned to a commit and built with Dockerfile --target variant into local/audiocpp-bench-variant:<name>-<key>, skipped
# when that image is already here. Then the runtime (--target runtime) and the image: the runtime plus one COPY layer per variant
# in order, tagged <main commit>-<content hash>, never only latest. The hash covers the Dockerfile, the bench scripts, every
# variant's commit and patches, so the same inputs give the same tag and any change a new one.
# AUDIOCPP_BUILD_JOBS (default 8, at most 8): nvcc's parallel compiles, niced, so the PC stays usable. Docker's build processes
# run in dockerd, outside the slot gate's scope: the gate only reserves the slots.
# Pushing needs the gh token's write:packages scope (gh auth refresh -h github.com -s write:packages); the script checks it before
# it logs in (gh auth token on stdin, never printed) and checks after the push that the package is private.
# State: AUDIOCPP_BENCH_CACHE (default ~/.cache/audiocpp-bench): a bare mirror of the audio.cpp commits and their extracted trees.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
perf=$(cd "$here/../.." && pwd)            # tools/perf
root=$(cd "$perf/../.." && pwd)             # the folivox checkout
cache=${AUDIOCPP_BENCH_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/audiocpp-bench}
image=${AUDIOCPP_BENCH_IMAGE:-ghcr.io/shauneccles/audiocpp-bench}
jobs=${AUDIOCPP_BUILD_JOBS:-8}
[ "$jobs" -ge 1 ] && [ "$jobs" -le 8 ] || { echo "AUDIOCPP_BUILD_JOBS must be 1-8 (got $jobs)" >&2; exit 2; }
push=1
specs=()
while [ $# -gt 0 ]; do
  case $1 in
    --variant) specs+=("$2"); shift 2 ;;
    --variant=*) specs+=("${1#--variant=}"); shift ;;
    --no-push) push=0; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done

if [ $push = 1 ]; then
  gh auth status 2>&1 | grep -i 'token scopes' | grep -q "write:packages" || {
    echo "the gh token lacks write:packages: run gh auth refresh -h github.com -s write:packages, or pass --no-push" >&2; exit 3; }
fi

sha() { sha256sum | cut -c1-12; }
mirror=$cache/audio.cpp.git
mkdir -p "$cache/src" "$cache/work"
[ -d "$mirror" ] || git init -q --bare "$mirror"
work=$(mktemp -d "$cache/work/run.XXXXXX")
trap 'rm -rf "$work"' EXIT

resolve() {  # REPO REF -> commit
  local repo=$1 ref=$2
  if [[ $ref =~ ^[0-9a-f]{40}$ ]] && git -C "$mirror" cat-file -e "$ref^{commit}" 2>/dev/null; then echo "$ref"; return; fi
  git -C "$mirror" fetch -q --no-tags "https://github.com/$repo" "$ref"
  git -C "$mirror" rev-parse "FETCH_HEAD^{commit}"
}

# The variant list: variants.tsv, then the --variant ones.
names=() repos=() refs=() globs=()
while read -r n r f g; do
  case $n in ''|'#'*) continue ;; esac
  names+=("$n") repos+=("$r") refs+=("$f") globs+=("$g")
done < "$here/variants.tsv"
for s in "${specs[@]}"; do
  if [[ $s == *=* ]]; then n=${s%%=*} rest=${s#*=}; else n=$s rest=$s; fi
  if [[ $rest == *@* ]]; then r=${rest%%@*} f=${rest#*@}; else r=shauneccles/audio.cpp f=$rest; fi
  [[ $n =~ ^[A-Za-z0-9._-]+$ ]] || { echo "bad variant name $n" >&2; exit 2; }
  for x in "${names[@]}"; do [ "$x" != "$n" ] || { echo "variant $n is listed twice" >&2; exit 2; }; done
  names+=("$n") repos+=("$r") refs+=("$f") globs+=(-)
done

printf '# name\trepo\tref\tcommit\tpatches (sha256)\n' > "$work/variants.tsv"
tags=() main_commit=
for i in "${!names[@]}"; do
  n=${names[$i]} r=${repos[$i]} f=${refs[$i]} g=${globs[$i]}
  c=$(resolve "$r" "$f")
  [ -n "$main_commit" ] || main_commit=$c
  pd=$work/patches/$n; mkdir -p "$pd"; plist=
  if [ "$g" != - ]; then
    shopt -s nullglob; files=("$root"/$g); shopt -u nullglob
    [ ${#files[@]} -gt 0 ] || { echo "variant $n: no patch matches $g" >&2; exit 2; }
    for p in "${files[@]}"; do cp "$p" "$pd/"; plist+="$(basename "$p")=$(sha256sum < "$p" | cut -c1-16) "; done
  fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$n" "$r" "$f" "$c" "${plist:--}" >> "$work/variants.tsv"
  key=$( { cat "$here/Dockerfile"; echo "$n $r $c"; cat "$pd"/*.patch 2>/dev/null || true; } | sha)
  tag=local/audiocpp-bench-variant:$n-$key
  tags+=("$tag")
  if docker image inspect "$tag" >/dev/null 2>&1; then echo "== $n: $tag already built"; continue; fi
  src=$cache/src/$c
  if [ ! -d "$src" ]; then
    rm -rf "$src.part"; mkdir -p "$src.part"
    git -C "$mirror" archive "$c" | tar -x -C "$src.part"
    mv "$src.part" "$src"
  fi
  echo "== $n: $r $f = $c, patches: ${plist:-none}"
  t0=$(date +%s)
  docker build -f "$here/Dockerfile" --target variant -t "$tag" \
    --build-context "src=$src" --build-context "patches=$pd" \
    --build-arg "VARIANT=$n" --build-arg "AUDIOCPP_VERSION=$n-${c:0:12}" --build-arg "AUDIOCPP_BUILD_JOBS=$jobs" \
    "$here"
  echo "== $n built in $(( $(date +%s) - t0 )) s"
done

# The runtime: the bench scripts and the first variant's sample voices.
assets=$cache/src/$main_commit/assets/resources
rkey=$( { cat "$here/Dockerfile"; cat "$here"/bench/*; cat "$perf/bench/bench_native.py" "$perf/audiocpp/s2_token_check.py" "$perf/bench/aesop_fragments.json"; echo "$main_commit"; } | sha)
runtime=local/audiocpp-bench-runtime:$rkey
docker image inspect "$runtime" >/dev/null 2>&1 || docker build -f "$here/Dockerfile" --target runtime -t "$runtime" \
  --build-context "perf=$perf" --build-context "assets=$assets" "$here"

key=$( { echo "$runtime"; printf '%s\n' "${tags[@]}"; } | sha)
ref=$image:${main_commit:0:8}-$key
{
  echo "FROM $runtime"
  for i in "${!names[@]}"; do echo "COPY --from=${tags[$i]} /opt/audiocpp/${names[$i]} /opt/audiocpp/${names[$i]}"; done
  echo "COPY variants.tsv /opt/audiocpp/variants.tsv"
  echo "RUN link_cuda_libs.sh"
  echo "LABEL org.opencontainers.image.description=\"audio.cpp variants and the Fish S2 bench (folivox tools/perf/audiocpp/image)\""
} > "$work/Dockerfile.image"
cat "$work/Dockerfile.image"
docker build -f "$work/Dockerfile.image" -t "$ref" "$work"
cat "$work/variants.tsv"
echo "built $ref"
[ $push = 1 ] || exit 0

gh auth token | docker login ghcr.io -u "$(gh api user -q .login)" --password-stdin >/dev/null
trap 'docker logout ghcr.io >/dev/null 2>&1; rm -rf "$work"' EXIT   # docker keeps the login in ~/.docker/config.json, in the clear
docker push -q "$ref" >/dev/null
digest=$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$ref" | grep "^$image@" | head -1)
pkg=${image#ghcr.io/*/}
vis=$(gh api "/user/packages/container/$pkg" -q .visibility)
echo "pushed $ref"
echo "digest $digest"
echo "visibility $vis"
[ "$vis" = private ] || { echo "the package is $vis, not private: set it private in the package settings on github.com (Packages, $pkg)" >&2; exit 4; }
