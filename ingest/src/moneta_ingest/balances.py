"""Running-balance warnings. A mismatch does not reject the file."""

from itertools import pairwise

from moneta_contracts.statements import ParsedLine, StatementNote


def balance_notes(lines: list[ParsedLine]) -> list[StatementNote]:
    """Compare each balance with the previous balance plus the amount.

    A file that lists the newest line first is read from the end.

    Returns:
        One note per row that does not continue the running balance.
    """
    backwards = bool(lines) and lines[0].booking_date > lines[-1].booking_date
    ordered = lines[::-1] if backwards else lines
    return [
        StatementNote(code="balance_mismatch", row=line.row_no)
        for before, line in pairwise(ordered)
        if _breaks(before, line)
    ]


def has_balances(lines: list[ParsedLine]) -> bool:
    """Return whether two neighbouring lines state a balance, so that one can be checked.

    Returns:
        True when at least one comparison can be made.
    """
    return any(
        before.balance_after_minor is not None and line.balance_after_minor is not None
        for before, line in pairwise(lines)
    )


def _breaks(before: ParsedLine, line: ParsedLine) -> bool:
    """Return whether both balances are stated and the second does not follow."""
    previous, balance = before.balance_after_minor, line.balance_after_minor
    if previous is None or balance is None:
        return False
    return balance != previous + line.amount_minor
