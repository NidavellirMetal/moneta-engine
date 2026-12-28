"""Follow a subcategory or a tag that changed its name into rules, templates, and the inbox."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.jobs.refresh import queue_open_batches
from moneta.models import Rule, SplitTemplate
from moneta.rules.actor import Actor
from moneta.rules.document import lock_ruleset
from moneta.rules.record import bump
from moneta.staging.renamed import follow_name


@dataclass(frozen=True)
class Rename:
    """The old name, the new one, and the note the history of a rule shows."""

    old: str
    new: str
    note: str


type _Named = dict[str, object]
type _Change = Callable[[_Named], _Named]


def rename_subcategory(db: DbSession, category_code: str, names: Rename, actor: Actor) -> None:
    """Point rules, templates, and kept rows at another subcategory of the same category.

    Args:
        db: The session of the taxonomy change. The caller commits.
        category_code: The category both codes belong to.
        names: The old code and the new one.
        actor: Who made the change, and when.
    """

    def change(part: _Named) -> _Named:
        if (part.get("category_code"), part.get("subcategory_code")) != (category_code, names.old):
            return part
        return {**part, "subcategory_code": names.new}

    _follow(db, change, names.note, actor)


def rename_tag(db: DbSession, names: Rename, actor: Actor) -> None:
    """Point rules, templates, and kept rows at the new name of a tag. Its case does not matter.

    Args:
        db: The session of the tag change. The caller commits.
        names: The old name and the new one.
        actor: Who made the change, and when.
    """
    old = names.old.lower()

    def change(part: _Named) -> _Named:
        tags = part.get("tags")
        if not isinstance(tags, list) or old not in map(_lowered, tags):
            return part
        return {**part, "tags": [names.new if _lowered(tag) == old else tag for tag in tags]}

    _follow(db, change, names.note, actor)


def _follow(db: DbSession, change: _Change, note: str, actor: Actor) -> None:
    """Rewrite what names the old value, and propose the waiting rows again."""
    follow_name(db, change)
    lock_ruleset(db)
    for rule in db.scalars(select(Rule).where(Rule.archived_at.is_(None)).order_by(Rule.id)):
        action = change(rule.action)
        if action != rule.action:
            rule.action = action
            bump(db, rule, actor, note, "update")
    for template in db.scalars(select(SplitTemplate).order_by(SplitTemplate.id)):
        parts = [change(part) if isinstance(part, dict) else part for part in template.parts]
        if parts != template.parts:
            template.parts = parts
    queue_open_batches(db, actor.now)


def _lowered(tag: object) -> str:
    """Return a tag as the database compares it."""
    return str(tag).lower()
