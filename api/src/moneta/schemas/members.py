"""Answers of the member routes."""

from moneta.schemas.base import Page, View


class MemberView(View):
    """A household member. `kind` is `adult` or `child` today.

    `pays_joint` marks the adult who pays the joint bills. At most one member has it, and the
    settlement needs it to know who owes whom.
    """

    id: str
    display_name: str
    kind: str
    is_settlement_party: bool
    pays_joint: bool
    active: bool


class MemberPage(Page[MemberView]):
    """One page of members."""
