from dataclasses import dataclass
from io import BytesIO
from typing import Any
from urllib.parse import quote

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass
class Sheet:
    title: str
    headers: list[str]
    rows: list[list[Any]]


def _width(v: Any) -> int:
    # 한글 등 전각 문자는 폭 2로 계산
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in str(v if v is not None else ""))


def _clean(v: Any) -> Any:
    return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v


def to_xlsx(sheets: list[Sheet]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for sh in sheets:
        ws = wb.create_sheet(sh.title[:31])
        ws.append([_clean(h) for h in sh.headers])
        for row in sh.rows:
            ws.append([_clean(v) for v in row])
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, str):
                    c.data_type = "s"  # '=' 로 시작해도 수식으로 해석하지 않는다
        for c in ws[1]:
            c.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for i, h in enumerate(sh.headers, 1):
            w = max([_width(h)] + [_width(r[i - 1]) for r in sh.rows if i - 1 < len(r)])
            ws.column_dimensions[get_column_letter(i)].width = min(w + 2, 50)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xlsx_response(data: bytes, filename: str) -> Response:
    return Response(
        data,
        media_type=XLSX_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
