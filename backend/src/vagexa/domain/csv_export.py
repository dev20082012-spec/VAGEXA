"""CSV cells that a spreadsheet must not execute."""

FORMULA_PREFIXES = ("=", "+", "-", "@")


def csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text[:1] in FORMULA_PREFIXES:
        return "'" + text
    return text
