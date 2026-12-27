"""Answers of the account routes."""

from datetime import date

from moneta.schemas.base import Page, View


class AccountView(View):
    """An account. Of its number only the last four characters are kept in the clear.

    They and `settlement_merchant_key` are null until a confirmed line sets them.
    """

    id: str
    name: str
    kind: str
    institution: str
    currency: str
    default_scope_id: str | None
    identifier_last4: str | None
    closed_on: date | None
    settlement_merchant_key: str | None


class AccountPage(Page[AccountView]):
    """One page of accounts."""
