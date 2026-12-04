# syntax=docker/dockerfile:1
# audiocpp-bench (perf hunt, 2026-12-02): prebuilt audio.cpp variants plus the Fish S2 bench scripts, so a rented GPU box pulls
# one image from GHCR instead of compiling audio.cpp (about 21 minutes for one CUDA build) on every host.
#
# Driven by build-and-push.sh beside this file, which builds each variant listed in variants.tsv with --target variant, the runtime
# with --target runtime, then puts them together (one layer per variant, in variants.tsv's order, so adding a variant at the end
# pushes only its own layer). Built by hand this file needs the named contexts the script passes: src (an audio.cpp tree from git
# archive), patches (a folder of *.patch, empty for none), perf (scripts/perf) and assets (the source's assets/resources).
#
# The compile is the studio's (homelab ansible/files/am5/folivox/Dockerfile, stage audiocpp): the same pinned CUDA 12.8 devel base
# and the same apt line, so am5's BuildKit reuses those layers; then the release's own CMake configuration (upstream
# .github/workflows/release.yml, job linux-cuda-colab: CUDA archs 75;80;86;89;90, generic x86, static libstdc++ and libgcc, system
# OpenSSL, CUDA graphs on). The studio stage keeps no objects, so what makes a second variant cheap here is ccache in a BuildKit
# cache mount shared by every variant: ggml's CUDA kernels are the bulk of the compile and the same in all of them.
ARG CUDA_DEVEL=nvidia/cuda:12.8.1-devel-ubuntu24.04@sha256:520292dbb4f755fd360766059e62956e9379485d9e073bbd2f6e3c20c270ed66
ARG CUDA_RUNTIME=nvcr.io/nvidia/cuda:12.8.1-runtime-ubuntu24.04@sha256:ebef3c171eeef0298e4eb2e4be843105edf3b8b0ac45e0b43acee358e8046867

FROM ${CUDA_DEVEL} AS toolchain
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends gcc-13 g++-13 cmake ninja-build libssl-dev python3 patch \
 && rm -rf /var/lib/apt/lists/*
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ccache \
 && rm -rf /var/lib/apt/lists/*

# One variant: the src context with the patches context applied in name order, built at the same paths (/src, /build) every
# time so ccache hits across variants. AUDIOCPP_BUILD_JOBS: nvcc's compiles at once, each up to ~3 GB; nice keeps am5 usable.
FROM toolchain AS build
ARG VARIANT
ARG AUDIOCPP_VERSION=dev
ARG AUDIOCPP_BUILD_JOBS=8
ARG CUDA_ARCHS=75;80;86;89;90
RUN --mount=type=bind,from=src,target=/src-ro \
    --mount=type=bind,from=patches,target=/patches \
    --mount=type=cache,id=audiocpp-bench-ccache,target=/ccache \
    set -eu; \
    test -n "$VARIANT"; \
    cp -a /src-ro /src; \
    for p in $(find /patches -maxdepth 1 -name '*.patch' | sort); do \
      echo "applying $(basename "$p")"; patch -d /src -p1 --forward --no-backup-if-mismatch -s < "$p"; \
    done; \
    export CCACHE_DIR=/ccache CCACHE_MAXSIZE=30G CCACHE_COMPILERCHECK=content CCACHE_SLOPPINESS=time_macros; \
    CC=gcc-13 CXX=g++-13 CUDAHOSTCXX=g++-13 cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      "-DCMAKE_CUDA_ARCHITECTURES=$CUDA_ARCHS" -DCMAKE_EXE_LINKER_FLAGS='-static-libstdc++ -static-libgcc' \
      -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF -DENGINE_ENABLE_NATIVE_CPU=OFF -DENGINE_BUILD_TESTS=OFF \
      -DAUDIOCPP_VERSION="$AUDIOCPP_VERSION" -DAUDIOCPP_DEPLOYMENT_BUILD=ON \
      -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=ON -DAUDIOCPP_USE_SYSTEM_OPENSSL=ON -DENGINE_ENABLE_LLAMAFILE=ON \
      -DENGINE_ENABLE_CUDA_GRAPHS=ON \
      -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_CUDA_COMPILER_LAUNCHER=ccache; \
    ccache --zero-stats >/dev/null; \
    nice -n 15 cmake --build /build --parallel "$AUDIOCPP_BUILD_JOBS" --target audiocpp_server audiocpp_cli; \
    ccache --show-stats; \
    out=/out/opt/audiocpp/$VARIANT/bin; \
    mkdir -p "$out"; \
    cp /build/bin/audiocpp_server /build/bin/audiocpp_cli "$out/"; \
    cp -r /src/model_specs "$out/"; \
    rm -rf /build /src

FROM scratch AS variant
COPY --from=build /out/ /

# The runtime every variant is added to: CUDA 12.8's runtime libraries (cudart, cuBLAS, cuFFT, NCCL) in /usr/local/cuda, libgomp
# (the binaries' OpenMP; the release gets it from the host), Python 3
# with numpy and soundfile from Ubuntu's archive, curl for the weights, the bench scripts in /opt/bench and the source's sample
# voices in /opt/audiocpp/assets/resources. No weights: fetch_weights.sh downloads Fish S2 q8_0 at run time.
FROM ${CUDA_RUNTIME} AS runtime
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libgomp1 python3 python3-numpy python3-soundfile curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=assets / /opt/audiocpp/assets/resources/
COPY --from=perf bench/bench_native.py audiocpp/s2_token_check.py bench/aesop_fragments.json /opt/bench/
COPY bench/ /opt/bench/
RUN chmod 0755 /opt/bench/*.sh /opt/bench/*.py
ENV AUDIOCPP_ROOT=/opt/audiocpp PATH=/opt/bench:$PATH PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
