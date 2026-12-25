"""
Shared product-listing filter logic.

Every listing page (home "Shop All", collections, collection detail, search,
sale) uses the helpers below, so filter names, price buckets and colour slugs
are defined exactly once.

URL parameters understood everywhere:
    cat      root category slug (home only; 'sale' = discounted items)
    sub      sub-category / style slug  (legacy alias: style)
    color    colour slug, e.g. 'emerald-green', 'multicolour'
    price    one of PRICE_BUCKETS keys
    occasion occasion slug (FilterOption or built-in)
    finish   metal / finish slug
    special  comma-separated subset of SPECIAL_KEYS
    sort     one of SORT_KEYS
"""
import re
from datetime import timedelta
from decimal import Decimal

from django.http import QueryDict
from django.utils import timezone
from django.utils.text import slugify


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

_MULTI_RE = re.compile(r'^multi[\s\-_]*colou?r(ed|s)?$')
COLOR_ALIASES = {
    'yello': 'yellow',
    'multi': 'multicolour',
    'multicolor': 'multicolour',
    'multi-color': 'multicolour',
    'multi-colour': 'multicolour',
    'multicoloured': 'multicolour',
    'multicolored': 'multicolour',
}


def color_slug(name):
    """Normalise a colour/variant name to the slug used by the colour filter.

    'Emerald Green' -> 'emerald-green', 'Multi Colour' / 'Multicolor' -> 'multicolour'.
    """
    raw = (name or '').strip().lower()
    if not raw:
        return ''
    if _MULTI_RE.match(raw):
        return 'multicolour'
    slug = slugify(raw)
    return COLOR_ALIASES.get(slug, slug)


# Display info for well-known colour slugs; anything else gets its name from the
# variant and its swatch from models.resolve_color_hex().
COLOR_HEX_MAP = {
    'blue': {'name': 'Blue', 'hex': '#2563EB'},
    'pink': {'name': 'Pink', 'hex': '#EC4899'},
    'green': {'name': 'Green', 'hex': '#059669'},
    'purple': {'name': 'Purple', 'hex': '#9333EA'},
    'crystal': {'name': 'Crystal', 'hex': '#CBD5E1'},
    'white': {'name': 'White', 'hex': '#F1F5F9'},
    'yellow': {'name': 'Yellow', 'hex': '#EAB308'},
    'gold': {'name': 'Gold', 'hex': '#D4AF37'},
    'black': {'name': 'Black', 'hex': '#1E293B'},
    'multicolour': {'name': 'Multicolour', 'hex': 'linear-gradient(135deg, #FF00E5 0%, #FF2E2E 35%, #FFE600 65%, #00D9FF 100%)'},
    'ruby': {'name': 'Ruby', 'hex': '#E11D48'},
    'silver': {'name': 'Silver', 'hex': '#94A3B8'},
}


# ---------------------------------------------------------------------------
# Price buckets (single source of truth for every page)
# ---------------------------------------------------------------------------

# key, label, min (inclusive), max (exclusive). These four are shown as filter pills.
PRICE_BUCKETS = [
    ('under-499', 'Under ₹499', None, Decimal('499')),
    ('499-999', '₹499 – ₹999', Decimal('499'), Decimal('999')),
    ('999-1999', '₹999 – ₹1,999', Decimal('999'), Decimal('2000')),
    ('above-2000', 'Luxury Above ₹2,000', Decimal('2000'), None),
]
# Shortcut ranges used by banner/menu links (e.g. "Shop under ₹299"); valid in URLs but not shown as pills.
PRICE_SHORTCUTS = [
    ('under-299', 'Under ₹299', None, Decimal('299')),
    ('under-999', 'Under ₹999', None, Decimal('999')),
    ('above-1499', 'Above ₹1,499', Decimal('1499'), None),
]
PRICE_BUCKET_MAP = {k: (label, lo, hi) for k, label, lo, hi in PRICE_BUCKETS + PRICE_SHORTCUTS}

SPECIAL_LABELS = {
    'instock': 'In Stock Only',
    'sale': 'On Sale / Deals',
    'new': 'New Drop',
}
SPECIAL_KEYS = tuple(SPECIAL_LABELS)

SORT_LABELS = {
    'featured': 'Featured',
    'price-asc': 'Price: Low to High',
    'price-desc': 'Price: High to Low',
    'newest': 'New Arrivals',
}
SORT_KEYS = tuple(SORT_LABELS)

# "New Drop" = added to the catalogue within this many days.
NEW_ARRIVAL_DAYS = 7

FILTER_PARAMS = ('cat', 'sub', 'color', 'price', 'occasion', 'finish', 'special', 'sort')

MAX_SEARCH_LENGTH = 100


def clean_search_query(raw):
    """Strip characters Postgres rejects (NUL) and cap the length."""
    q = (raw or '').replace('\x00', '').strip()
    return q[:MAX_SEARCH_LENGTH]


# ---------------------------------------------------------------------------
# Per-product facts used by filters (all variant-aware)
# ---------------------------------------------------------------------------

def _price_in_bucket(price, key):
    _label, lo, hi = PRICE_BUCKET_MAP[key]
    if lo is not None and price < lo:
        return False
    if hi is not None and price >= hi:
        return False
    return True


def product_prices(product):
    """All prices a shopper can actually pay for this product (one per available variant)."""
    variants = product.available_colors
    if variants:
        return sorted({Decimal(c.effective_price) for c in variants})
    return [Decimal(product.price)]


def product_is_new(product, now=None):
    created = getattr(product, 'created', None)
    if not created:
        return False
    now = now or timezone.now()
    return created >= now - timedelta(days=NEW_ARRIVAL_DAYS)


def price_bucket_keys(product):
    """Bucket keys this product matches (any purchasable price inside the bucket)."""
    prices = product_prices(product)
    return [k for k in PRICE_BUCKET_MAP if any(_price_in_bucket(p, k) for p in prices)]


# ---------------------------------------------------------------------------
# Facet counts
# ---------------------------------------------------------------------------

def color_facets(products):
    """Distinct colour slugs present in the products, with counts, labels and swatches."""
    from .models import resolve_color_hex

    counts, names, hexes = {}, {}, {}
    for p in products:
        for tag in p.color_tags:
            counts[tag] = counts.get(tag, 0) + 1
        for c in p.available_colors:
            s = color_slug(c.name)
            names.setdefault(s, c.name.strip())
            hexes.setdefault(s, c.display_bg or resolve_color_hex(c.name, c.hex_code))

    facets = []
    for slug, count in counts.items():
        info = COLOR_HEX_MAP.get(slug)
        if info:
            name, hex_ = info['name'], info['hex']
        else:
            name = names.get(slug) or slug.replace('-', ' ').title()
            hex_ = hexes.get(slug) or resolve_color_hex(name)
        facets.append({'slug': slug, 'name': name, 'hex': hex_, 'count': count})
    facets.sort(key=lambda x: (-x['count'], x['name']))
    return facets


def price_facets(products):
    """[{'key', 'label', 'count'}] for every bucket with at least one product."""
    counts = {k: 0 for k in PRICE_BUCKET_MAP}
    for p in products:
        for k in price_bucket_keys(p):
            counts[k] += 1
    return [
        {'key': k, 'label': label, 'count': counts[k]}
        for k, label, _lo, _hi in PRICE_BUCKETS
        if counts[k]
    ]


def special_facets(products, now=None):
    now = now or timezone.now()
    counts = {
        'instock': sum(1 for p in products if p.in_stock),
        'sale': sum(1 for p in products if p.is_on_sale),
        'new': sum(1 for p in products if product_is_new(p, now)),
    }
    return [
        {'key': k, 'label': SPECIAL_LABELS[k], 'count': counts[k]}
        for k in SPECIAL_KEYS
        if counts[k]
    ]


# ---------------------------------------------------------------------------
# Parsing + applying filters
# ---------------------------------------------------------------------------

def _one(params, name, allowed, aliases=None):
    """Return a validated single value for `name`, or 'all'."""
    raw = (params.get(name) or '').strip().lower()
    if aliases:
        raw = aliases.get(raw, raw)
    return raw if raw in allowed else 'all'


def parse_filter_state(params, *, subs=(), colors=(), occasions=(), finishes=(),
                       cats=(), occasion_aliases=None):
    """Validate query params against the values that actually exist on the page.

    Unknown values are dropped (never echoed back), so the URL can't inject
    labels, and a stale link simply shows the unfiltered list.
    """
    params = params or QueryDict()
    sub_raw = params.get('sub') or params.get('style') or ''
    color_raw = params.get('color') or ''
    specials = []
    for part in (params.get('special') or '').lower().split(','):
        part = part.strip()
        if part in SPECIAL_KEYS and part not in specials:
            specials.append(part)

    sub = sub_raw.strip().lower()
    color = color_slug(color_raw)
    return {
        'cat': _one(params, 'cat', set(cats) | {'sale'}) if cats else 'all',
        'sub': sub if sub in set(subs) else 'all',
        'color': color if color in set(colors) else 'all',
        'price': _one(params, 'price', PRICE_BUCKET_MAP),
        'occasion': _one(params, 'occasion', set(occasions), occasion_aliases),
        'finish': _one(params, 'finish', set(finishes)),
        'special': specials,
        'sort': _one(params, 'sort', SORT_KEYS) if params.get('sort') else 'featured',
    }


def active_filter_count(state):
    n = sum(1 for k in ('cat', 'sub', 'color', 'price', 'occasion', 'finish') if state.get(k, 'all') != 'all')
    return n + len(state.get('special') or [])


def product_matches(p, state, now=None):
    cat = state.get('cat', 'all')
    if cat == 'sale':
        if not p.is_on_sale:
            return False
    elif cat != 'all':
        # A piece belongs to ONE main category: the one its own category sits in (a stud is never a bracelet).
        own = (p.category.slug.lower() if p.category else '')
        parent = (p.category.parent.slug.lower() if p.category and p.category.parent_id else '')
        if cat not in {own, parent}:
            return False
    if state.get('sub', 'all') != 'all' and state['sub'] not in p.style_tags:
        return False
    if state.get('color', 'all') != 'all' and state['color'] not in p.color_tags:
        return False
    if state.get('price', 'all') != 'all' and state['price'] not in price_bucket_keys(p):
        return False
    if state.get('occasion', 'all') != 'all' and state['occasion'] not in p.occasion_tags:
        return False
    if state.get('finish', 'all') != 'all' and state['finish'] not in p.metal_finish_tags:
        return False
    for sp in state.get('special') or []:
        if sp == 'instock' and not p.in_stock:
            return False
        if sp == 'sale' and not p.is_on_sale:
            return False
        if sp == 'new' and not product_is_new(p, now):
            return False
    return True


def apply_filters(products, state):
    now = timezone.now()
    return [p for p in products if product_matches(p, state, now)]


def root_slug(p):
    cat = p.category
    if cat is None:
        return ''
    return (cat.parent.slug if cat.parent_id and cat.parent else cat.slug).lower()


def featured_mix(products, avoid=()):
    """The "Featured" order: take the pieces round-robin across the main categories (earring, necklace, ring, bracelet ...)
    so the first row shows variety. Pieces in `avoid` (shown at the top of other home sections) go to the back of their category."""
    avoid = set(avoid)
    groups, order = {}, []
    for p in products:
        g = root_slug(p)
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(p)
    for g in order:
        groups[g] = [p for p in groups[g] if p.pk not in avoid] + [p for p in groups[g] if p.pk in avoid]
    mixed, i = [], 0
    while len(mixed) < len(products):
        for g in order:
            if i < len(groups[g]):
                mixed.append(groups[g][i])
        i += 1
    return mixed


def sort_products(products, key):
    """Stable sort; always keeps in-stock items before sold-out items."""
    if key == 'price-asc':
        ordered = sorted(products, key=lambda p: product_prices(p)[0])
    elif key == 'price-desc':
        ordered = sorted(products, key=lambda p: product_prices(p)[0], reverse=True)
    elif key == 'newest':
        ordered = sorted(products, key=lambda p: p.created, reverse=True)
    else:
        ordered = list(products)
    return sorted(ordered, key=lambda p: 0 if p.in_stock else 1)


def state_querystring(state, extra=None):
    """Canonical query string for a filter state (used for pagination links)."""
    qd = QueryDict(mutable=True)
    for k, v in (extra or {}).items():
        if v:
            qd[k] = v
    for k in FILTER_PARAMS:
        v = state.get(k)
        if k == 'special':
            if v:
                qd[k] = ','.join(v)
        elif k == 'sort':
            if v and v != 'featured':
                qd[k] = v
        elif v and v != 'all':
            qd[k] = v
    return qd.urlencode()


def client_state(state, mode, extra_params=None):
    """JSON-safe config consumed by static/store/js/catalog_filters.js."""
    return {
        'mode': mode,  # 'client' = filter cards in the browser, 'server' = reload with params
        'state': state,
        'extraParams': extra_params or {},
        'priceLabels': {k: v[0] for k, v in PRICE_BUCKET_MAP.items()},
        'specialLabels': SPECIAL_LABELS,
    }


def attach_review_stats(products):
    """Populate _cached_review_count and _cached_average_rating on products in 1 SQL query."""
    prods = list(products)
    if not prods:
        return prods
    from django.db.models import Avg, Count
    from .models import ProductReview

    ids = {p.pk for p in prods}
    rows = (
        ProductReview.objects.filter(product_id__in=ids, is_approved=True)
        .values('product_id')
        .annotate(cnt=Count('id'), avg=Avg('rating'))
    )
    stats = {
        r['product_id']: (r['cnt'], round(float(r['avg']), 1) if r['avg'] else None)
        for r in rows
    }
    for p in prods:
        cnt, avg = stats.get(p.pk, (0, None))
        p._cached_review_count = cnt
        p._cached_average_rating = avg
    return prods
