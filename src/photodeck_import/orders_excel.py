from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook, load_workbook


SHEET_NAME = "Orders"
HEADERS = ("PID", "ORDER No.", "Total before shipping")


@dataclass(frozen=True)
class OrderRow:
    pid: str
    order_no: str
    total: float | None


def _read_existing_rows(sheet) -> list[OrderRow]:
    rows: list[OrderRow] = []
    max_row = sheet.max_row or 1
    for row_idx in range(2, max_row + 1):
        pid = sheet.cell(row=row_idx, column=1).value
        order_no = sheet.cell(row=row_idx, column=2).value
        total = sheet.cell(row=row_idx, column=3).value

        if pid in (None, "", "TOTAL"):
            continue
        if order_no in (None, ""):
            continue

        total_val: float | None = None
        if total not in (None, ""):
            try:
                total_val = float(total)
            except Exception:
                total_val = None

        rows.append(OrderRow(pid=str(pid).strip(), order_no=str(order_no).strip(), total=total_val))
    return rows


def _prepare_workbook(xlsx_path: Path):
    if xlsx_path.exists():
        wb = load_workbook(xlsx_path)
        if SHEET_NAME in wb.sheetnames:
            sheet = wb[SHEET_NAME]
        else:
            sheet = wb.active
            sheet.title = SHEET_NAME
        return wb, sheet

    wb = Workbook()
    sheet = wb.active
    sheet.title = SHEET_NAME
    return wb, sheet


def _rewrite_sheet(sheet, rows: list[OrderRow]) -> None:
    max_row = sheet.max_row or 1
    max_col = max(sheet.max_column or 1, 3)
    for r in range(1, max_row + 1):
        for c in range(1, max_col + 1):
            sheet.cell(row=r, column=c).value = None

    sheet.cell(row=1, column=1, value=HEADERS[0])
    sheet.cell(row=1, column=2, value=HEADERS[1])
    sheet.cell(row=1, column=3, value=HEADERS[2])

    for idx, row in enumerate(sorted(rows, key=lambda item: (item.pid.casefold(), item.order_no)), start=2):
        sheet.cell(row=idx, column=1, value=row.pid)
        sheet.cell(row=idx, column=2, value=row.order_no)
        if row.total is not None:
            sheet.cell(row=idx, column=3, value=row.total)
            sheet.cell(row=idx, column=3).number_format = "0.00"

    total_row = len(rows) + 2
    sheet.cell(row=total_row, column=1, value="TOTAL")
    if len(rows) > 0:
        sheet.cell(row=total_row, column=3, value=f"=SUM(C2:C{total_row - 1})")
    else:
        sheet.cell(row=total_row, column=3, value=0)
    sheet.cell(row=total_row, column=3).number_format = "0.00"

    sheet.column_dimensions["A"].width = 16
    sheet.column_dimensions["B"].width = 14
    sheet.column_dimensions["C"].width = 22


def upsert_order_summary(
    *,
    orders_dir: Path,
    excel_name: str,
    pid: str,
    order_no: str,
    total_before_shipping: float | None,
) -> Path:
    orders_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = orders_dir / excel_name

    wb, sheet = _prepare_workbook(xlsx_path)
    rows = _read_existing_rows(sheet)

    key = (pid.casefold(), order_no.casefold())
    merged: dict[tuple[str, str], OrderRow] = {
        (row.pid.casefold(), row.order_no.casefold()): row for row in rows
    }
    merged[key] = OrderRow(pid=pid, order_no=order_no, total=total_before_shipping)

    _rewrite_sheet(sheet, list(merged.values()))
    wb.save(xlsx_path)
    return xlsx_path
