"""
Owner dashboard pages that live INSIDE the normal Django admin (same login, same permissions):

  /admin/             a dashboard on top of the usual list of models (today's sales, orders to ship, stock alerts ...)
  /admin/inventory/   every product and colour with its stock, editable in one place
  /admin/payments/    money received, awaiting payment, refunds that still have to be paid back
  /admin/ship/        the Order desk: accept, print labels, ready to dispatch, courier details (helpers can use it)
  /admin/orders/slip/ printable packing slips

Nothing here changes how the shop works for customers. It only reads orders and products,
and (on the inventory page) changes stock numbers the same safe way a sale does.
"""
import re
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q, Sum
from django.db.models.functions import Greatest
from django.shortcuts import redirect, render
from django.urls import path
from django.utils import timezone

from .inventory import recalc_product_stock
from .models import ContactInquiry, Order, Product, ProductColor

LOW = Product.LOW_STOCK_THRESHOLD
MAX_STOCK = 100000


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _start_of_today():
    return timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)


def _money(qs):
    return qs.aggregate(total=Sum('amount_paid'))['total'] or 0


def _refund_needed():
    """Cancelled orders whose money was received and has not been paid back yet."""
    return Order.objects.filter(status='CANCELLED', refunded_at__isnull=True).filter(
        Q(is_paid=True) | ~Q(razorpay_payment_id=''))


def _paid_orders():
    """Money really received: paid orders that were not cancelled."""
    return Order.objects.filter(is_paid=True).exclude(status='CANCELLED')


def _stock_alerts():
    """(low, out) lists of dicts for active products, colour by colour where a product has colours."""
    low, out = [], []
    colours = (ProductColor.objects.filter(product__is_active=True, is_available=True)
               .select_related('product').order_by('stock', 'product__title'))
    for c in colours:
        row = {'title': c.product.title, 'colour': c.name, 'stock': c.stock, 'product_id': c.product_id}
        if c.stock <= 0:
            out.append(row)
        elif c.stock <= LOW:
            low.append(row)
    plain = (Product.objects.filter(is_active=True, colors__isnull=True, stock__lte=LOW).order_by('stock', 'title'))
    for p in plain:
        row = {'title': p.title, 'colour': '', 'stock': p.stock, 'product_id': p.pk}
        (out if p.stock <= 0 else low).append(row)
    return low, out


# ---------------------------------------------------------------------------
# dashboard (admin home)
# ---------------------------------------------------------------------------

def dashboard_context(request):
    user = request.user
    ctx = {'mc_dash': True}
    if not (user.has_perm('store.view_order') or user.has_perm('store.view_product')):
        return ctx

    today = _start_of_today()
    week = today - timedelta(days=6)
    paid = _paid_orders()

    if user.has_perm('store.view_order'):
        ctx.update({
            'orders_today': Order.objects.filter(date_ordered__gte=today).exclude(status='CANCELLED').count(),
            'money_today': _money(paid.filter(date_ordered__gte=today)),
            'money_week': _money(paid.filter(date_ordered__gte=week)),
            'to_ship': _to_ship().count(),
            'awaiting_payment': Order.unpaid_open().count(),
            'refund_needed': _refund_needed().count(),
            'latest_orders': Order.objects.order_by('-id')[:5],
            'new_inquiries': ContactInquiry.objects.filter(created_at__gte=week).count(),
        })
    if user.has_perm('store.view_product'):
        low, out = _stock_alerts()
        ctx.update({'low_count': len(low), 'out_count': len(out), 'alert_rows': (out + low)[:5]})
    return ctx


# ---------------------------------------------------------------------------
# inventory page
# ---------------------------------------------------------------------------

def _inventory_rows(request):
    q = (request.GET.get('q') or '').strip()
    status = request.GET.get('status', 'all')
    show_hidden = request.GET.get('hidden') == '1'

    products = Product.objects.select_related('category').prefetch_related('colors').order_by('title')
    if not show_hidden:
        products = products.filter(is_active=True)
    if q:
        products = products.filter(Q(title__icontains=q) | Q(sku__icontains=q) | Q(colors__sku__icontains=q)
                                   | Q(colors__name__icontains=q)).distinct()

    groups = []
    for p in products:
        colours = sorted(p.colors.all(), key=lambda c: (c.order, c.id))
        lines = []
        if colours:
            for c in colours:
                state = 'out' if (not c.is_available or c.stock <= 0) else ('low' if c.stock <= LOW else 'ok')
                lines.append({'kind': 'c', 'id': c.pk, 'name': c.name, 'sku': c.sku or '', 'stock': c.stock,
                              'available': c.is_available, 'state': state, 'editable': True})
        else:
            state = 'out' if p.stock <= 0 else ('low' if p.stock <= LOW else 'ok')
            lines.append({'kind': 'p', 'id': p.pk, 'name': 'No colour options', 'sku': p.sku or '',
                          'stock': p.stock, 'available': True, 'state': state, 'editable': True})
        if status in ('low', 'out', 'ok'):
            lines = [ln for ln in lines if ln['state'] == status]
            if not lines:
                continue
        groups.append({'product': p, 'lines': lines, 'total': sum(ln['stock'] for ln in lines if ln['available'])})
    return groups, {'q': q, 'status': status, 'hidden': show_hidden}


def _apply_stock_changes(request):
    """Save changed stock numbers. Each change is applied as 'new minus what the page showed', so a sale
    that happened while the page was open is never overwritten."""
    from django.contrib import admin as dj_admin

    can_colour = request.user.has_perm('store.change_productcolor')
    can_product = request.user.has_perm('store.change_product')
    changed, problems, touched = 0, [], set()

    with transaction.atomic():
        for key, raw in request.POST.items():
            m = re.fullmatch(r's_(c|p)_(\d+)', key)
            if not m or str(raw).strip() == '':
                continue
            kind, pk = m.group(1), int(m.group(2))
            try:
                new = int(str(raw).strip())
                orig = int(request.POST.get(f'o_{kind}_{pk}', ''))
            except ValueError:
                problems.append("A stock value was not a whole number and was skipped.")
                continue
            if new < 0 or new > MAX_STOCK:
                problems.append(f"Stock must be between 0 and {MAX_STOCK}. One value was skipped.")
                continue
            delta = new - orig
            if delta == 0:
                continue

            if kind == 'c':
                if not can_colour:
                    raise PermissionDenied
                obj = ProductColor.objects.select_related('product').filter(pk=pk).first()
                if obj is None:
                    continue
                ProductColor.objects.filter(pk=pk).update(stock=Greatest(F('stock') + delta, 0))
                touched.add(obj.product_id)
                label, model = f"{obj.product.title} / {obj.name}", ProductColor
            else:
                if not can_product:
                    raise PermissionDenied
                obj = Product.objects.filter(pk=pk).first()
                if obj is None:
                    continue
                if obj.colors.exists():
                    problems.append(f"{obj.title} has colours: change the stock of each colour instead.")
                    continue
                Product.objects.filter(pk=pk).update(stock=Greatest(F('stock') + delta, 0))
                label, model = obj.title, Product
            changed += 1
            try:   # leave a line in the admin history ("who changed what")
                dj_admin.site._registry[model].log_change(
                    request, obj, f"Stock {orig} -> {new} (Inventory page)")
            except Exception:
                pass

        for product_id in touched:
            recalc_product_stock(product_id)

    return changed, problems


def inventory_view(request):
    if not request.user.has_perm('store.view_product'):
        raise PermissionDenied
    from django.contrib import admin as dj_admin

    if request.method == 'POST':
        changed, problems = _apply_stock_changes(request)
        for text in dict.fromkeys(problems):
            messages.warning(request, text)
        if changed:
            messages.success(request, f"Stock updated for {changed} item(s).")
        elif not problems:
            messages.info(request, "No stock numbers were changed.")
        return redirect(request.get_full_path())

    groups, filt = _inventory_rows(request)
    all_lines = [ln for g in groups for ln in g['lines']]
    context = {
        **dj_admin.site.each_context(request),
        'title': 'Inventory & stock',
        'groups': groups,
        'filt': filt,
        'n_out': sum(1 for ln in all_lines if ln['state'] == 'out'),
        'n_low': sum(1 for ln in all_lines if ln['state'] == 'low'),
        'n_ok': sum(1 for ln in all_lines if ln['state'] == 'ok'),
        'low_limit': LOW,
        'can_edit': request.user.has_perm('store.change_productcolor') or request.user.has_perm('store.change_product'),
    }
    return render(request, 'admin/store/inventory.html', context)


# ---------------------------------------------------------------------------
# payments page
# ---------------------------------------------------------------------------

def _do_refund(request, pk):
    """Pay the money back through Razorpay and record it. Returns True when the order is now marked refunded."""
    from .razorpay_service import RefundError, refund_payment
    order = Order.objects.filter(pk=pk, status='CANCELLED', refunded_at__isnull=True).first()
    if not order:
        messages.error(request, "That order is not waiting for a refund.")
        return False
    if not order.razorpay_payment_id:
        messages.error(request, f"{order.order_code} has no Razorpay payment number. Refund it in the Razorpay dashboard, then press 'Mark refunded'.")
        return False
    try:
        refund_id, already = refund_payment(order.razorpay_payment_id, receipt=order.order_code)
    except RefundError as exc:
        messages.error(request, f"{order.order_code}: {exc}")
        return False
    Order.objects.filter(pk=order.pk, refunded_at__isnull=True).update(refunded_at=timezone.now(), refund_id=refund_id)
    _log(request, order, f"Refund sent via Razorpay ({refund_id})" if refund_id else "Razorpay already showed this payment as refunded; marked refunded")
    if already:
        messages.success(request, f"{order.order_code}: Razorpay already showed it as refunded, so it is now marked refunded.")
    else:
        messages.success(request, f"{order.order_code}: refund of Rs {order.amount_paid:.2f} sent to the customer (reference {refund_id}). It reaches them in about 5-7 working days.")
    return True


def payments_view(request):
    if not _is_owner(request.user):          # money pages are for the owner; helpers only see the Order desk
        raise PermissionDenied
    from django.contrib import admin as dj_admin

    if request.method == 'POST':
        if not request.user.has_perm('store.change_order'):
            raise PermissionDenied
        raw_refund = request.POST.get('refund_now', '')
        if raw_refund.isdigit():
            _do_refund(request, int(raw_refund))
            return redirect(request.get_full_path())
        raw = request.POST.get('mark_refunded', '')
        if raw.isdigit():
            done = Order.objects.filter(pk=int(raw), status='CANCELLED', refunded_at__isnull=True).update(
                refunded_at=timezone.now())
            messages.success(request, "Marked as refunded." if done else "That order was not waiting for a refund.")
        return redirect(request.get_full_path())

    tab = request.GET.get('tab', 'all')
    span = request.GET.get('range', '30')
    q = (request.GET.get('q') or '').strip()

    base = Order.objects.all()
    today = _start_of_today()
    if span == 'today':
        base = base.filter(date_ordered__gte=today)
    elif span == '7':
        base = base.filter(date_ordered__gte=today - timedelta(days=6))
    elif span == '30':
        base = base.filter(date_ordered__gte=today - timedelta(days=29))
    else:
        span = 'all'

    tabs = {
        'paid': base.filter(is_paid=True).exclude(status='CANCELLED'),
        'awaiting': base.filter(is_paid=False).exclude(status='CANCELLED').exclude(payment_state='REJECTED'),
        'refund': _refund_needed().filter(pk__in=base.values('pk')),
        'rejected': base.filter(payment_state='REJECTED'),
    }
    summary = {
        key: {'count': qs.count(), 'amount': _money(qs)} for key, qs in tabs.items()
    }

    rows = tabs.get(tab, base)
    if tab not in tabs:
        tab = 'all'
    if q:
        cond = (Q(full_name__icontains=q) | Q(email__icontains=q) | Q(mobile_number__icontains=q)
                | Q(razorpay_payment_id__icontains=q) | Q(razorpay_order_id__icontains=q))
        code_id = Order.extract_id_from_code(q)
        if code_id:
            cond |= Q(pk=code_id)
        if q.isdigit():
            cond |= Q(pk=int(q))
        rows = rows.filter(cond)
    page = Paginator(rows.order_by('-id'), 40).get_page(request.GET.get('page'))

    context = {
        **dj_admin.site.each_context(request),
        'title': 'Payments',
        'page': page,
        'tab': tab,
        'span': span,
        'q': q,
        'summary': summary,
        'total_orders': base.count(),
        'can_edit': request.user.has_perm('store.change_order'),
    }
    return render(request, 'admin/store/payments.html', context)


# ---------------------------------------------------------------------------
# shipping page + packing slips
# ---------------------------------------------------------------------------

HANDLER_GROUP = 'Order handlers'
REJECT_REASONS = ['Out of stock', 'Item damaged or defective', 'Address incomplete or suspicious', 'Customer asked to cancel', 'Other']


def _is_owner(user):
    """The shop owner / full admins: may do everything on the Order desk."""
    return user.is_active and (user.is_superuser or user.has_perm('store.change_order'))


def _is_handler(user):
    """A helper in the 'Order handlers' group: may accept, ask for a reject, mark ready, and enter courier details. Nothing else."""
    return user.is_active and user.is_staff and user.groups.filter(name__iexact=HANDLER_GROUP).exists()


def _can_open_desk(user):
    return _is_owner(user) or _is_handler(user) or user.has_perm('store.view_order')


def _to_ship():
    """Paid orders that still need a person to do something (accept, pack, mark ready, ship)."""
    return Order.objects.filter(is_paid=True, status__in=('PENDING', 'CONFIRMED', 'ACCEPTED', 'RTD'))


def _desk_tabs():
    paid = Order.objects.filter(is_paid=True)
    open_ = paid.filter(reject_requested=False)
    return {
        'new': open_.filter(status__in=('PENDING', 'CONFIRMED')),
        'packing': open_.filter(status='ACCEPTED'),
        'rtd': open_.filter(status='RTD'),
        'shipped': Order.objects.filter(status='SHIPPED'),
        'delivered': Order.objects.filter(status='DELIVERED'),
        'rejects': Order.objects.filter(reject_requested=True).exclude(status='CANCELLED'),
    }


def ship_view(request):
    """The Order desk: Accept -> Print label -> Ready to dispatch -> courier details (Shipped) -> Delivered."""
    if not _can_open_desk(request.user):
        raise PermissionDenied
    from django.contrib import admin as dj_admin

    owner, handler = _is_owner(request.user), _is_handler(request.user)
    if request.method == 'POST':
        if not (owner or handler):
            raise PermissionDenied
        _desk_action(request, owner)
        return redirect(request.get_full_path())

    tab = request.GET.get('tab', 'new')
    q = (request.GET.get('q') or '').strip()
    tabs = _desk_tabs()
    if tab not in tabs or (tab == 'rejects' and not owner):
        tab = 'new'
    counts = {k: v.count() for k, v in tabs.items()}
    rows = tabs[tab]
    if q:
        cond = (Q(full_name__icontains=q) | Q(email__icontains=q) | Q(mobile_number__icontains=q)
                | Q(tracking_number__icontains=q) | Q(city__icontains=q))
        code_id = Order.extract_id_from_code(q)
        if code_id:
            cond |= Q(pk=code_id)
        if q.isdigit():
            cond |= Q(pk=int(q))
        rows = rows.filter(cond)
    order_by = 'id' if tab in ('new', 'packing', 'rtd', 'rejects') else '-id'          # oldest first: pack in the order they came in
    page = Paginator(rows.prefetch_related('items__product', 'evidence').order_by(order_by), 100 if tab in ('new', 'packing', 'rtd') else 25).get_page(request.GET.get('page'))

    order_admin = dj_admin.site._registry.get(Order)
    page.object_list = list(page.object_list)
    for o in page:
        o.wa_button = order_admin.whatsapp_customer_action(o) if order_admin else ''
    from . import fulfilment
    context = {
        **dj_admin.site.each_context(request),
        'title': 'Order desk',
        'page': page, 'tab': tab, 'q': q, 'counts': counts,
        'is_owner': owner, 'is_handler': handler and not owner, 'can_act': owner or handler,
        'couriers': fulfilment.COURIERS, 'reject_reasons': REJECT_REASONS, 'has_xlsx': fulfilment.has_xlsx(),
    }
    return render(request, 'admin/store/ship.html', context)


def _desk_action(request, owner):
    """One button press on the Order desk. Helpers may only: accept, ask for a reject, mark ready, enter courier details."""
    post = request.POST
    handler_ok = {'accept', 'accept_selected', 'rtd', 'rtd_selected', 'request_reject', 'ship', 'save_courier'}
    owner_only = {'reject', 'approve_reject', 'decline_reject', 'delivered'}
    action = next((a for a in handler_ok | owner_only if a in post), None)
    if action is None:
        return
    if action in owner_only and not owner:
        raise PermissionDenied
    if action.endswith('_selected'):
        ids = [int(x) for x in post.getlist('sel') if x.isdigit()][:100]
        if not ids:
            messages.warning(request, "Tick at least one order first.")
            return
        done = 0
        for pk in ids:
            done += 1 if _step(request, pk, action.replace('_selected', '')) else 0
        messages.success(request, f"{done} order(s) updated.")
        return
    raw = post.get(action, '')
    if raw.isdigit():
        _step(request, int(raw), action)


def _step(request, pk, action):
    """Apply one workflow step to one order. Returns True when it changed the order."""
    post = request.POST
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=pk).first()
        if not order:
            messages.error(request, "That order was not found.")
            return False
        code = order.order_code
        if action != 'delivered' and order.status == 'CANCELLED':
            messages.error(request, f"{code} is cancelled, so it cannot be changed.")
            return False
        if action == 'accept':
            if not order.is_paid or order.status not in ('PENDING', 'CONFIRMED') or order.reject_requested:
                messages.error(request, f"{code} cannot be accepted now (it must be paid, new, and have no reject request).")
                return False
            order.status = 'ACCEPTED'
            order.save()
            _log(request, order, 'Accepted (being packed)')
            return True
        if action == 'rtd':
            if order.status != 'ACCEPTED' or order.reject_requested:
                messages.error(request, f"{code} must be accepted first (and have no reject request).")
                return False
            order.status = 'RTD'
            order.save()
            _log(request, order, 'Ready to dispatch')
            return True
        if action == 'request_reject':
            if order.status not in ('PENDING', 'CONFIRMED', 'ACCEPTED', 'RTD') or not order.is_paid:
                messages.error(request, f"{code} cannot be rejected now.")
                return False
            order.reject_requested = True
            order.reject_reason = _reason(post.get(f'reason_{pk}'), post.get(f'note_{pk}'))
            order.save(update_fields=['reject_requested', 'reject_reason'])
            _log(request, order, f'Reject requested: {order.reject_reason}')
            messages.success(request, f"{code}: reject request sent to the owner for approval.")
            return True
        if action in ('reject', 'approve_reject'):
            if order.status not in ('PENDING', 'CONFIRMED', 'ACCEPTED', 'RTD'):
                messages.error(request, f"{code} is {order.get_status_display()} and cannot be rejected.")
                return False
            if action == 'reject':
                order.reject_reason = _reason(post.get(f'reason_{pk}'), post.get(f'note_{pk}'))
                order.save(update_fields=['reject_reason'])
            order.cancel()
            _log(request, order, f'Rejected and cancelled: {order.reject_reason}'.strip(': '))
            if post.get(f'refund_{pk}') and _is_owner(request.user):
                if _do_refund(request, pk):
                    messages.success(request, f"{code} rejected, cancelled and refunded. Stock is back.")
                    return True
            messages.success(request, f"{code} rejected and cancelled. Stock is back. The refund is waiting on the Payments page.")
            return True
        if action == 'decline_reject':
            order.reject_requested = False
            order.save(update_fields=['reject_requested'])
            _log(request, order, 'Reject request declined; order continues')
            messages.success(request, f"{code}: the order continues as normal.")
            return True
        if action == 'ship':
            err = ship_order(request, order, post.get(f'courier_{pk}', ''), post.get(f'tracking_{pk}', ''), locked=True)
            if err:
                messages.error(request, f"{code}: {err}")
                return False
            messages.success(request, f"{code} shipped via {order.courier}. The customer has been e-mailed.")
            return True
        if action == 'save_courier':
            from . import fulfilment
            courier = fulfilment.match_courier(post.get(f'courier_{pk}', ''))
            tracking = (post.get(f'tracking_{pk}') or '').strip()[:100]
            if courier is None or not tracking:
                messages.error(request, f"{code}: pick a courier and type the tracking number.")
                return False
            order.courier, order.tracking_number = courier, tracking
            order.save(update_fields=['courier', 'tracking_number'])
            _log(request, order, f'Courier details saved ({courier}, {tracking})')
            messages.success(request, f"Courier details saved for {code}.")
            return True
        if action == 'delivered':
            if order.status != 'SHIPPED':
                messages.error(request, f"{code} is not in Shipped status.")
                return False
            order.status = 'DELIVERED'
            order.save()
            _log(request, order, 'Marked as delivered')
            messages.success(request, f"{code} marked as delivered.")
            return True
    return False


def _reason(choice, note):
    choice = (choice or '').strip()
    if choice not in REJECT_REASONS:
        choice = 'Other'
    note = ' '.join((note or '').split())[:120]
    return (f"{choice}: {note}" if note else choice)[:200]


def ship_order(request, order, courier_text, tracking_text, locked=False):
    """Move an Accepted / Ready order to Shipped with its courier details. Returns an error text, or None when done."""
    from . import fulfilment
    courier = fulfilment.match_courier(courier_text)
    tracking = ' '.join((tracking_text or '').split())
    if courier is None:
        return "pick a courier from the list."
    if not tracking:
        return "type the tracking number."
    if len(tracking) > 100:
        return "the tracking number is too long."

    def go(o):
        if not o.is_paid or o.status not in fulfilment.SHIPPABLE or o.reject_requested:
            return f"it must be paid and Accepted / Ready to dispatch (it is {o.get_status_display()})."
        o.status = 'SHIPPED'
        o.courier, o.tracking_number = courier, tracking
        o.save()
        _log(request, o, f'Shipped via {courier}, tracking {tracking}')
        return None
    if locked:
        return go(order)
    with transaction.atomic():
        fresh = Order.objects.select_for_update().filter(pk=order.pk).first()
        return go(fresh) if fresh else "order not found."


def courier_template_view(request):
    """Download the sheet to fill in: Order ID, Courier (drop-down), Tracking Number. Orders ready to ship are pre-filled."""
    if not (_is_owner(request.user) or _is_handler(request.user)):
        raise PermissionDenied
    from django.http import HttpResponse
    from . import fulfilment
    codes = [o.order_code for o in Order.objects.filter(is_paid=True, status__in=fulfilment.SHIPPABLE, reject_requested=False).order_by('id')[:fulfilment.MAX_ROWS]]
    if request.GET.get('fmt') == 'csv' or not fulfilment.has_xlsx():
        resp = HttpResponse(fulfilment.template_csv(codes), content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="courier-details-template.csv"'
        return resp
    resp = HttpResponse(fulfilment.template_xlsx(codes),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = 'attachment; filename="courier-details-template.xlsx"'
    return resp


def courier_upload_view(request):
    """Upload the filled sheet. 'Check the file first' (ticked by default) shows what would happen and changes nothing."""
    if not (_is_owner(request.user) or _is_handler(request.user)):
        raise PermissionDenied
    from django.contrib import admin as dj_admin
    from . import fulfilment
    if request.method != 'POST':
        return redirect('admin:store_ship')
    rows, error = fulfilment.read_rows(request.FILES.get('sheet'))
    context = {**dj_admin.site.each_context(request), 'title': 'Courier upload', 'error': error}
    if rows is not None:
        preview = request.POST.get('preview') == '1'
        report = fulfilment.process_rows(rows, not preview, lambda o, c, t: ship_order(request, o, c, t))
        context.update({'report': report, 'preview': preview, 'n_ok': sum(1 for r in report if r['ok']),
                        'n_bad': sum(1 for r in report if not r['ok'])})
    return render(request, 'admin/store/courier_report.html', context)


def label_view(request):
    """Printable shipping labels: /admin/orders/label/?ids=12,15&size=3x5 (or 4x6). One label per page."""
    if not _can_open_desk(request.user):
        raise PermissionDenied
    from django.conf import settings
    ids = [int(x) for x in re.split(r'[,\s]+', request.GET.get('ids', '')) if x.isdigit()][:100]
    orders = list(Order.objects.filter(pk__in=ids).prefetch_related('items__product').order_by('id'))
    size = request.GET.get('size') if request.GET.get('size') in ('3x5', '4x6') else '3x5'
    return render(request, 'admin/store/label.html', {
        'orders': orders, 'size': size, 'ids': ','.join(str(o.pk) for o in orders),
        'from_name': getattr(settings, 'SHOP_NAME', 'MAPScart'),
        'from_address': getattr(settings, 'SHOP_RETURN_ADDRESS', ''),
        'from_phone': getattr(settings, 'SHOP_PHONE', ''),
    })


EVIDENCE_MAX_MB = 100
_EVIDENCE_KINDS = {'image', 'video', 'raw'}


def evidence_sign_view(request):
    """Gives the browser a one-time signature so it can upload ONE file straight to Cloudinary (big videos cannot pass through the website)."""
    from django.http import JsonResponse
    if request.method != 'POST':
        raise PermissionDenied
    if not (_is_owner(request.user) or _is_handler(request.user)):
        raise PermissionDenied
    import time
    from django.conf import settings
    import cloudinary.utils
    cfg = getattr(settings, 'CLOUDINARY_STORAGE', {})
    cloud, key, secret = cfg.get('CLOUD_NAME'), cfg.get('API_KEY'), cfg.get('API_SECRET')
    if not (cloud and key and secret):
        return JsonResponse({'error': 'File storage (Cloudinary) is not set up on the server.'}, status=503)
    params = {'folder': 'order-evidence', 'timestamp': int(time.time())}
    signature = cloudinary.utils.api_sign_request(params, secret)
    return JsonResponse({'cloud': cloud, 'api_key': key, 'timestamp': params['timestamp'], 'folder': params['folder'],
                         'signature': signature, 'max_mb': EVIDENCE_MAX_MB})


def evidence_save_view(request):
    """Record a file the browser has just uploaded to Cloudinary, against an order."""
    from django.http import JsonResponse
    from django.conf import settings
    from .models import OrderEvidence
    if request.method != 'POST':
        raise PermissionDenied
    if not (_is_owner(request.user) or _is_handler(request.user)):
        raise PermissionDenied
    post = request.POST
    order = Order.objects.filter(pk=post.get('order') if (post.get('order') or '').isdigit() else 0).first()
    if not order:
        return JsonResponse({'error': 'Order not found.'}, status=404)
    cloud = getattr(settings, 'CLOUDINARY_STORAGE', {}).get('CLOUD_NAME') or ''
    url = (post.get('url') or '').strip()
    if not cloud or not url.startswith(f'https://res.cloudinary.com/{cloud}/') or len(url) > 500:
        return JsonResponse({'error': 'That file link is not valid.'}, status=400)
    rtype = post.get('resource_type') if post.get('resource_type') in _EVIDENCE_KINDS else 'raw'
    kind = {'image': 'image', 'video': 'video'}.get(rtype, 'file')
    item = OrderEvidence.objects.create(
        order=order, url=url, public_id=(post.get('public_id') or '')[:200], kind=kind,
        file_name=' '.join((post.get('file_name') or '').split())[:200], note=' '.join((post.get('note') or '').split())[:200],
        uploaded_by=(request.user.get_username() or '')[:150])
    _log(request, order, f'Evidence added ({kind}: {item.file_name or "file"})')
    return JsonResponse({'ok': True, 'id': item.pk, 'url': item.url, 'kind': kind, 'name': item.file_name})


def _log(request, order, text):
    """Write the "who changed what" line in the admin history (same call the Inventory page uses)."""
    from django.contrib import admin as dj_admin
    dj_admin.site._registry[Order].log_change(request, order, text)


def slip_view(request):
    """Printable packing slip(s): /admin/orders/slip/?ids=12,15 (one slip per page)."""
    if not request.user.has_perm('store.view_order'):
        raise PermissionDenied
    ids = [int(x) for x in re.split(r'[,\s]+', request.GET.get('ids', '')) if x.isdigit()][:60]
    orders = list(Order.objects.filter(pk__in=ids).prefetch_related('items__product').order_by('id'))
    return render(request, 'admin/store/slip.html', {'orders': orders})


# Groups for the "All sections" tab on the admin home page (key = model class name).
SECTION_GROUPS = [
    ('Orders & customers', ('Order', 'Cart', 'ProductReview', 'ContactInquiry', 'RestockAlert', 'User')),
    ('Products & categories', ('Product', 'ProductColor', 'Category', 'FilterOption')),
    ('Offers & messages', ('Coupon', 'BogoOffer', 'QuantityOffer', 'Notification')),
    ('Shop settings', ('PaymentSettings',)),
    ('Login & security', ('Group', 'EmailAddress', 'EmailConfirmation', 'SocialAccount', 'SocialApp',
                          'SocialToken', 'AdminLoginAttempt')),
]


def grouped_sections(app_list):
    """Re-arrange Django's long app list into a few small groups (only what the user may open)."""
    by_name = {}
    for app in app_list:
        for m in app['models']:
            by_name[m['object_name']] = m
    used, groups = set(), []
    for title, names in SECTION_GROUPS:
        items = [by_name[n] for n in names if n in by_name]
        used.update(n for n in names if n in by_name)
        if items:
            groups.append({'title': title, 'items': items})
    rest = [m for n, m in by_name.items() if n not in used]
    if rest:
        groups.append({'title': 'Other', 'items': rest})
    return groups


# ---------------------------------------------------------------------------
# plug into the admin site
# ---------------------------------------------------------------------------

def install(site):
    """Add the dashboard to the admin home page and the two new pages to the admin URLs."""
    original_index = site.index
    original_get_urls = site.get_urls

    def index(request, extra_context=None):
        context = dashboard_context(request)
        context['mc_sections'] = grouped_sections(site.get_app_list(request))
        context.update(extra_context or {})
        return original_index(request, context)

    def get_urls():
        extra = [
            path('inventory/', site.admin_view(inventory_view), name='store_inventory'),
            path('payments/', site.admin_view(payments_view), name='store_payments'),
            path('ship/', site.admin_view(ship_view), name='store_ship'),
            path('orders/slip/', site.admin_view(slip_view), name='store_slip'),
            path('orders/label/', site.admin_view(label_view), name='store_label'),
            path('orders/evidence-sign/', site.admin_view(evidence_sign_view), name='store_evidence_sign'),
            path('orders/evidence-save/', site.admin_view(evidence_save_view), name='store_evidence_save'),
            path('orders/courier-template/', site.admin_view(courier_template_view), name='store_courier_template'),
            path('orders/courier-upload/', site.admin_view(courier_upload_view), name='store_courier_upload'),
        ]
        return extra + original_get_urls()

    site.index = index
    site.get_urls = get_urls
    site.site_header = 'MAPScart Admin'
    site.site_title = 'MAPScart Admin'
    site.index_title = 'Shop overview'
    site.enable_nav_sidebar = False      # the top menu bar replaces the long left-hand list
