"""Top menu bar for every admin page (see templates/admin/store/nav.html)."""
from django import template
from django.urls import NoReverseMatch, reverse

register = template.Library()

# (menu title, entries).  Entry kinds:
#   ('model', 'ObjectName')                      -> that model's list page
#   ('add', 'ObjectName', 'Label')               -> that model's "add new" page
#   ('page', 'url_name', 'Label', 'permission')  -> one of the custom pages
MENU = [
    ('Orders', [
        ('page', 'store_payments', 'Payments', 'store.view_order'),
        ('model', 'Order'), ('model', 'Cart'), ('model', 'ProductReview'),
        ('model', 'RestockAlert'), ('model', 'ContactInquiry'),
    ]),
    ('Products', [
        ('model', 'Product'), ('add', 'Product', '+ Add product'),
        ('page', 'store_inventory', 'Inventory & stock', 'store.view_product'),
        ('model', 'ProductColor'), ('model', 'Category'), ('model', 'FilterOption'),
    ]),
    ('Offers', [
        ('model', 'Coupon'), ('model', 'BogoOffer'), ('model', 'QuantityOffer'), ('model', 'Notification'),
    ]),
    ('People', [
        ('model', 'User'), ('model', 'Group'), ('model', 'EmailAddress'),
        ('model', 'SocialAccount'), ('model', 'AdminLoginAttempt'),
    ]),
    ('Settings', [
        ('model', 'PaymentSettings'),
    ]),
]


def _is_on(path, url, exact=False):
    if not url:
        return False
    return path == url if exact else path.startswith(url)


@register.inclusion_tag('admin/store/nav.html', takes_context=True)
def mc_nav(context):
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated and user.is_staff) or context.get('is_popup'):
        return {'show': False}

    path = request.path
    by_name = {}
    for app in context.get('available_apps') or []:
        for m in app.get('models', []):
            by_name[m['object_name']] = m

    used, groups = set(), []
    for title, entries in MENU:
        items = []
        for e in entries:
            if e[0] == 'model':
                m = by_name.get(e[1])
                if m and m.get('admin_url'):
                    used.add(e[1])
                    items.append({'label': m['name'], 'url': m['admin_url'], 'on': _is_on(path, m['admin_url'])})
            elif e[0] == 'add':
                m = by_name.get(e[1])
                if m and m.get('add_url'):
                    items.append({'label': e[2], 'url': m['add_url'], 'add': True, 'on': path == m['add_url']})
            elif user.has_perm(e[3]):
                try:
                    url = reverse('admin:' + e[1])
                except NoReverseMatch:
                    continue
                items.append({'label': e[2], 'url': url, 'on': _is_on(path, url)})
        if items:
            groups.append({'title': title, 'items': items, 'active': any(i['on'] and not i.get('add') for i in items)})

    # Anything not placed above still gets a link, so no section is ever unreachable.
    rest = [{'label': m['name'], 'url': m['admin_url'], 'on': _is_on(path, m['admin_url'])}
            for n, m in by_name.items() if n not in used and m.get('admin_url')]
    if rest:
        groups.append({'title': 'More', 'items': rest, 'active': any(i['on'] for i in rest)})

    home_url = reverse('admin:index')
    ctx = {'show': True, 'home_url': home_url, 'home_on': path == home_url, 'groups': groups}
    if user.has_perm('store.view_order'):
        from store.admin_dashboard import _to_ship
        ship_url = reverse('admin:store_ship')
        ctx.update({'ship_url': ship_url, 'ship_on': _is_on(path, ship_url), 'ship_count': _to_ship().count()})
    return ctx
