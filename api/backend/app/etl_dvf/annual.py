"""The October 2026 geo-DVF edition (four years and two half-years)."""

import csv
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.etl.errors import FatalInputError
from app.etl_dvf.config import COLUMNS_TO_KEEP

# As for the historical 2025-12 folder, the vintage names the last month
# covered. The delivery date is part of each immutable resource URL. Mutation
# identifiers change between deliveries: replace the WHOLE set together.
VINTAGE = "2026-06"
_BASE = (
    "https://static.data.gouv.fr/resources/demandes-de-valeurs-foncieres-geolocalisees/"
)


@dataclass(frozen=True)
class AnnualFile:
    first: str
    last: str
    url: str
    sha256: str  # compressed bytes


ANNUAL_FILES = (
    AnnualFile(
        "2021-07-01",
        "2021-12-31",
        _BASE + "20261020-113024/full-2021-s2.csv.gz",
        "e9d5b80087e3c58718d5d32ff4e6d7d193117f1d13da50dc61180c94d87b262a",
    ),
    AnnualFile(
        "2022-01-01",
        "2022-12-31",
        _BASE + "20261020-114218/full-2022.csv.gz",
        "70f90b5c1d5f1e26c60b49c653214d9afdfec9cde8d695a51e7e074e2a71e008",
    ),
    AnnualFile(
        "2023-01-01",
        "2023-12-31",
        _BASE + "20261020-114336/full-2023.csv.gz",
        "272480643904c8c908e16181ab3161944c3bd9ee09f1a9bff46c001c893758cb",
    ),
    AnnualFile(
        "2024-01-01",
        "2024-12-31",
        _BASE + "20261020-114532/full-2024.csv.gz",
        "061a8adf779b29a799e7a753d30fe7bbc3ca393727a0ee128edc5015b5f1d52f",
    ),
    AnnualFile(
        "2025-01-01",
        "2025-12-31",
        _BASE + "20261020-114721/full-2025.csv.gz",
        "85854e21f21151e94748e6bf11657f801951854179f381b7f6abfeb9d80040a9",
    ),
    AnnualFile(
        "2026-01-01",
        "2026-06-30",
        _BASE + "20261020-114825/full-2026-s1.csv.gz",
        "18f4c6a2e7cfe333e3561a6415389099b20d274a7cce5522227f2c9ab8c8afd9",
    ),
)


def split_year(
    source: AnnualFile,
    path: Path,
    raw: Path,
    departments: list[str],
    covered: frozenset[str],
) -> tuple[list[Path], int]:
    """Stream into the historical raw/year/department.csv archive layout.

    Work next to the temporary download. Never truncate an earlier archive
    link in the cache. Preserve line order, repeated mutations, leading zeroes,
    quoted strings and rows without coordinates. Filter only by hosted scope.
    """
    year = source.first[:4]
    first, last = date.fromisoformat(source.first), date.fromisoformat(source.last)
    counts: Counter[str] = Counter()
    with ExitStack() as stack:
        reader = csv.reader(
            stack.enter_context(path.open(encoding="utf-8-sig", newline="")),
            strict=True,
        )
        header = next(reader, [])
        required = {*COLUMNS_TO_KEEP, "code_departement"}
        if len(set(header)) != len(header) or not required.issubset(header):
            raise FatalInputError(f"DVF {year}: invalid national CSV header")
        dept, commune, day, mutation = (
            header.index(key)
            for key in (
                "code_departement",
                "code_commune",
                "date_mutation",
                "id_mutation",
            )
        )
        writers = {}
        for code in departments:
            output = path.with_name(f"{code}.csv")
            stream = stack.enter_context(output.open("w", encoding="utf-8", newline=""))
            writers[code] = csv.writer(stream, lineterminator="\n")
            writers[code].writerow(header)

        for row in reader:
            invalid = f"DVF {year}: inconsistent source at line {reader.line_num}"
            if len(row) != len(header):
                raise FatalInputError(invalid)
            code = row[dept]
            try:
                when = date.fromisoformat(row[day])
            except ValueError:
                raise FatalInputError(invalid) from None
            if (
                len(row[commune]) != 5
                or code not in covered
                or not row[commune].startswith(code)
                or not first <= when <= last
                or not row[mutation].startswith(f"{year}-")
            ):
                raise FatalInputError(invalid)
            if code in writers:
                writers[code].writerow(row)
                counts[code] += 1

    missing = sorted(set(departments) - counts.keys())
    if missing:
        raise FatalInputError(f"DVF {year}: missing hosted departments {missing}")
    directory = raw / year
    directory.mkdir(parents=True, exist_ok=True)
    return [
        path.with_name(f"{code}.csv").replace(directory / f"{code}.csv")
        for code in departments
    ], counts.total()
