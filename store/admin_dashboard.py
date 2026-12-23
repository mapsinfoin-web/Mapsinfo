"""
Owner dashboard pages that live INSIDE the normal Django admin (same login, same permissions):

  /admin/             a dashboard on top of the usual list of models (today's sales, orders to ship, stock alerts ...)
  /admin/inventory/   every product and colour with its stock, editable in one place
  /admin/payments/    money received, awaiting payment, refunds that still have to be paid back
  /admin/ship/        paid orders waiting to ship: type the tracking number, press one button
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
            'to_ship': Order.objects.filter(is_paid=True, status='CONFIRMED').count(),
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

def payments_view(request):
    if not request.user.has_perm('store.view_order'):
        raise PermissionDenied
    from django.contrib import admin as dj_admin

    if request.method == 'POST':
        if not request.user.has_perm('store.change_order'):
            raise PermissionDenied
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

def _to_ship():
    return Order.objects.filter(is_paid=True, status__in=('PENDING', 'CONFIRMED'))


def ship_view(request):
    """Paid orders waiting to go out. One button ships an order (the customer is e-mailed by the normal signal)."""
    if not request.user.has_perm('store.view_order'):
        raise PermissionDenied
    from django.contrib import admin as dj_admin

    if request.method == 'POST':
        if not request.user.has_perm('store.change_order'):
            raise PermissionDenied
        ship_id = request.POST.get('ship', '')
        done_id = request.POST.get('delivered', '')
        track_id = request.POST.get('save_tracking', '')
        target = next((v for v in (ship_id, done_id, track_id) if v.isdigit()), None)
        if target:
            _ship_action(request, int(target), ship_id.isdigit(), done_id.isdigit())
        return redirect(request.get_full_path())

    tab = request.GET.get('tab', 'toship')
    q = (request.GET.get('q') or '').strip()
    counts = {
        'toship': _to_ship().count(),
        'shipped': Order.objects.filter(status='SHIPPED').count(),
        'delivered': Order.objects.filter(status='DELIVERED').count(),
    }
    if tab == 'shipped':
        rows = Order.objects.filter(status='SHIPPED')
    elif tab == 'delivered':
        rows = Order.objects.filter(status='DELIVERED')
    else:
        tab, rows = 'toship', _to_ship()
    if q:
        cond = (Q(full_name__icontains=q) | Q(email__icontains=q) | Q(mobile_number__icontains=q)
                | Q(tracking_number__icontains=q) | Q(city__icontains=q))
        code_id = Order.extract_id_from_code(q)
        if code_id:
            cond |= Q(pk=code_id)
        if q.isdigit():
            cond |= Q(pk=int(q))
        rows = rows.filter(cond)
    order_by = 'id' if tab == 'toship' else '-id'          # oldest paid order first: ship in the order they came in
    page = Paginator(rows.prefetch_related('items__product').order_by(order_by), 25).get_page(request.GET.get('page'))

    order_admin = dj_admin.site._registry.get(Order)
    page.object_list = list(page.object_list)
    for o in page:
        o.wa_button = order_admin.whatsapp_customer_action(o) if order_admin else ''
    context = {
        **dj_admin.site.each_context(request),
        'title': 'Orders to ship',
        'page': page, 'tab': tab, 'q': q, 'counts': counts,
        'can_edit': request.user.has_perm('store.change_order'),
    }
    return render(request, 'admin/store/ship.html', context)


def _ship_action(request, pk, ship, delivered):
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=pk).first()
        if not order:
            messages.error(request, "That order was not found.")
            return
        tracking = (request.POST.get(f'tracking_{pk}') or '').strip()[:100]
        if ship:
            if not order.is_paid or order.status not in ('PENDING', 'CONFIRMED'):
                messages.error(request, f"{order.order_code} cannot be shipped: it must be paid and not cancelled or already shipped.")
                return
            order.status = 'SHIPPED'
            if tracking:
                order.tracking_number = tracking
            order.save()
            _log(request, order, 'Marked as shipped' + (f' (tracking {tracking})' if tracking else ''))
            messages.success(request, f"{order.order_code} marked as shipped. The customer has been e-mailed."
                             + ("" if tracking else " No tracking number was entered."))
        elif delivered:
            if order.status != 'SHIPPED':
                messages.error(request, f"{order.order_code} is not in Shipped status.")
                return
            order.status = 'DELIVERED'
            order.save()
            _log(request, order, 'Marked as delivered')
            messages.success(request, f"{order.order_code} marked as delivered.")
        else:  # just save the tracking number
            if order.status == 'CANCELLED':
                messages.error(request, "A cancelled order cannot be changed.")
                return
            order.tracking_number = tracking
            order.save()
            _log(request, order, 'Tracking number saved')
            messages.success(request, f"Tracking saved for {order.order_code}.")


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
        ]
        return extra + original_get_urls()

    site.index = index
    site.get_urls = get_urls
    site.site_header = 'MAPSCART Admin'
    site.site_title = 'MAPSCART Admin'
    site.index_title = 'Shop overview'
    site.enable_nav_sidebar = False      # the top menu bar replaces the long left-hand list
