"""Excel 写入工具。"""

from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def style_header(ws) -> None:
    fill = PatternFill("solid", fgColor="1F4E79")
    font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def autosize(ws, max_width: int = 50) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = max((min(len(str(c.value or "")), max_width) + 2 for c in col), default=10)
        ws.column_dimensions[letter].width = width


def write_sheet(wb: Workbook, title: str, headers: list, rows: list[list]) -> None:
    ws = wb.create_sheet(title=title[:31])
    ws.append(headers)
    for row in rows:
        ws.append(row)
    style_header(ws)
    autosize(ws)


def save_workbook(wb: Workbook, path) -> None:
    if wb.sheetnames and wb.worksheets[0].title == "Sheet":
        wb.remove(wb.worksheets[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
