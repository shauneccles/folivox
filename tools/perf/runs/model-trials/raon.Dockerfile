# syntax=docker/dockerfile:1.7
# Raon-OpenTTS-1B (KRAFTON) with its official inference code, krafton-ai/Raon-OpenTTS at commit
# 0dd28405c9348e9505c2a1c92a250cb3beffd950, for the 2026-12-02 owner-only model trial. The dependencies are pinned by
# raon-requirements.lock (uv pip compile of raon-requirements.in); torch 2.7.1 (CUDA 12.8) comes from the base image.
# Weights are mounted at run time, never baked in: model_520000.pt, config.yaml and vocab.txt from
# KRAFTON/Raon-OpenTTS-1B @ 42dcf596, and the 16 kHz HiFi-GAN generator.ckpt from speechbrain/tts-hifigan-libritts-16kHz.
#
# Build from a checkout of that commit as the context and this folder (tools/perf/runs/model-trials) as the "trials" context:
#   git clone https://github.com/krafton-ai/Raon-OpenTTS.git SRC && git -C SRC checkout 0dd28405c9348e9505c2a1c92a250cb3beffd950
#   nice -n 10 docker build -f tools/perf/runs/model-trials/raon.Dockerfile --build-context trials=tools/perf/runs/model-trials \
#     -t local/raon-trial:<content tag> SRC
# Licence: CC-BY-NC-4.0 weights (owner-only); Apache-2.0 code.
FROM pytorch/pytorch:2.7.1-cuda12.8-cudnn9-runtime@sha256:c16f4c749e2d9e96878875cdf6cc45cddda1d1a36fddd371dd6f2360f1b6e2a2

ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=trials raon-requirements.in raon-requirements.lock /opt/trial/
# Constraints: the lock's versions, except torch, torchaudio, triton and the nvidia-* CUDA wheels, which stay the base
# image's (2.7.1+cu128); pip freeze records the result.
RUN grep -E '^[A-Za-z0-9]' /opt/trial/raon-requirements.lock | grep -v -E '^(torch|torchaudio|triton|nvidia-[a-z0-9-]+)==' \
        > /opt/trial/lock-rest.txt && \
    python -m pip install --no-cache-dir -c /opt/trial/lock-rest.txt -r /opt/trial/raon-requirements.in && \
    python -c "import torch; assert torch.__version__ == '2.7.1+cu128', torch.__version__" && \
    python -m pip list --format=freeze > /opt/trial/pip-freeze.txt
COPY . /opt/raon
# the repository's pyproject names a build backend setuptools does not have (setuptools.backends._legacy), so the
# package is used from its source folder rather than installed
ENV PYTHONPATH=/opt/raon/src
RUN python -c "import f5_tts.infer.utils_infer, f5_tts.model"
COPY --from=trials raon_server.py raon_start.sh /opt/trial/
WORKDIR /opt/raon
# the weights are fetched at start into /w (raon_start.sh) or mounted there; nothing is baked in
EXPOSE 8080
HEALTHCHECK --interval=30s --start-period=1800s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/readyz', timeout=5)"
ENTRYPOINT ["/opt/trial/raon_start.sh"]
