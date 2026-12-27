"""The saved column mapping of an upload. Reading it does not write."""

from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session as DbSession

from moneta.models import ImportProfile
from moneta_contracts.statements import CsvProfile

CSV_PARSER = "generic_csv"


def csv_profile(db: DbSession, profile_id: UUID, account_id: UUID) -> CsvProfile | str:
    """Read the mapping an upload names.

    A profile that 0.1.0 saved for CSV holds other keys, so it fits no file.

    Returns:
        The mapping, or a problem code.
    """
    row = db.get(ImportProfile, profile_id)
    if row is None:
        return "not_found"
    if row.parser != CSV_PARSER or row.account_id not in (None, account_id):
        return "profile_mismatch"
    try:
        return CsvProfile.model_validate(row.options)
    except ValidationError:
        return "profile_mismatch"
