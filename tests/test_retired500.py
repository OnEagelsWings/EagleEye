"""Die 14 versteckten Altseiten sind aus der ausgelieferten Anwendung entfernt (Bewertung: docs/verschlankung)."""
from __future__ import annotations

import pytest

from eagleeye.interfaces.web.app500 import create_workspace_app500
from eagleeye.interfaces.web.retired500 import RETIRED
from test_build471_local_ai import workspace  # noqa: F401  (fixture)
from test_build492_intel import csrf_session

ws = pytest.mark.parametrize("workspace", [create_workspace_app500], indirect=True)


def test_retirement_list_covers_all_old_pages_except_the_reused_provenance_check():
    assert sorted({page for page, _, _ in RETIRED}, key=int) == [str(n) for n in range(1, 18) if n != 15]


@ws
def test_no_retired_address_is_routed_and_nothing_links_to_them(workspace):
    app, client, user, case_id, *_ = workspace
    routed = {(m, getattr(r, "path", None)) for r in app.router.routes for m in (getattr(r, "methods", None) or ())}
    still = [(m, p) for _, m, p in RETIRED if (m, p) in routed]
    assert not still, still
    assert app.state.retired_routes >= len(RETIRED) - 5, "the routes really existed before and were taken out"
    csrf_session(workspace)
    for path in (f"/cases/{case_id}", f"/cases/{case_id}/operations", f"/cases/{case_id}/corporate", "/legacy",
                 f"/workbench/recovery?case_id={case_id}", f"/workbench/checkpoint489?case_id={case_id}", f"/cases/{case_id}/voice378",
                 f"/cases/{case_id}/public-money", f"/cases/{case_id}/tor-gateway", "/api/build370/tor-status"):
        assert client.get(path).status_code == 404, path
    menu = client.get("/workbench/report", params={"case_id": case_id}).text
    for gone in ("/legacy", "/workbench/recovery", "checkpoint489", "/operations", "voice378"):
        assert gone not in menu
    # was bleibt: Anmeldung, Gesundheitsprüfung, Büro, Belegprüfung, Darknet, TED
    assert client.get("/health").status_code == 200
    for path in ("/workbench/darknet", "/workbench/ted", "/provenance466"):
        assert client.get(path, params={"case_id": case_id}).status_code == 200, path
