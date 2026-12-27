"""Each main list has an index in its own order."""

from sqlalchemy import event, text

from auth_support import database
from moneta.staging.review import RowFilter, RowFlags, RowQuery, list_rows


def test_the_inbox_of_every_status_reads_its_index() -> None:
    """With scans and sorts switched off, only an index in list order can serve the page."""
    seen: list[tuple[str, dict[str, object]]] = []

    def keep(
        _conn: object,
        _cursor: object,
        statement: str,
        parameters: dict[str, object],
        *_rest: object,
    ) -> None:
        """Remember the statement the list sends."""
        seen.append((statement, parameters))

    chosen = RowFilter(RowQuery(None, (), None), RowFlags(None, (), None, None, None))
    with database() as db:
        conn = db.connection()
        event.listen(conn, "before_cursor_execute", keep)
        list_rows(db, chosen, None, 50)
        event.remove(conn, "before_cursor_execute", keep)
        for setting in ("enable_seqscan", "enable_sort", "enable_hashjoin", "enable_mergejoin"):
            db.execute(text(f"SET LOCAL {setting} = off"))
        statement, parameters = seen[0]
        plan = conn.exec_driver_sql("EXPLAIN " + statement, parameters)
        assert "ix_import_row_value_date_id" in "\n".join(row[0] for row in plan)
