"""The tag, alias, profile, and legacy answers, read through their declared shapes."""

import json
from collections.abc import Mapping
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import BaseModel

from auth_support import csrf, sign_in
from moneta.schemas.reference import (
    AliasPage,
    AliasView,
    AppliedView,
    LegacyPage,
    LegacyView,
    ProfilePage,
    ProfileView,
    TagPage,
    TagView,
)
from report_support import answer

_OPTIONS: dict[str, object] = {
    "sheet": 1,
    "ratio": 1.5,
    "on": True,
    "none": None,
    "deep": [{"name": "um"}, 2],
}


def test_a_tag_is_listed_as_it_was_saved(account: tuple[TestClient, str]) -> None:
    """The page holds the tag that the create answered."""
    client = _signed(account)
    body = {"name": f"trip-{uuid4().hex[:8]}", "kind": "trip"}
    tag = _sent(client, "/api/v1/tags", body, TagView)
    assert (tag.name, tag.kind) == (body["name"], "trip")
    page = answer(client, "/api/v1/tags?limit=200", TagPage)
    assert [item for item in page.items if item.id == tag.id] == [tag]


def test_an_alias_keeps_its_priority(account: tuple[TestClient, str]) -> None:
    """The pattern is sent back as it was written."""
    client = _signed(account)
    body = {"pattern": f"LOJA {uuid4().hex[:8]}", "canonical": "Loja Teste", "priority": 7}
    alias = _sent(client, "/api/v1/merchant-aliases", body, AliasView)
    assert (alias.pattern, alias.canonical) == (body["pattern"], "Loja Teste")
    assert (alias.priority, alias.is_regex) == (7, False)
    page = answer(client, "/api/v1/merchant-aliases?limit=200", AliasPage)
    assert alias in page.items
    removed = client.delete(f"/api/v1/merchant-aliases/{alias.id}", headers=csrf(client))
    assert removed.status_code == 204


def test_profile_options_keep_their_types(account: tuple[TestClient, str]) -> None:
    """A number stays a number and a boolean stays a boolean."""
    client = _signed(account)
    body = {"code": f"p{uuid4().hex[:8]}", "name": "Banco", "parser": "xls", "options": _OPTIONS}
    profile = _sent(client, "/api/v1/import-profiles", body, ProfileView)
    assert (profile.code, profile.parser, profile.account_id) == (body["code"], "xls", None)
    assert _text(profile.options) == _text(_OPTIONS)
    page = answer(client, "/api/v1/import-profiles?limit=200", ProfilePage)
    assert profile in page.items


def test_a_legacy_label_is_applied(account: tuple[TestClient, str]) -> None:
    """A mapping with a subcategory is marked, and the page says so."""
    client = _signed(account)
    subcategory = _subcategory(client)
    body = {"legacy_category": "Casa", "legacy_label": f"label-{uuid4().hex[:8]}"}
    mapping = _sent(client, "/api/v1/legacy-label-map", body, LegacyView)
    assert (mapping.subcategory_id, mapping.tag_ids, mapping.applied) == (None, [], False)
    path = f"/api/v1/legacy-label-map/{mapping.id}"
    patched = client.patch(path, json={"subcategory_id": subcategory}, headers=csrf(client))
    assert LegacyView.model_validate_json(patched.content).subcategory_id == subcategory
    marked = client.post("/api/v1/legacy-label-map:apply", headers=csrf(client))
    assert AppliedView.model_validate_json(marked.content).applied >= 1
    page = answer(client, "/api/v1/legacy-label-map?limit=200", LegacyPage)
    assert [item.applied for item in page.items if item.id == mapping.id] == [True]


def _signed(account: tuple[TestClient, str]) -> TestClient:
    """Sign in.

    Returns:
        The client.
    """
    client, username = account
    sign_in(client, username)
    return client


def _sent[T: BaseModel](
    client: TestClient, path: str, body: Mapping[str, object], model: type[T]
) -> T:
    """Create one row.

    Returns:
        The answer its route declares.
    """
    sent = client.post(path, json=body, headers=csrf(client))
    assert sent.status_code == 201, sent.text
    return model.model_validate_json(sent.content)


def _subcategory(client: TestClient) -> str:
    """Add a subcategory under the first category.

    Returns:
        Its id.
    """
    category = client.get("/api/v1/categories", params={"limit": 200}).json()["items"][0]["id"]
    body = {"code": f"s{uuid4().hex[:6]}", "label": {"pt-PT": "Detalhe", "en": "Detail"}}
    sent = client.post(
        f"/api/v1/categories/{category}/subcategories", json=body, headers=csrf(client)
    )
    assert sent.status_code == 201, sent.text
    return str(sent.json()["id"])


def _text(value: object) -> str:
    """Render a JSON value so that 1, 1.0, and true differ.

    Returns:
        The text.
    """
    return json.dumps(value, sort_keys=True)
