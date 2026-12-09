"""Permanent numbering for administrative case records, not case contents."""


REFERENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS case_reference_counters (
    year INTEGER PRIMARY KEY, last_number BIGINT NOT NULL CHECK(last_number >= 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cases_reference_new ON cases(reference)
    WHERE reference LIKE 'EE-%-N%'
"""


def merge_counter(db, year, number):
    """Inside restore transaction: keep the greatest issued number."""
    db.run_in_tx(
        "INSERT INTO case_reference_counters(year,last_number) VALUES (?,?) "
        "ON CONFLICT(year) DO UPDATE SET last_number=CASE "
        "WHEN excluded.last_number > case_reference_counters.last_number "
        "THEN excluded.last_number ELSE case_reference_counters.last_number END",
        (year, number))


def reserve_reference(db, year: int) -> str:
    # Separate namespace: old COUNT-based numbers may have been deleted without
    # a recoverable record. Never issue one of those numbers again.
    with db.tx():
        while True:
            row = db.run_in_tx(
                "INSERT INTO case_reference_counters(year,last_number) VALUES (?,1) "
                "ON CONFLICT(year) DO UPDATE SET last_number=case_reference_counters.last_number+1 "
                "RETURNING last_number", (year,)).fetchone()
            ref = f"EE-{year}-N{int(row[0] if db.dialect == 'sqlite' else row['last_number']):04d}"
            if db.run_in_tx("SELECT 1 FROM cases WHERE reference=?", (ref,)).fetchone() is None:
                return ref


def duplicate_report(db) -> dict:
    # No titles, case contents or export rewrites. One read snapshot.
    rows = db.all("SELECT id,reference FROM cases WHERE reference IN "
                  "(SELECT reference FROM cases GROUP BY reference HAVING COUNT(*)>1) "
                  "ORDER BY reference,id")
    groups = {}
    for row in rows:
        groups.setdefault(row['reference'], []).append(row['id'])
    return {"status": "review_required" if groups else "no_current_duplicates",
            "duplicates": [{"reference": ref, "case_ids": ids} for ref, ids in groups.items()],
            "existing_numbers_changed": False,
            "historical_deleted_numbers_complete": False,
            "new_format": "EE-YYYY-Nnnnn"}
