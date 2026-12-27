"""List rules. The cursor follows id. Priority is a field on each item."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import String, cast, or_, select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql import Select

from moneta.models import Rule, RuleLint

Origin = Literal["manual", "from_transaction", "suggestion", "imported"]


@dataclass(frozen=True)
class RuleFilter:
    """The filters a rule list accepts."""

    q: str | None = None
    group_id: UUID | None = None
    enabled: bool | None = None
    archived: bool = False
    lint_code: str | None = None
    origin: Origin | None = None


def query(db: DbSession, parsed: UUID | None, limit: int, chosen: RuleFilter) -> list[Rule]:
    """Return one extra rule so the page can name its cursor.

    Returns:
        The rules.
    """
    stmt = _narrow(select(Rule), chosen)
    if parsed is not None:
        stmt = stmt.where(Rule.id > parsed)
    return list(db.scalars(stmt.order_by(Rule.id).limit(limit + 1)))


def _narrow(stmt: Select[tuple[Rule]], chosen: RuleFilter) -> Select[tuple[Rule]]:
    """Apply the equality filters.

    Returns:
        The statement.
    """
    if chosen.archived:
        stmt = stmt.where(Rule.archived_at.is_not(None))
    else:
        stmt = stmt.where(Rule.archived_at.is_(None))
    if chosen.group_id is not None:
        stmt = stmt.where(Rule.group_id == chosen.group_id)
    if chosen.enabled is not None:
        stmt = stmt.where(Rule.enabled.is_(chosen.enabled))
    if chosen.origin is not None:
        stmt = stmt.where(Rule.origin == chosen.origin)
    return _search(stmt, chosen)


def _search(stmt: Select[tuple[Rule]], chosen: RuleFilter) -> Select[tuple[Rule]]:
    """Apply the text and lint filters.

    Returns:
        The statement.
    """
    if chosen.lint_code is not None:
        codes = select(RuleLint.rule_id).where(RuleLint.code == chosen.lint_code)
        stmt = stmt.where(Rule.id.in_(codes))
    if chosen.q:
        needle = _like(chosen.q)
        stmt = stmt.where(
            or_(
                Rule.name.ilike(needle, escape="\\"),
                cast(Rule.match, String).ilike(needle, escape="\\"),
            )
        )
    return stmt


def _like(text: str) -> str:
    """Escape a search and wrap it for ILIKE.

    Returns:
        The pattern.
    """
    cleaned = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{cleaned}%"
