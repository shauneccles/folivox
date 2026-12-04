#!/usr/bin/env bash
# Run once at image build (build-and-push.sh's last step): beside each variant's binaries, a link to every CUDA library they load
# (cudart, cuBLAS, cuFFT, NCCL, from the runtime base's /usr/local/cuda and /usr/lib), so each bin folder looks like a release's,
# without a copy per variant. Fails if a binary needs a library the image lacks (libcuda.so.1 comes with the host's driver).
set -euo pipefail
for bin in /opt/audiocpp/*/bin; do
  for exe in "$bin"/audiocpp_server "$bin"/audiocpp_cli; do
    ldd "$exe" | awk '/=> \// {print $3}' | grep -E '/(libcudart|libcublas|libcublasLt|libcufft|libnccl)[^/]*$' | while read -r lib; do
      ln -sf "$lib" "$bin/$(basename "$lib")"
    done
    if missing=$(ldd "$exe" | grep 'not found' | grep -v 'libcuda\.so\.1'); then echo "$exe: $missing" >&2; exit 1; fi
  done
  ls "$bin"
done
