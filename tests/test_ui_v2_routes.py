"""Every /api/v2 route that names a book, job, voice or person is in a route matrix that checks a stranger gets 404."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import test_ui_clips as clips  # noqa: E402
import test_ui_guest_terms as terms  # noqa: E402
import test_ui_listen as listen  # noqa: E402
import test_ui_remake as remakes  # noqa: E402
import test_ui_v2_books as books  # noqa: E402
import test_ui_v2_cast as cast  # noqa: E402
import test_ui_v2_jobs as jobs  # noqa: E402
import test_ui_v2_people as people  # noqa: E402
import test_ui_v2_voices as voices  # noqa: E402
import test_ui_voice_checks as voice_checks  # noqa: E402
from starlette.routing import Route  # noqa: E402

from folivox.ui.app import create_app  # noqa: E402

# (a path the matrix requests, with an id in place of each parameter; its (method, suffix) rows)
MATRICES = [("/api/v2/books/x", books.ROUTES),
            ("/api/v2/clips/x", clips.CLIP_ROUTES),
            ("/api/v2/jobs/x", jobs.JOB_ROUTES),
            ("/api/v2/jobs/x", [(m, s.format(key="0123456789abcdef")) for m, s in listen.LISTEN_ROUTES]),
            ("/api/v2/voices/x", [(m, s) for m, s, _ in voices.VOICE_ROUTES]),
            ("/api/v2/voices/x", voice_checks.CHECK_ROUTES),
            ("/api/v2/voices/checks/x", voice_checks.DRAFT_ROUTES),
            ("/api/v2/voices/design/x", [(m, s) for m, s, _ in voices.DESIGN_ROUTES]),
            ("/api/v2/people/x", [(m, s) for m, s, _ in people.PEOPLE_ROUTES]),
            ("/api/v2/remakes/x", remakes.REMAKE_ROUTES),
            ("/api/v2/terms/x", terms.TERMS_ROUTES),
            ("/api/v2/books/x", [(m, s) for m, s, _ in cast.CAST_ROUTES + cast.RUN_ROUTES]),
            ("/api/v2/kept-voices/fish/x", cast.KEPT_ROUTES)]


def test_every_v2_route_with_an_id_is_in_a_404_matrix(tmp_path):
    app = create_app(token="network-token-0123456789", port=8765, data_dir=tmp_path / "ui", network=True)
    covered = [(m, base + suffix) for base, rows in MATRICES for m, suffix in rows]
    missing = []
    for route in app.routes:
        if not isinstance(route, Route) or not route.path.startswith("/api/v2/") or not route.param_convertors:
            continue
        for method in sorted(route.methods - {"HEAD"}):
            if not any(m == method and route.path_regex.match(path) for m, path in covered):
                missing.append(f"{method} {route.path}")
    assert missing == []
