# Build image for audio.cpp from source (perf hunt, 2026-12-01).
# CUDA 12.8 to match the v0.9.4 release's runtime (its cudart archive is 12.8). The release itself was built on
# nvidia/cuda:12.8.1-devel-ubuntu22.04 with gcc-13 from the toolchain PPA (release.yml, job linux-cuda-colab);
# Ubuntu 24.04 ships gcc 13.3 natively, so no PPA is needed here.
FROM nvidia/cuda:12.8.1-devel-ubuntu24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        gcc-13 g++-13 cmake ninja-build git libssl-dev python3 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV CC=gcc-13 CXX=g++-13 CUDAHOSTCXX=g++-13
