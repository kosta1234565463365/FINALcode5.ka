# utils/excel.py v1.0 CANON — реестры .xlsx в RAM
import io
from openpyxl import Workbook
from openpyxl.styles import Font

REGISTRY_HEADERS = ["Дата/время", "ID платежа", "Клиент", "Тариф", "Сумма",
                    "Статус чека", "Ссылка на чек ФНС", "Статус возврата", "Налог 4%"]

def build_xlsx(headers: list, rows: list, title: str = "Sheet") -> io.BytesIO:
    wb = Workbook(); ws = wb.active; ws.title = title[:31]
    ws.append(headers)
    for c in ws[1]: c.font = Font(bold=True)
    for r in rows: ws.append(list(r))
    for col in ws.columns:
        w = max((len(str(c.value or "")) for c in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(40, w + 2)
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    return buf

def payments_registry(rows: list) -> io.BytesIO:
    return build_xlsx(REGISTRY_HEADERS, rows, "Реестр")
