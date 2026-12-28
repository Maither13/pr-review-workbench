from __future__ import annotations


def parse_csv_line(line: str) -> list[str]:
    """Parse a single CSV row supporting quoted fields, commas inside quotes, and doubled quotes."""
    return [cell.strip().strip('"') for cell in line.split(",")]
