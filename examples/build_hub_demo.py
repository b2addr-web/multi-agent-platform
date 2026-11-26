"""Create only the explicitly named synthetic Excel and SQLite demo files."""

import argparse
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from openpyxl import Workbook  # type: ignore[import-untyped]


def build(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    sales = root / "sales.xlsx"
    sqlite = root / "demo.sqlite"
    if sales.exists() or sqlite.exists():
        raise ValueError("The generated demo files already exist")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sales"
    sheet.append(("Sale ID", "Day", "CCY", "Orders", "Revenue"))
    sheet.append(("sale-1", date(2026, 11, 16), "SAR", 20, 500000))
    sheet.append(("sale-2", date(2026, 11, 20), "SAR", 22, 750000))
    workbook.save(sales)
    workbook.close()
    with closing(sqlite3.connect(sqlite)) as db, db:
        db.execute(
            "CREATE TABLE finance (record_id TEXT, date TEXT, "
            "currency TEXT, operating_cost_halalas INTEGER)"
        )
        db.execute("INSERT INTO finance VALUES ('fin-sql', '2026-W47', 'SAR', 700000)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "hub")
    build(parser.parse_args().output)
