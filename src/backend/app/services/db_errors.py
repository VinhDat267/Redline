import re

from sqlalchemy.exc import IntegrityError


def is_unique_constraint_violation(
    exc: IntegrityError,
    *,
    constraint_name: str,
    table_name: str,
    columns: tuple[str, ...],
) -> bool:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    diag_constraint = getattr(diag, "constraint_name", None)
    if diag_constraint:
        return diag_constraint == constraint_name

    message = str(orig or exc)
    if re.search(rf"(?<![A-Za-z0-9_]){re.escape(constraint_name)}(?![A-Za-z0-9_])", message):
        return True

    lower_message = message.lower()
    prefix = "unique constraint failed:"
    if prefix in lower_message:
        failed_part = lower_message.split(prefix, 1)[1].split("\n", 1)[0]
        failed_columns = {col.strip() for col in failed_part.split(",") if col.strip()}
        expected_columns = {f"{table_name}.{col}".lower() for col in columns}
        return failed_columns == expected_columns

    return False
