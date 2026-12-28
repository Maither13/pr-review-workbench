from csv_line import parse_csv_line


def test_simple_and_quoted_commas():
    assert parse_csv_line('alice,"San Francisco, CA",42') == ["alice", "San Francisco, CA", "42"]


def test_escaped_double_quotes_and_empty_cells():
    assert parse_csv_line('"He said ""hi""", ,""') == ['He said "hi"', " ", ""]


def test_bulk_rows_verbose_diagnostics():
    # Emit rich failure context across 40 rows to also exercise sandbox log trimming (>4000 chars).
    rows = [
        (f'id_{i},"city_{i}, region_{i}","quote ""v{i}"""', [f"id_{i}", f"city_{i}, region_{i}", f'quote "v{i}"'])
        for i in range(40)
    ]
    mismatches = []
    for raw, expected in rows:
        got = parse_csv_line(raw)
        if got != expected:
            mismatches.append(f"RAW={raw} | EXPECTED={expected} | GOT={got}")
    assert not mismatches, "\n".join(mismatches)
