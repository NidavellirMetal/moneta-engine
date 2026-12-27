"""A saved column mapping reads a CSV that the built-in layout does not."""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete

from auth_support import csrf, database
from import_support import _CSV, _batches, _household
from json_support import document
from ledger_support import call, code_of
from moneta.models import ImportBatch, ImportProfile
from moneta.schemas.reference import ProfileView
from report_support import kept
from staging_flow import _rows

_OTHER = (
    b"Extracto sintetico\n"
    b"Dia|Valor em|Texto|Debito|Credito\n"
    b"2024-02-01|2024-02-02|COMPRA LOJA UM|12.30|\n"
    b"2024-02-03|2024-02-03|DEVOLUCAO LOJA UM||4.00\n"
)
_OPTIONS: dict[str, object] = {
    "delimiter": "|",
    "encoding": "utf-8",
    "skip_rows": 1,
    "header_row": True,
    "columns": {
        "booking_date": "Dia",
        "value_date": "Valor em",
        "description": "Texto",
        "debit": "Debito",
        "credit": "Credito",
    },
    "date_format": "%Y-%m-%d",
    "decimal_separator": ".",
    "thousands_separator": "",
    "amount_sign": "as_is",
    "default_currency": "EUR",
}
_OLD = {"date": "Dia", "description": "Texto", "amount": "Valor", "sign": "signed"}


def test_a_saved_mapping_reads_other_columns(account: tuple[TestClient, str]) -> None:
    """The rows are staged with the signed amounts, and the batch names the mapping."""
    with _household(account) as (client, _name, account_id):
        profile_id = _profile(client, _OPTIONS)
        status, text = _send(client, account_id, _OTHER, profile_id=profile_id)
        assert status == 201, text
        batch = str(document(text)["id"])
        assert sorted(_amounts(client, batch)) == [-1230, 400]
        with database() as db:
            row = db.get_one(ImportBatch, UUID(batch))
            assert (str(row.profile_id), row.detected_type) == (profile_id, "generic_csv")


def test_without_a_mapping_the_same_file_is_refused(account: tuple[TestClient, str]) -> None:
    """The built-in layout does not guess the columns."""
    with _household(account) as (client, _name, account_id):
        status, text = _send(client, account_id, _OTHER)
        assert status == 422, text


def test_a_file_the_mapping_does_not_fit_is_a_mismatch(account: tuple[TestClient, str]) -> None:
    """Other columns, a PDF, a workbook, and a mapping that reaches no line."""
    with _household(account) as (client, _name, account_id):
        named = _profile(client, _OPTIONS)
        numbered = _profile(client, _OPTIONS | {"header_row": False, "columns": _beyond()})
        for data, profile_id in (
            (_CSV.encode(), named),
            (b"%PDF-1.7 synthetic", named),
            (bytes.fromhex("D0CF11E0A1B11AE1"), named),
            (b"\xff\xfe|x\n", named),
            (_OTHER, numbered),
        ):
            status, text = _send(client, account_id, data, profile_id=profile_id)
            assert (status, code_of(text)) == (422, "profile_mismatch"), data


def test_a_stored_mapping_of_another_shape_is_a_mismatch(account: tuple[TestClient, str]) -> None:
    """An old options document, and a mapping saved for another parser."""
    with _household(account) as (client, _name, account_id):
        for parser, options in (("generic_csv", _OLD), ("xls", _OPTIONS)):
            profile_id = _stored(parser, dict(options))
            status, text = _send(client, account_id, _OTHER, profile_id=profile_id)
            assert (status, code_of(text)) == (422, "profile_mismatch"), parser


def test_an_unknown_or_malformed_mapping_is_refused(account: tuple[TestClient, str]) -> None:
    """A missing profile is not found, and only a UUID names one."""
    with _household(account) as (client, _name, account_id):
        status, text = _send(client, account_id, _OTHER, profile_id=str(uuid4()))
        assert (status, code_of(text)) == (404, "not_found")
        for extra in ({"profile_id": "nope"}, {"other": "x"}):
            status, text = _send(client, account_id, _OTHER, **extra)
            assert (status, code_of(text)) == (422, "invalid_body"), extra


def test_a_csv_mapping_that_cannot_read_is_not_saved(account: tuple[TestClient, str]) -> None:
    """The shape the parser takes is checked when the profile is created."""
    with _household(account) as (client, _name, _account_id):
        body = _draft("generic_csv", dict(_OLD))
        status, text = call(client, "POST", "/api/v1/import-profiles", body)
        assert (status, code_of(text)) == (422, "invalid_body")


def test_a_mapping_is_replaced_and_deleted(account: tuple[TestClient, str]) -> None:
    """The imports that were read with it stay."""
    with _household(account) as (client, _name, account_id):
        profile_id = _profile(client, _OPTIONS)
        path = f"/api/v1/import-profiles/{profile_id}"
        body = _draft("generic_csv", _OPTIONS)
        status, text = call(client, "PUT", path, {**body, "account_id": account_id})
        assert status == 200, text
        saved = ProfileView.model_validate_json(text)
        assert (saved.id, saved.code, saved.account_id) == (profile_id, body["code"], account_id)
        assert _send(client, account_id, _OTHER, profile_id=profile_id)[0] == 201
        sent = [call(client, "DELETE", path)[0], call(client, "DELETE", path)[0]]
        assert [*sent, call(client, "PUT", path, body)[0]] == [204, 404, 404]
        assert _batches(account_id) == 1


def _beyond() -> dict[str, str]:
    """Name columns by number, past the end of every row."""
    return {"booking_date": "20", "value_date": "21", "description": "22", "amount": "23"}


def _draft(parser: str, options: dict[str, object]) -> dict[str, object]:
    """A profile request with a new code.

    Returns:
        The body.
    """
    code = f"p{uuid4().hex[:8]}"
    return {"code": code, "name": "Banco", "parser": parser, "options": options}


def _profile(client: TestClient, options: dict[str, object]) -> str:
    """Save a CSV mapping through the API.

    Returns:
        Its id.
    """
    body = _draft("generic_csv", options)
    status, text = call(client, "POST", "/api/v1/import-profiles", body)
    assert status == 201, text
    assert document(text)["options"] == options
    return str(document(text)["id"])


def _stored(parser: str, options: dict[str, object]) -> str:
    """Write a profile row as an earlier release could have.

    Returns:
        Its id.
    """
    with database() as db:
        row = ImportProfile(code=f"p{uuid4().hex[:8]}", name="Old", parser=parser, options=options)
        db.add(row)
        db.flush()
        return str(row.id)


def _send(client: TestClient, account_id: str, data: bytes, **fields: str) -> tuple[int, str]:
    """Upload one file with extra form fields.

    Returns:
        The status code and the response text.
    """
    sent = client.post(
        "/api/v1/imports",
        data={"account_id": account_id, **fields},
        files={"file": ("mov.csv", data, "text/csv")},
        headers=csrf(client),
    )
    return int(sent.status_code), str(sent.text)


def _amounts(client: TestClient, batch_id: str) -> list[int]:
    """Read the staged amounts.

    Returns:
        The minor units of each row.
    """
    found = []
    for row in _rows(client, batch_id):
        parsed = row["parsed"]
        assert isinstance(parsed, dict)
        found.append(int(parsed["amount_minor"]))
    return found


def test_a_mapping_of_another_account_is_a_mismatch(account: tuple[TestClient, str]) -> None:
    """A saved mapping bound to one account does not read a file of another."""
    with kept(account) as (client, _name, checking, cash):
        draft = _draft("generic_csv", _OPTIONS) | {"account_id": cash}
        status, text = call(client, "POST", "/api/v1/import-profiles", draft)
        assert status == 201, text
        profile_id = str(document(text)["id"])
        try:
            status, text = _send(client, checking, _OTHER, profile_id=profile_id)
            assert (status, code_of(text)) == (422, "profile_mismatch")
        finally:
            _forget(profile_id)


def _forget(profile_id: str) -> None:
    """Delete a profile, so that its account can go."""
    with database() as db:
        db.execute(delete(ImportProfile).where(ImportProfile.id == UUID(profile_id)))
