"""Typed local input for the business intelligence star schema."""

import csv
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from random import Random
from typing import NamedTuple

from .mcp_sources import read_local_source

MAX_ROWS = 300_000
MAX_BYTES = 24 * 1024 * 1024
MAX_TOTAL_ROWS = 400_000
MAX_TOTAL_BYTES = 48 * 1024 * 1024
MAX_DAYS = 3660
Cell = int | str
Row = tuple[Cell, ...]


class BIError(ValueError):
    """A bounded, data-free reason for rejecting an input or project."""


class Table(NamedTuple):
    key: tuple[str, ...]
    columns: tuple[tuple[str, str], ...]


def table(key: str, **columns: str) -> Table:
    return Table(tuple(key.split()), tuple(columns.items()))


INPUTS = {
    "Product": table("ProductID", ProductID="int", Product="text", Category="text"),
    "Customer": table("CustomerID", CustomerID="int", Segment="text"),
    "Branch": table("BranchID", BranchID="int", Branch="text", Region="text"),
    "Campaign": table("CampaignID", CampaignID="int", Campaign="text", Channel="text"),
    "Sales": table(
        "OrderID",
        OrderID="int",
        Date="date",
        ProductID="int",
        CustomerID="int",
        BranchID="int",
        Units="int",
        Gross="int",
        Discount="int",
        Refund="int",
        COGS="int",
    ),
    "Expense": table("Date BranchID", Date="date", BranchID="int", Operating="int"),
    "Budget": table("Date BranchID", Date="date", BranchID="int", RevenueTarget="int"),
    "Marketing": table(
        "Date CampaignID",
        Date="date",
        CampaignID="int",
        Spend="int",
        AttributedRevenue="int",
        Acquired="int",
    ),
}
DERIVED = {
    "Calendar": table(
        "Date", Date="date", Year="int", Month="int", YearMonth="text", SalesComplete="int"
    ),
    "Scenario": table("ChangePct", ChangePct="int"),
    "Quality": table("TableName", TableName="text", Rows="int"),
    "Forecast": table(
        "YearMonth", YearMonth="text", EstimateMinor="int", LowerMinor="int", UpperMinor="int"
    ),
}
TABLES = {**INPUTS, **DERIVED}
SALES_CONTROL = table("Date", Date="date", ExpectedOrders="int")
# Facts point to dimensions; every filter flows only from the unique dimension end.
RELATIONSHIPS = (
    ("Sales", "Date", "Calendar"),
    ("Sales", "BranchID", "Branch"),
    ("Sales", "ProductID", "Product"),
    ("Sales", "CustomerID", "Customer"),
    ("Expense", "Date", "Calendar"),
    ("Expense", "BranchID", "Branch"),
    ("Budget", "Date", "Calendar"),
    ("Budget", "BranchID", "Branch"),
    ("Marketing", "Date", "Calendar"),
    ("Marketing", "CampaignID", "Campaign"),
)


def days(first: date, last: date) -> Iterator[date]:
    for offset in range((last - first).days + 1):
        yield first + timedelta(days=offset)


def csv_text(spec: Table, rows: Iterator[Row]) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([field for field, _ in spec.columns])
    writer.writerows(rows)
    return buffer.getvalue()


@dataclass(frozen=True)
class Dataset:
    rows: Mapping[str, tuple[Row, ...]]
    sales_control: Mapping[str, int] | None = None

    def records(self, name: str) -> Iterator[dict[str, Cell]]:
        columns = [field for field, _ in TABLES[name].columns]
        for row in self.rows.get(name, ()):
            yield dict(zip(columns, row, strict=True))

    @property
    def counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.rows.items()}


def order_counts(data: Dataset) -> Counter[str]:
    return Counter(str(row[1]) for row in data.rows["Sales"])


def confirmed_sales_days(data: Dataset) -> set[str]:
    observed = order_counts(data)
    return {
        day for day, expected in (data.sales_control or {}).items() if observed[day] == expected
    }


def sales_complete(data: Dataset) -> bool:
    control = data.sales_control
    if not control or set(control) != confirmed_sales_days(data):
        return False
    dates = sorted(control)
    return (
        order_counts(data).keys() <= control.keys()
        and len(dates) == (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days + 1
    )


def _cell(value: str, dtype: str) -> Cell:
    if not value or value != value.strip():
        raise BIError("missing_or_padded_value")
    if dtype == "int":
        if not value.isascii() or not value.isdecimal() or len(value) > 9:
            raise BIError("invalid_unsigned_integer")
        return int(value)
    if dtype == "date":
        if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
            raise BIError("invalid_iso_date")
    elif (
        len(value) > 100 or not value[0].isalnum() or any(not char.isprintable() for char in value)
    ):
        raise BIError("invalid_text_value")
    return value


def _parse(raw: bytes, spec: Table) -> tuple[Row, ...]:
    reader = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    names = [field for field, _ in spec.columns]
    if next(reader, []) != names:
        raise BIError("invalid_csv_header")
    key_indices = tuple(names.index(key) for key in spec.key)
    seen: set[Row] = set()
    rows: list[Row] = []
    for row in reader:
        if len(row) != len(names) or len(rows) == MAX_ROWS:
            raise BIError("csv_shape_or_row_limit")
        parsed = tuple(
            _cell(value, dtype) for value, (_, dtype) in zip(row, spec.columns, strict=True)
        )
        key = tuple(parsed[index] for index in key_indices)
        if key in seen:
            raise BIError("duplicate_grain_key")
        seen.add(key)
        rows.append(parsed)
    return tuple(rows)


def load_dataset(root: Path) -> Dataset:
    root = root.resolve(strict=True)
    rows: dict[str, tuple[Row, ...]] = {}
    total_bytes = 0
    total_rows = 0
    for name, spec in {**INPUTS, "SalesControl": SALES_CONTROL}.items():
        try:
            payload = read_local_source(root, f"{name}.csv", (".csv",), MAX_BYTES)
        except FileNotFoundError:
            if name == "Sales":
                raise BIError("sales_required") from None
            continue
        total_bytes += len(payload)
        if total_bytes > MAX_TOTAL_BYTES:
            raise BIError("dataset_byte_limit")
        try:
            rows[name] = _parse(payload, spec)
        except BIError:
            raise
        except (ValueError, csv.Error):
            raise BIError("invalid_csv_value") from None
        total_rows += len(rows[name])
        if total_rows > MAX_TOTAL_ROWS:
            raise BIError("dataset_row_limit")
    control = {str(day): int(count) for day, count in rows.pop("SalesControl", ())} or None
    if not rows["Sales"] and not control:
        raise BIError("sales_required")
    configured = Dataset(rows, control)
    for sale in configured.records("Sales"):
        if (
            int(sale["Discount"]) + int(sale["Refund"]) > int(sale["Gross"])
            or int(sale["Units"]) < 1
        ):
            raise BIError("invalid_sales_money_or_units")
    for fact, field, dimension in RELATIONSHIPS:
        if fact not in rows or dimension == "Calendar":
            continue
        allowed = {record[field] for record in configured.records(dimension)}
        if not allowed or any(record[field] not in allowed for record in configured.records(fact)):
            raise BIError("invalid_foreign_key")
    dates = [
        str(row[0]) for name in ("Expense", "Budget", "Marketing") for row in rows.get(name, ())
    ]
    dates.extend(str(row[1]) for row in rows["Sales"])
    dates.extend(control or {})
    first = date.fromisoformat(min(dates)).replace(month=1, day=1)
    last = date.fromisoformat(max(dates)).replace(month=12, day=31)
    if (last - first).days >= MAX_DAYS:
        raise BIError("calendar_range_limit")
    confirmed = confirmed_sales_days(configured)
    rows["Calendar"] = tuple(
        (value, day.year, day.month, value[:7], int(value in confirmed))
        for day in days(first, last)
        for value in (day.isoformat(),)
    )
    rows["Scenario"] = tuple((step,) for step in range(-20, 21, 5))
    rows["Quality"] = tuple((name, len(records)) for name, records in rows.items())
    return configured


def _demo_volume(day: date) -> int:
    return 130 + day.month * 2 + (day.year - 2024) * 10


def synthetic_tables() -> dict[str, Iterator[Row]]:
    rng = Random(8731)
    calendar = tuple(days(date(2024, 1, 1), date(2025, 12, 31)))

    def sales() -> Iterator[Row]:
        order_id = 0
        for day in calendar:
            for _ in range(_demo_volume(day)):
                order_id += 1
                units = rng.randint(1, 4)
                gross = units * rng.randrange(1200, 16000)
                if day == date(2025, 8, 15):
                    gross *= 3
                discount = gross // 10 if order_id % 7 == 0 else 0
                refund = (gross - discount) // 2 if order_id % 23 == 0 else 0
                yield (
                    order_id,
                    day.isoformat(),
                    rng.randint(1, 30),
                    rng.randint(1, 600),
                    rng.randint(1, 4),
                    units,
                    gross,
                    discount,
                    refund,
                    gross * 3 // 5,
                )

    return {
        "Product": ((n, f"Product {n:02}", f"Category {n % 4 + 1}") for n in range(1, 31)),
        "Customer": ((n, ("Retail", "Business")[n % 2]) for n in range(1, 601)),
        "Branch": ((n, f"Branch {n}", "East" if n % 2 else "West") for n in range(1, 5)),
        "Campaign": ((n, f"Campaign {n}", ("Search", "Social")[n % 2]) for n in range(1, 5)),
        "Sales": sales(),
        "Expense": (
            (day.isoformat(), n, 580_000 if day.year == 2024 and day.month == 2 else 120_000)
            for day in calendar
            for n in range(1, 5)
        ),
        "Budget": (
            (day.isoformat(), n, 850_000 + day.month * 20_000)
            for day in calendar
            for n in range(1, 5)
        ),
        "Marketing": (
            (day.isoformat(), n, 3000 * n, 7000 * n, n % 3) for day in calendar for n in range(1, 5)
        ),
    }


def write_demo(root: Path) -> None:
    root.mkdir(parents=False, exist_ok=False)
    for name, rows in synthetic_tables().items():
        (root / f"{name}.csv").write_bytes(csv_text(INPUTS[name], rows).encode("utf-8"))
    control = (
        (day.isoformat(), _demo_volume(day)) for day in days(date(2024, 1, 1), date(2025, 12, 31))
    )
    (root / "SalesControl.csv").write_bytes(csv_text(SALES_CONTROL, control).encode("utf-8"))
