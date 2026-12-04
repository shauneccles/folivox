# syntax=docker/dockerfile:1.7
# TontaubeV1.1 inference server (craitech/tontaube v1.1.0), for the 2026-12-02 owner-only model trial. Upstream's own
# Dockerfile at that tag, with the base image pinned by digest and libopus0 added (the README's requirement). The
# server runs the default "lite" backend: the 4-bit TontaubeV1.1-int4 weights, which it fetches (with DualCodec,
# W2V-BERT, VibeVoice and MossFormer2 at the revisions app/model_sources.py pins) into the HF cache mounted at run time.
#
# Build from a checkout of the tag (commit ef254ca3d7dcbf536e83b04fd38798aea6b5e759) as the context:
#   git clone --branch v1.1.0 --depth 1 https://github.com/craitech/tontaube.git SRC
#   test "$(git -C SRC rev-parse HEAD)" = ef254ca3d7dcbf536e83b04fd38798aea6b5e759
#   nice -n 10 docker build -f tools/perf/runs/model-trials/tontaube.Dockerfile -t local/tontaube-trial:<content tag> SRC
# Licence: Tontaube Community Model Licence 1.0 for the weights (owner-only use, never a service for others, §3a);
# Apache-2.0 for this server code.
FROM vllm/vllm-openai:v0.16.0@sha256:d940d90815c6b282337bdffb2cd2a6b32de9efa15456ae72e2633271147e4baa

ENV VOICE_PATH=/srv/voices
ENV TTS_HOST=0.0.0.0

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LD_LIBRARY_PATH=/lib/x86_64-linux-gnu:/usr/local/nvidia/lib64:/usr/local/cuda/lib64 \
    PYTHONPATH=/srv \
    VLLM_WORKER_MULTIPROC_METHOD=spawn \
    REQUIRE_API_KEY=0 \
    ENABLE_VERBALIZATION=0

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libopus0 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY pyproject.toml uv.lock requirements.txt requirements-pip.lock /srv/
RUN python3 -m pip install --no-cache-dir --no-deps --require-hashes \
        -r /srv/requirements-pip.lock

COPY README.md LICENSE NOTICE THIRD_PARTY_NOTICES /srv/
COPY app /srv/app
COPY VibeVoice /srv/VibeVoice
COPY voices /srv/voices
RUN pip install --no-cache-dir --no-deps --no-build-isolation /srv
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

EXPOSE 8080
HEALTHCHECK --interval=30s --start-period=1800s CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=5)"
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD []
