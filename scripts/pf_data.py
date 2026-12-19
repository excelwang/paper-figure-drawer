"""Read local tables without implicit conversion, omission or aggregation."""

import csv
import hashlib
import io
import math
from collections import Counter
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, allowed, where):
    require(isinstance(obj, dict), f"{where} must be a JSON object")
    extra = set(obj).difference(allowed)
    require(not extra, f"{where}: unsupported fields {sorted(extra)}")


def number(value, where):
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{where}: expected a finite number, found {value!r}") from None
    require(not isinstance(value, bool) and math.isfinite(x), f"{where}: non-finite or invalid number")
    return x


def load_table(path, sheet=None):
    path = Path(path)
    ext = path.suffix.lower()
    raw = path.read_bytes()
    if ext == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
        try:
            if sheet is None:
                require(len(book.sheetnames) == 1, f"{path.name}: specify sheet from {book.sheetnames}")
                sheet = book.sheetnames[0]
            require(sheet in book.sheetnames, f"{path.name}: no sheet named {sheet!r}")
            matrix = []
            for row in book[sheet].iter_rows():
                out = []
                for c in row:
                    if c.data_type in ("f", "e"):
                        raise ValueError(
                            f"{path.name} {sheet}!{c.coordinate}: formula or error. "
                            "Use a verified values-only export."
                        )
                    out.append("" if c.value is None else str(c.value).strip())
                matrix.append(out)
        finally:
            book.close()
        # Spreadsheets may carry trailing empty formatted columns.
        end = max((i + 1 for row in matrix for i, v in enumerate(row) if v), default=0)
        matrix = [r[:end] for r in matrix]
    else:
        require(ext in (".csv", ".tsv"), f"{path.name}: expected UTF-8 CSV, TSV or XLSX")
        require(sheet is None, "sheet is only valid for XLSX")
        stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
        matrix = [
            [v.strip() for v in row]
            for row in csv.reader(stream, delimiter="\t" if ext == ".tsv" else ",", strict=True)
        ]
    require(matrix and any(matrix[0]), f"{path.name}: missing header on first row")
    header = matrix[0]
    require(
        all(header) and len(set(header)) == len(header),
        f"{path.name}: header fields must be distinct and nonempty",
    )
    rows = []
    empty = 0
    for idx, values in enumerate(matrix[1:], 2):
        if not any(values):
            empty += 1
            continue
        require(len(values) == len(header), f"{path.name}: inconsistent column count at record {idx}")
        rows.append(dict(zip(header, values, strict=True)))
    require(rows, f"{path.name}: no data")
    return rows, {
        "file": path.name,
        "sheet": sheet,
        "sha256": digest(raw),
        "rows": len(rows),
        "empty_records": empty,
    }


def profile(path, sheet=None, key=None):
    rows, meta = load_table(path, sheet)
    stats = {}
    for field in rows[0]:
        data = [r[field] for r in rows if r[field]]
        col = {"nonempty": len(data), "blank": len(rows) - len(data), "distinct": len(set(data))}
        nums = []
        for value in data:
            try:
                nums.append(number(value, field))
            except ValueError:
                pass
        col["finite_numeric"] = len(nums)
        if nums:
            col.update(min_numeric=min(nums), max_numeric=max(nums))
        stats[field] = col
    meta["columns"] = stats
    if key:
        require(set(key) <= set(rows[0]), f"Unknown key field, available columns: {list(rows[0])}")
        counts = Counter(tuple(row[k] for k in key) for row in rows)
        meta["key"] = {
            "fields": key,
            "repeated_keys": sum(n > 1 for n in counts.values()),
            "extra_records": len(rows) - len(counts),
            "rows_with_blank_key": sum(n for v, n in counts.items() if "" in v),
        }
    return meta
