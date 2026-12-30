import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harbourline_search.access import (
    IdentityMap,
    IdentityUnavailable,
    load_identity_map,
    resolve_bearer,
    validate_document_groups,
)
from harbourline_search.app import create_app
from harbourline_search.settings import load_settings
from sim.testing import SimulatorFixture


def _write_identities(path: Path, body: object) -> None:
    path.write_text(json.dumps(body), encoding="utf-8")


def _known_identities(path: Path) -> IdentityMap:
    _write_identities(
        path,
        {
            "groups": ["public", "finance", "operations"],
            "tokens": {
                "public-fixture-key": ["public"],
                "finance-fixture-key": ["finance"],
                "empty-fixture-key": [],
            },
        },
    )
    return load_identity_map(path)


def test_fixture_identity_map_loads_without_exposing_tokens() -> None:
    identity_map = load_identity_map()
    mapped_groups: list[tuple[str, ...]] = []

    assert identity_map.groups == {"public", "finance", "operations", "risk", "support"}
    assert repr(identity_map) == "IdentityMap(<redacted>)"
    for token, groups in identity_map._token_groups:
        assert resolve_bearer([f"Bearer {token}"], identity_map) == groups
        assert token not in repr(identity_map)
        mapped_groups.append(groups)
    assert sorted(mapped_groups) == [(), ("finance",), ("operations",), ("risk",), ("support",)]


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"groups": [], "tokens": {"key": []}},
        {"groups": ["public", "public"], "tokens": {"key": ["public"]}},
        {"groups": ["private"], "tokens": {"key": ["private"]}},
        {"groups": ["public"], "tokens": {"key": ["unknown"]}},
        {"groups": ["public"], "tokens": {"key": "public"}},
        {"groups": ["public"], "tokens": {"bad\u0001token": ["public"]}},
        {"groups": ["public"], "tokens": {}},
    ],
)
def test_invalid_identity_shapes_fail_closed(tmp_path: Path, body: object) -> None:
    path = tmp_path / "identities.json"
    _write_identities(path, body)

    with pytest.raises(IdentityUnavailable):
        load_identity_map(path)


def test_missing_and_duplicate_key_identity_files_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(IdentityUnavailable):
        load_identity_map(tmp_path / "missing.json")

    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text(
        '{"groups":["public"],"groups":["finance"],"tokens":{"key":[]}}',
        encoding="utf-8",
    )
    with pytest.raises(IdentityUnavailable):
        load_identity_map(duplicate)

    with pytest.raises(IdentityUnavailable):
        load_identity_map(tmp_path)


def test_deeply_nested_identity_json_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "nested.json"
    path.write_text("[" * 2_000 + "]" * 2_000, encoding="utf-8")

    with pytest.raises(IdentityUnavailable):
        load_identity_map(path)


def test_document_group_validator_is_nonempty_known_unique_and_canonical(tmp_path: Path) -> None:
    identity_map = _known_identities(tmp_path / "identities.json")

    assert validate_document_groups(identity_map, ["finance", "public"]) == ("finance", "public")
    for groups in ([], "public", ["unknown"], ["public", "public"], [None]):
        with pytest.raises(ValueError, match="^invalid_groups$"):
            validate_document_groups(identity_map, groups)


def test_bearer_resolution_is_case_insensitive_and_rejects_bad_or_duplicate_headers(
    tmp_path: Path,
) -> None:
    identity_map = _known_identities(tmp_path / "identities.json")

    assert resolve_bearer(["bEaReR public-fixture-key"], identity_map) == ("public",)
    assert resolve_bearer(["Bearer empty-fixture-key"], identity_map) == ()
    assert resolve_bearer([], identity_map) is None
    assert resolve_bearer(["Basic public-fixture-key"], identity_map) is None
    assert resolve_bearer(["Bearer public-fixture-key extra"], identity_map) is None
    assert resolve_bearer(["Bearer unknown-key"], identity_map) is None
    assert (
        resolve_bearer(["Bearer public-fixture-key", "Bearer finance-fixture-key"], identity_map)
        is None
    )


@pytest.mark.parametrize("route", ["/search", "/answer"])
def test_protected_routes_reject_missing_malformed_unknown_and_duplicate_credentials(
    tmp_path: Path, route: str
) -> None:
    identity_path = tmp_path / "identities.json"
    _known_identities(identity_path)
    with TestClient(create_app(identity_path=identity_path)) as client:
        missing = client.post(route, json={"query": "policy"})
        malformed = client.post(
            route, json={"query": "policy"}, headers={"Authorization": "Basic bad"}
        )
        unknown = client.post(
            route, json={"query": "policy"}, headers={"Authorization": "Bearer unknown"}
        )
        duplicate = client.post(
            route,
            json={"query": "policy"},
            headers=[
                ("authorization", "Bearer public-fixture-key"),
                ("authorization", "Bearer finance-fixture-key"),
            ],
        )

    assert [response.status_code for response in (missing, malformed, unknown, duplicate)] == [
        401,
        401,
        401,
        401,
    ]
    assert all(
        response.json()["error"]["code"] == "unauthorized"
        for response in (missing, malformed, unknown, duplicate)
    )


def test_known_token_passes_auth_and_identity_failure_is_internal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "missing-store"))
    settings = load_settings()
    identity_path = tmp_path / "identities.json"
    _known_identities(identity_path)
    with TestClient(create_app(identity_path=identity_path, settings=settings)) as client:
        authorized = client.post(
            "/search",
            json={"query": "policy"},
            headers={"Authorization": "Bearer finance-fixture-key"},
        )
    with TestClient(
        create_app(identity_path=tmp_path / "missing.json", settings=settings)
    ) as client:
        unavailable = client.post("/search", json={"query": "policy"})
        health = client.get("/health")
    with TestClient(create_app(identity_path=tmp_path, settings=settings)) as client:
        unreadable = client.post("/answer", json={"query": "policy"})
        healthy_without_file = client.get("/health")

    assert authorized.status_code == 500
    assert authorized.json()["error"]["code"] == "internal"
    assert unavailable.status_code == 500
    assert unavailable.json()["error"]["code"] == "internal"
    assert health.status_code == 200
    assert unreadable.status_code == 500
    assert unreadable.json()["error"]["code"] == "internal"
    assert healthy_without_file.status_code == 200


def test_invalid_credentials_do_not_call_model_service(
    tmp_path: Path, simulator: SimulatorFixture
) -> None:
    identity_path = tmp_path / "identities.json"
    _known_identities(identity_path)
    with TestClient(create_app(identity_path=identity_path)) as client:
        response = client.post(
            "/search",
            json={"query": "policy"},
            headers={"Authorization": "Bearer unknown"},
        )

    assert response.status_code == 401
    assert simulator.stats()["requests_total"] == 0
