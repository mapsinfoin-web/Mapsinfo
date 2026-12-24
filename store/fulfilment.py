"""Courier details for orders: the Excel / CSV template, reading an uploaded sheet, and applying it.

The sheet has three columns: Order ID (e.g. MC-N0063Q), Courier (pick from the list) and Tracking Number.
Only orders that are paid and have been Accepted (Being packed) or are Ready to dispatch can be shipped this way.
openpyxl is imported only when an .xlsx file is read or made, so the shop keeps working even if it is missing (CSV still works).
"""
import csv
import io
import re

from .models import Order

COURIERS = ['Delhivery', 'Blue Dart', 'DTDC', 'India Post', 'Xpressbees', 'Ecom Express', 'Shadowfax',
            'Amazon Shipping', 'Shiprocket', 'Other']
HEADERS = ['Order ID', 'Courier', 'Tracking Number']
SHIPPABLE = ('ACCEPTED', 'RTD')
MAX_ROWS = 500
MAX_BYTES = 2 * 1024 * 1024


def match_courier(name):
    wanted = re.sub(r'\s+', ' ', (name or '').strip()).lower()
    for c in COURIERS:
        if c.lower() == wanted:
            return c
    return None


def has_xlsx():
    try:
        import openpyxl  # noqa: F401
        return True
    except Exception:
        return False


def template_csv(order_codes):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(HEADERS)
    for code in order_codes:
        w.writerow([code, '', ''])
    if not order_codes:
        w.writerow(['MC-A0001B', 'Delhivery', '1234567890'])
    return ('\ufeff' + out.getvalue()).encode('utf-8')


def template_xlsx(order_codes):
    """Returns the .xlsx file as bytes (or None when openpyxl is not installed)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation
    except Exception:
        return None
    wb = Workbook()
    ws = wb.active
    ws.title = 'Courier details'
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='4F535A')
        cell.alignment = Alignment(horizontal='left')
    for code in order_codes:
        ws.append([code, None, None])
    if not order_codes:
        ws.append(['MC-A0001B', 'Delhivery', '1234567890'])
    last = max(ws.max_row + 200, 300)
    for r in range(2, last + 1):                       # tracking numbers are text, so long numbers are never shortened
        ws.cell(row=r, column=3).number_format = '@'
        ws.cell(row=r, column=1).number_format = '@'
    dv = DataValidation(type='list', formula1='"' + ','.join(COURIERS) + '"', allow_blank=True, showErrorMessage=True,
                        errorTitle='Courier', error='Please pick a courier from the list.')
    ws.add_data_validation(dv)
    dv.add(f'B2:B{last}')
    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 22
    ws.column_dimensions['C'].width = 28
    ws.freeze_panes = 'A2'
    help_ws = wb.create_sheet('How to fill')
    for line in ['How to fill this sheet',
                 '1. Order ID: the order number, for example MC-N0063Q. Orders ready to ship are already listed for you.',
                 '2. Courier: pick one from the drop-down list.',
                 '3. Tracking Number: type the courier tracking / AWB number.',
                 '4. Save the file and upload it on the Order desk page (Courier upload).',
                 'Only paid orders that are Being packed or Ready to dispatch can be shipped. Rows with a problem are listed and skipped.',
                 'Tip: first tick "Check the file first" to see what will happen without changing anything.']:
        help_ws.append([line])
    help_ws['A1'].font = Font(bold=True, size=13)
    help_ws.column_dimensions['A'].width = 110
    cs = wb.create_sheet('Couriers')
    cs.append(['Courier list'])
    cs['A1'].font = Font(bold=True)
    for c in COURIERS:
        cs.append([c])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell_text(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r'\s+', ' ', str(v)).strip()


def read_rows(upload):
    """Read an uploaded .xlsx or .csv. Returns (rows, error). rows = [{'row': n, 'order': .., 'courier': .., 'tracking': ..}]"""
    if upload is None:
        return None, 'Please choose a file first.'
    if upload.size > MAX_BYTES:
        return None, 'That file is too large (limit 2 MB).'
    name = (upload.name or '').lower()
    raw_rows = []
    if name.endswith('.xlsx'):
        try:
            import openpyxl
        except Exception:
            return None, 'Excel files are not available on the server right now. Please save the sheet as CSV and upload that.'
        try:
            wb = openpyxl.load_workbook(upload, read_only=True, data_only=True)
            ws = wb['Courier details'] if 'Courier details' in wb.sheetnames else wb.worksheets[0]
            raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        except Exception:
            return None, 'That Excel file could not be read. Please use the template downloaded from this page.'
    elif name.endswith('.csv'):
        try:
            text = upload.read().decode('utf-8-sig')
        except UnicodeDecodeError:
            return None, 'That CSV file could not be read. Please save it as "CSV UTF-8".'
        raw_rows = list(csv.reader(io.StringIO(text)))
    else:
        return None, 'Please upload the Excel (.xlsx) or CSV file from the template.'

    if not raw_rows:
        return None, 'The file is empty.'
    head = [_cell_text(c).lower() for c in raw_rows[0]]
    try:
        i_order, i_courier, i_track = head.index('order id'), head.index('courier'), head.index('tracking number')
    except ValueError:
        return None, 'The first row must have the headings: Order ID, Courier, Tracking Number. Please use the template.'
    rows = []
    for n, r in enumerate(raw_rows[1:], start=2):
        r = list(r) + [None] * 3
        item = {'row': n, 'order': _cell_text(r[i_order]), 'courier': _cell_text(r[i_courier]), 'tracking': _cell_text(r[i_track])}
        if item['order'] or item['courier'] or item['tracking']:
            rows.append(item)
    if not rows:
        return None, 'No rows found under the headings.'
    if len(rows) > MAX_ROWS:
        return None, f'Too many rows ({len(rows)}). Please upload {MAX_ROWS} orders or fewer at a time.'
    return rows, None


def find_order(text):
    text = (text or '').strip()
    pk = Order.extract_id_from_code(text)
    if pk is None and text.isdigit():
        pk = int(text)
    return Order.objects.filter(pk=pk).first() if pk else None


def check_row(item, seen):
    """Returns (order, courier, tracking, error)."""
    order = find_order(item['order'])
    if order is None:
        return None, None, None, 'Order ID not found.'
    if order.pk in seen:
        return order, None, None, 'This order appears twice in the file.'
    seen.add(order.pk)
    courier = match_courier(item['courier'])
    if courier is None:
        return order, None, None, 'Courier is not in the list. Pick one from the drop-down.'
    tracking = item['tracking']
    if not tracking:
        return order, courier, None, 'Tracking number is empty.'
    if len(tracking) > 100:
        return order, courier, None, 'Tracking number is too long.'
    if not order.is_paid:
        return order, courier, tracking, 'The order is not paid.'
    if order.status not in SHIPPABLE:
        label = order.get_status_display()
        hint = ' Accept it first on the Order desk.' if order.status in ('PENDING', 'CONFIRMED') else ''
        return order, courier, tracking, f'The order is "{label}", so it cannot be shipped now.{hint}'
    return order, courier, tracking, None


def process_rows(rows, apply, ship_fn):
    """Check every row (and ship the good ones when apply is True). ship_fn(order, courier, tracking) returns an error text or None."""
    report, seen = [], set()
    for item in rows:
        order, courier, tracking, error = check_row(item, seen)
        if not error and apply:
            error = ship_fn(order, courier, tracking)
        report.append({
            'row': item['row'], 'order': order.order_code if order else item['order'], 'courier': courier or item['courier'],
            'tracking': tracking or item['tracking'], 'ok': error is None, 'message': error or ('Shipped' if apply else 'Ready to ship'),
        })
    return report
