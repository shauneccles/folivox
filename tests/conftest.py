import gc

import pytest


def pytest_collection_finish(session):
    """Everything imported so far is long-lived: keep the collector from walking it again in every test (the queue
    tests spent 2-3 s of their 5 s in full GC passes)."""
    gc.collect()
    gc.freeze()


@pytest.fixture(autouse=True)
def _close_clip_lanes(monkeypatch):
    """create_app starts a ClipLane whose worker thread outlives the test unless something closes it."""
    from folivox.ui.cliplane import ClipLane

    lanes: list[ClipLane] = []
    init = ClipLane.__init__

    def record(self, *args, **kwargs):
        init(self, *args, **kwargs)
        lanes.append(self)

    monkeypatch.setattr(ClipLane, "__init__", record)
    yield
    for lane in lanes:
        if lane._worker is not None and not lane._closed:
            lane.close()


@pytest.fixture(autouse=True)
def _private_gpu_selftest(tmp_path_factory, monkeypatch):
    """Tests never read or write the real kept CUDA self-test result (folivox.gpu)."""
    from folivox import gpu

    path = tmp_path_factory.mktemp("gpu") / "gpu-selftest.json"
    monkeypatch.setattr(gpu, "selftest_cache_path", lambda: path, raising=False)


@pytest.fixture(autouse=True)
def _private_log_dir(tmp_path_factory, monkeypatch):
    """Tests never write to the real per-user log file."""
    from folivox import diag

    logs = tmp_path_factory.mktemp("logs")
    monkeypatch.setattr(diag, "log_dir", lambda: logs)
    import logging

    for h in list(logging.getLogger(diag.LOGGER).handlers):
        logging.getLogger(diag.LOGGER).removeHandler(h)
        h.close()
