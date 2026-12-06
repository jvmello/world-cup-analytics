from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from webapp.main import create_app


class FakeGoldPayloadsForReview:
    """Minimal double for GoldPayloadRepository — only the identity-review
    surface is under test here, so it implements just the two methods that
    surface calls, never touching real Postgres."""

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.decisions: list[tuple[int, str, str]] = []

    def list_identity_link_candidates(self, status: str = "pending") -> list[dict[str, Any]]:
        return [item for item in self.items if item["status"] == status]

    def decide_identity_link(self, link_id: int, decision: str, *, reviewed_by: str) -> dict[str, Any] | None:
        for item in self.items:
            if item["id"] == link_id:
                item["status"] = decision
                self.decisions.append((link_id, decision, reviewed_by))
                return {"id": link_id, "status": decision, "reviewed_by": reviewed_by}
        return None


def _sample_items() -> list[dict[str, Any]]:
    return [
        {
            "id": 1, "status": "pending", "match_score": 1.0, "match_reason": "apelido",
            "player_a": {"internal_id": 32, "display_name": "Lionel Messi", "source": "thestatsapi", "editions": []},
            "player_b": {"internal_id": 3023, "display_name": "Lionel Andrés Messi Cuccittini", "source": "statsbomb", "editions": []},
        },
    ]


def _client(tmp_path: Path, **overrides: Any) -> TestClient:
    static = Path(__file__).parents[1] / "webapp/static"
    return TestClient(create_app(data_root=tmp_path / "data", static_dir=static, **overrides))


def test_identity_review_is_disabled_by_default(tmp_path: Path) -> None:
    client = _client(tmp_path, gold_payload_repository=FakeGoldPayloadsForReview(_sample_items()))
    assert client.get("/api/admin/identity-links").status_code == 404
    assert client.put("/api/admin/identity-links/1", json={"decision": "confirmed"}).status_code == 404
    assert client.get("/static/identity-review.html").status_code == 404
    assert client.get("/static/identity-review.js").status_code == 404
    assert client.get("/identity-review").status_code == 404
    # the public surface and the (separately, already off) old admin panel are unaffected
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/admin/players").status_code == 404


def test_identity_review_requires_the_admin_key_when_configured(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        identity_review_enabled=True,
        admin_api_key="secret-key",
        gold_payload_repository=FakeGoldPayloadsForReview(_sample_items()),
    )
    assert client.get("/api/admin/identity-links").status_code == 401
    assert client.get("/api/admin/identity-links", headers={"X-Admin-Key": "wrong"}).status_code == 401
    ok = client.get("/api/admin/identity-links", headers={"X-Admin-Key": "secret-key"})
    assert ok.status_code == 200
    assert len(ok.json()["items"]) == 1


def test_identity_review_lists_pending_and_confirms_a_candidate(tmp_path: Path) -> None:
    repo = FakeGoldPayloadsForReview(_sample_items())
    client = _client(tmp_path, identity_review_enabled=True, admin_api_key="secret-key", gold_payload_repository=repo)
    headers = {"X-Admin-Key": "secret-key", "X-Admin-Actor": "jvmello"}

    pending = client.get("/api/admin/identity-links?status=pending", headers=headers).json()
    assert [item["id"] for item in pending["items"]] == [1]

    put = client.put("/api/admin/identity-links/1", headers=headers, json={"decision": "confirmed"})
    assert put.status_code == 200
    assert put.json()["status"] == "confirmed"
    assert repo.decisions == [(1, "confirmed", "jvmello")]

    pending_after = client.get("/api/admin/identity-links?status=pending", headers=headers).json()
    assert pending_after["items"] == []
    confirmed_after = client.get("/api/admin/identity-links?status=confirmed", headers=headers).json()
    assert [item["id"] for item in confirmed_after["items"]] == [1]


def test_identity_review_rejects_an_invalid_decision(tmp_path: Path) -> None:
    repo = FakeGoldPayloadsForReview(_sample_items())
    client = _client(tmp_path, identity_review_enabled=True, admin_api_key="secret-key", gold_payload_repository=repo)
    headers = {"X-Admin-Key": "secret-key"}
    response = client.put("/api/admin/identity-links/1", headers=headers, json={"decision": "maybe"})
    assert response.status_code == 422
    assert repo.decisions == []


def test_identity_review_404s_for_an_unknown_link_id(tmp_path: Path) -> None:
    repo = FakeGoldPayloadsForReview(_sample_items())
    client = _client(tmp_path, identity_review_enabled=True, admin_api_key="secret-key", gold_payload_repository=repo)
    response = client.put("/api/admin/identity-links/999", headers={"X-Admin-Key": "secret-key"}, json={"decision": "confirmed"})
    assert response.status_code == 404
