# store/context_processors.py
import sys
import requests
from django.core.cache import cache
from django.db.models import Prefetch, Sum
from .models import Cart, CartGift, CartItem, Category, Notification, Product, Wishlist
from .views import _cart_id

WEDDING_OCCASIONS = [
    {
        'key': 'haldi',
        'name': 'Haldi Ceremony',
        'subtitle': 'Radiant Gold, Yellow & Kundan',
        'icon': 'fa-sun',
        'color': '#D97706',
        'bg': '#FEF3C7',
    },
    {
        'key': 'mehendi',
        'name': 'Mehendi Ceremony',
        'subtitle': 'Emerald Greens & Statement Cuffs',
        'icon': 'fa-leaf',
        'color': '#059669',
        'bg': '#D1FAE5',
    },
    {
        'key': 'sangeet',
        'name': 'Sangeet & Cocktail',
        'subtitle': 'Baguettes, Zircon & Royal Sapphire',
        'icon': 'fa-glass-cheers',
        'color': '#2563EB',
        'bg': '#DBEAFE',
    },
    {
        'key': 'bridal',
        'name': 'Grand Wedding & Bridal',
        'subtitle': 'Heritage Chokers with Maang Tikka',
        'icon': 'fa-crown',
        'color': '#DC2626',
        'bg': '#FEE2E2',
    },
    {
        'key': 'reception',
        'name': 'Reception Elegance',
        'subtitle': 'Tiara Sets & Solitaire Drops',
        'icon': 'fa-gem',
        'color': '#7C3AED',
        'bg': '#EDE9FE',
    },
]

def cart_item_count(request):
    # Don't run this logic if we are in the Django admin panel
    if 'admin' in request.path:
        return {}

    count = 0
    try:
        cart = Cart.objects.filter(cart_id=_cart_id(request), is_purchased=False).first()
        if not cart and hasattr(request, 'user') and request.user.is_authenticated:
            cart = Cart.objects.filter(user=request.user, is_purchased=False).first()
        if cart:
            count = CartItem.objects.filter(cart=cart, is_active=True).aggregate(total=Sum('quantity'))['total'] or 0
    except Exception:
        count = 0

    user_wishlist = []
    try:
        if hasattr(request, 'user') and request.user.is_authenticated:
            user_wishlist = list(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))
    except Exception:
        user_wishlist = []

    # Active Store Notifications & Announcements (global cached 60s, plus private per-user notifications)
    notifications = []
    announcements = []
    try:
        global_notifications = cache.get_or_set(
            'store_global_notifications',
            lambda: list(
                Notification.objects.filter(is_active=True, user__isnull=True)
                .select_related('product', 'category')[:10]
            ),
            60,
        )
        announcements = [n for n in global_notifications if n.show_in_announcement_bar]
        if hasattr(request, 'user') and request.user.is_authenticated:
            user_notifications = list(
                Notification.objects.filter(is_active=True, user=request.user)
                .select_related('product', 'category')[:10]
            )
            notifications = sorted(
                user_notifications + global_notifications,
                key=lambda n: n.created_at,
                reverse=True,
            )[:10]
        else:
            notifications = global_notifications
    except Exception:
        notifications = []
        announcements = []

    nav_categories = []
    try:
        nav_categories = cache.get_or_set(
            'store_nav_categories',
            lambda: list(
                Category.objects.filter(parent__isnull=True)
                .exclude(name__icontains='test')
                .exclude(slug__icontains='test')
                .prefetch_related(Prefetch('subcategories', queryset=Category.objects.order_by('order', 'id')))
                .order_by('order', 'id')
            ),
            60,
        )
    except Exception:
        nav_categories = []

    nav_by_slug = {c.slug.lower(): c for c in nav_categories}
    earrings_cat = nav_by_slug.get('earrings')
    necklaces_cat = nav_by_slug.get('necklaces')
    rings_cat = nav_by_slug.get('rings')
    bracelets_cat = nav_by_slug.get('bracelets')

    other_sub_items = []
    try:
        nonempty_cat_ids = cache.get_or_set(
            'store_nonempty_cat_ids',
            lambda: (
                set(Product.objects.filter(is_active=True, category__isnull=False).values_list('category_id', flat=True))
                | set(Product.objects.filter(is_active=True, sub_categories__isnull=False).values_list('sub_categories__id', flat=True))
            ),
            60,
        )
    except Exception:
        nonempty_cat_ids = set()

    def _has_products(cat):
        if not cat:
            return False
        if not nonempty_cat_ids:
            return True
        ids = {cat.id} | {s.id for s in cat.subcategories.all()}
        return bool(ids & nonempty_cat_ids)

    if rings_cat and not _has_products(rings_cat):
        rings_cat = None
    if bracelets_cat and not _has_products(bracelets_cat):
        bracelets_cat = None
    nav_categories = [c for c in nav_categories if _has_products(c)]

    for c in nav_categories:
        if c.slug.lower() not in {'earrings', 'necklaces'}:
            for sub in c.subcategories.all():
                if not nonempty_cat_ids or sub.id in nonempty_cat_ids:
                    other_sub_items.append({'parent_slug': c.slug, 'sub': sub})

    def _fetch_currency_rates():
        defaults = {
            'USD': 1.0 / 85.0,
            'GBP': 1.0 / 108.0,
            'EUR': 1.0 / 92.0,
            'AED': 3.6725 / 85.0,
            'CAD': 1.40 / 85.0,
            'RUB': 100.0 / 85.0,
        }
        if 'test' in sys.argv:
            return defaults
        try:
            resp = requests.get('https://open.er-api.com/v6/latest/INR', timeout=1.5)
            if resp.status_code == 200:
                rates_data = resp.json().get('rates') or {}
                out = {}
                for code, fallback in defaults.items():
                    val = float(rates_data.get(code) or 0)
                    out[code] = val if 0.001 < val < 500.0 else fallback
                return out
        except Exception:
            pass
        return defaults

    try:
        currency_rates = cache.get_or_set('store_currency_rates_v2', _fetch_currency_rates, 21600)
    except Exception:
        currency_rates = {
            'USD': 1.0 / 85.0,
            'GBP': 1.0 / 108.0,
            'EUR': 1.0 / 92.0,
            'AED': 3.6725 / 85.0,
            'CAD': 1.40 / 85.0,
            'RUB': 100.0 / 85.0,
        }

    return {
        'cart_count': count,
        'user_wishlist': user_wishlist,
        'store_notifications': notifications,
        'store_notifications_count': len(notifications),
        'store_announcements': announcements,
        'nav_categories': nav_categories,
        'nav_earrings_cat': earrings_cat,
        'nav_necklaces_cat': necklaces_cat,
        'nav_rings_cat': rings_cat,
        'nav_bracelets_cat': bracelets_cat,
        'nav_other_sub_items': other_sub_items,
        'wedding_occasions': WEDDING_OCCASIONS,
        'usd_per_inr': currency_rates.get('USD', 1.0 / 85.0),
        'currency_rates': currency_rates,
    }
