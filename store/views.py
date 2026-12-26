import logging
import json
import re
import time
import unicodedata
import uuid
from django.utils.html import strip_tags
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
import random
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django import forms
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from .models import Product
from django.db.models import Q
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpResponse, JsonResponse
from urllib.parse import urlencode

from .forms import AccountProfileForm, CustomRegistrationForm
from .models import (
    Cart, CartGift, CartItem, Category, ContactInquiry, Coupon, FilterOption, Order, OrderItem, Product, ProductColor, ProductReview, Profile, RestockAlert, Wishlist
)
from .catalog import (
    featured_mix,
    SORT_LABELS, active_filter_count, apply_filters, attach_review_stats, clean_search_query, client_state,
    color_facets, parse_filter_state, price_facets, product_matches, sort_products, special_facets, state_querystring,
)
from .offers import (
    add_gift, attach_offers, auto_fill_single_gift, calculate as calculate_offers, eligible_gifts,
    gift_slots_left, live_offers, live_quantity_offers, offer_by_main, sync_gifts,
)

logger = logging.getLogger(__name__)

from .inventory import OutOfStock, available_quantity, resolve_variant, take as take_stock  # noqa: E402


# ---------------------------------------------------------------------------
# STOREFRONT
# ---------------------------------------------------------------------------

def all_products(request):
    # Only fetch active products with prefetched relations for instant loading
    all_active = list(Product.objects.filter(is_active=True).select_related('category', 'category__parent').prefetch_related('colors', 'sub_categories__parent', 'category__subcategories', 'category__parent__subcategories', 'gallery_images').order_by('-created'))
    attach_review_stats(all_active)
    # 4 newest active products for Latest Arrivals showcase
    recent_products = all_active[:4]
    # Include all active products in "Shop All" so counts match /collections/
    product_list = all_active

    # Root categories for filter tabs (Earrings, Necklaces, Rings, Bracelets)
    categories = list(Category.objects.filter(parent__isnull=True).exclude(name__icontains='test').exclude(slug__icontains='test').order_by('order', 'id'))

    # Offer badges ("Buy 1 Get 1 Free") for every card on the page
    offers = live_offers()
    q_offers = live_quantity_offers()
    attach_offers(recent_products, offers, q_offers)

    # Only feature products with a main image in homepage showcases/trending sections
    active_with_img = [p for p in all_active if p.image]

    # Real popularity numbers: units sold (paid, not cancelled) and how many people hearted each piece
    from django.db.models import Count, Sum
    from .models import OrderItem
    sold = dict(
        OrderItem.objects.filter(order__is_paid=True, is_free_gift=False).exclude(order__status='CANCELLED')
        .values_list('product_id').annotate(n=Sum('quantity')).values_list('product_id', 'n')
    )
    hearted = dict(Wishlist.objects.values_list('product_id').annotate(n=Count('id')).values_list('product_id', 'n'))
    stocked = [p for p in active_with_img if p.in_stock] or active_with_img

    # 1) Trending Items: admin-ticked pieces first, then the most hearted pieces
    ticked = [p for p in stocked if getattr(p, 'is_trending', False)]
    by_hearts = sorted((p for p in stocked if p not in ticked), key=lambda p: (-hearted.get(p.pk, 0), -p.pk))
    trending_items = (ticked + by_hearts)[:30]
    top_trending = {p.pk for p in trending_items[:4]}

    # 2) Trending Bestsellers: best-selling pieces (then most hearted, then older classics), never the Trending Items top row
    ranked = sorted(stocked, key=lambda p: (-sold.get(p.pk, 0), -hearted.get(p.pk, 0), p.pk))
    trending_products = ([p for p in ranked if p.pk not in top_trending] or ranked)[:8]
    top_best = {p.pk for p in trending_products}

    # 3) Shop All: Featured order = one piece from each main category per row, avoiding what the sections above show
    product_list = featured_mix(product_list, avoid=top_trending | top_best)
    attach_offers(trending_products, offers, q_offers)
    attach_offers(trending_items, offers, q_offers)

    # "Shop All" filters run on the server (before pagination) so every page is filtered
    listing = _build_listing(
        request, product_list, mode='server',
        cats=[c.slug.lower() for c in categories],
        anchor='all-products',
    )
    page_obj = Paginator(listing['filtered'], 20).get_page(request.GET.get('page'))

    attach_offers(page_obj.object_list, offers, q_offers)

    # Collection Showcases: up to 4 products per root category for homepage variety
    collection_showcases = []
    for cat in categories:
        cat_products = [
            p for p in active_with_img
            if p.category_id == cat.id
            or (p.category and p.category.parent_id == cat.id)
        ]
        if cat_products:
            featured = cat_products[:4]
            attach_offers(featured, offers, q_offers)
            collection_showcases.append({
                'category': cat,
                'products': featured,
                'total_count': len(cat_products),
            })

    # Featured UGC Reviews for Social Proof Wall
    ugc_reviews = list(ProductReview.objects.filter(is_approved=True).select_related('product').order_by('-helpful_count', '-created_at')[:8])

    # IDs of products the logged-in user has hearted (used to paint the hearts + header badge)
    user_wishlist = []
    if request.user.is_authenticated:
        user_wishlist = list(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))

    # 6 diverse/random active products with images for "Styled By You"
    prods_with_img = [p for p in all_active if p.image]
    if len(prods_with_img) >= 6:
        styled_products = random.sample(prods_with_img, 6)
    else:
        styled_products = prods_with_img

    # Distinct real product photos for homepage story bubbles
    used_bubble_ids = set()

    def _pick_bubble(pred):
        for p in active_with_img:
            if p.pk not in used_bubble_ids and pred(p):
                used_bubble_ids.add(p.pk)
                return p
        return next((p for p in active_with_img if pred(p)), None)

    story_bubbles = {
        'earrings': _pick_bubble(lambda p: product_matches(p, {'cat': 'earrings'})),
        'necklaces': _pick_bubble(lambda p: product_matches(p, {'cat': 'necklaces'})),
        'chokers': _pick_bubble(lambda p: 'choker' in p.title.lower() or 'chokers-sets' in p.style_tags or 'chokers-sets-1' in p.style_tags),
        'rings': _pick_bubble(lambda p: product_matches(p, {'cat': 'rings'})),
        'bracelets': _pick_bubble(lambda p: product_matches(p, {'cat': 'bracelets'})),
        'wedding': _pick_bubble(lambda p: 'wedding-bridal' in p.occasion_tags),
        'antitarnish': _pick_bubble(lambda p: 'anti-tarnish-gold' in p.metal_finish_tags),
        'under499': _pick_bubble(lambda p: product_matches(p, {'price': 'under-499'})),
        'sale': _pick_bubble(lambda p: p.is_on_sale),
    }

    return render(request, 'store/index.html', {
        **listing['context'],
        'page_obj': page_obj,
        'catalog_total': len(product_list),
        'categories': categories,
        'recent_products': recent_products,
        'trending_products': trending_products,
        'trending_items': trending_items,
        'collection_showcases': collection_showcases,
        'ugc_reviews': ugc_reviews,
        'styled_products': styled_products,
        'story_bubbles': story_bubbles,
        'user_wishlist': user_wishlist,
    })

# Trust words shown on every product page.
# The first three are shown on EVERY product. Each product also gets a few extra words picked
# from the pool below. The pick is "random" but fixed per product (it does not change on refresh).
# Edit the wording here whenever you like: (font-awesome icon, text)
TRUST_CORE = [
    ('fa-gem', 'Best Quality'),
    ('fa-truck-fast', 'Free Delivery'),
    ('fa-tags', 'Best Price'),
]
TRUST_POOL = [
    ('fa-wand-magic-sparkles', 'Anti-Tarnish Finish'),
    ('fa-hand-holding-heart', 'Handcrafted Design'),
    ('fa-lock', 'Secure Payment'),
    ('fa-headset', 'Quick WhatsApp Support'),
    ('fa-heart', 'Customer Favourite'),
    ('fa-box-open', 'Velvet Packaging'),
    ('fa-sun', 'Everyday Wear'),
    ('fa-fire', 'Trending Now'),
    ('fa-handshake', 'Trusted Seller'),
    ('fa-hourglass-half', 'Made to Last'),
]


def _trust_words(product, extra=3):
    """The 3 core words + `extra` more picked from the pool; the same words for the same product every time."""
    picks = random.Random(product.pk).sample(TRUST_POOL, extra)
    return TRUST_CORE + picks


def product_detail(request, pk):
    # Prevents users from accessing hidden products via direct URL links
    product = get_object_or_404(
        Product.objects.select_related('category', 'offer_partner_product')
        .prefetch_related('colors__gallery_images', 'gallery_images', 'sub_categories'),
        pk=pk, is_active=True
    )
    all_live_offers = live_offers()
    all_q_offers = live_quantity_offers()
    attach_offers([product], all_live_offers, all_q_offers)
    # product.offer / offer: the live offer for this product (or None) - explain it on the page
    gift_choices = eligible_gifts(product.offer) if product.offer else []

    # Check if a specific colour or variant was requested via ?variant= or ?color=
    requested_variant = request.GET.get('variant', '').strip()
    requested_color = request.GET.get('color', '').strip()
    selected_color_obj = None
    colors = product.available_colors
    if requested_variant and colors:
        for c in colors:
            if str(c.id) == requested_variant or (c.sku and c.sku.lower() == requested_variant.lower()):
                selected_color_obj = c
                break
    if not selected_color_obj and requested_color and colors:
        for c in colors:
            if c.name.lower() == requested_color.lower():
                selected_color_obj = c
                break
    if not selected_color_obj and colors:
        # Pre-select first in-stock variant, or first variant if all out of stock
        selected_color_obj = next((c for c in colors if c.in_stock), colors[0])

    # Curated "You May Also Like" / Related Products Recommendations
    suggested_products = []
    existing_ids = [product.pk]
    base_suggest_qs = Product.objects.filter(is_active=True, stock__gt=0).select_related('category', 'offer_partner_product').prefetch_related('colors', 'gallery_images')

    # 1. First, check explicitly paired pieces via product.pair_with
    pair_qs = list(product.pair_with.filter(is_active=True, stock__gt=0).select_related('category').prefetch_related('colors', 'gallery_images').exclude(pk=product.pk)[:4])
    suggested_products.extend(pair_qs)
    existing_ids.extend([p.pk for p in pair_qs])

    # 2. Match products in same category or matching color/style
    if len(suggested_products) < 4:
        cat_filter = Q(category=product.category) if product.category else Q()
        color_tags = [t.replace('-', ' ') for t in product.color_tags]
        color_filter = Q()
        if color_tags:
            for tag in color_tags:
                color_filter |= Q(title__icontains=tag)

        # Same category + matching color first
        if color_tags:
            matched_color_qs = list(
                base_suggest_qs
                .filter(cat_filter & color_filter)
                .exclude(pk__in=existing_ids)[:4]
            )
            suggested_products.extend(matched_color_qs)
            existing_ids.extend([p.pk for p in matched_color_qs])

        # Same category
        if len(suggested_products) < 4 and product.category:
            same_cat_qs = list(
                base_suggest_qs.filter(category=product.category)
                .exclude(pk__in=existing_ids)[: 4 - len(suggested_products)]
            )
            suggested_products.extend(same_cat_qs)
            existing_ids.extend([p.pk for p in same_cat_qs])

        # Complementary active pieces from other collections
        if len(suggested_products) < 4:
            other_qs = list(
                base_suggest_qs
                .exclude(pk__in=existing_ids)[: 4 - len(suggested_products)]
            )
            suggested_products.extend(other_qs)

    attach_offers(suggested_products, all_live_offers, all_q_offers)

    # Customer Reviews & Photo UGC (single query, aggregated in Python)
    reviews_qs = list(product.reviews.filter(is_approved=True).select_related('user').order_by('-created_at'))
    total_reviews = len(reviews_qs)
    if total_reviews > 0:
        avg_rating = round(sum(r.rating for r in reviews_qs) / total_reviews, 1)
        stars_5 = sum(1 for r in reviews_qs if r.rating == 5)
        stars_4 = sum(1 for r in reviews_qs if r.rating == 4)
        stars_3 = sum(1 for r in reviews_qs if r.rating == 3)
        stars_2 = sum(1 for r in reviews_qs if r.rating == 2)
        stars_1 = sum(1 for r in reviews_qs if r.rating == 1)
        pct_5 = round((stars_5 / total_reviews) * 100)
        pct_4 = round((stars_4 / total_reviews) * 100)
        pct_3 = round((stars_3 / total_reviews) * 100)
        pct_2 = round((stars_2 / total_reviews) * 100)
        pct_1 = round((stars_1 / total_reviews) * 100)
        photo_reviews = [r for r in reviews_qs if r.display_image_url]
    else:
        avg_rating = 0
        stars_5, stars_4, stars_3, stars_2, stars_1 = 0, 0, 0, 0, 0
        pct_5, pct_4, pct_3, pct_2, pct_1 = 0, 0, 0, 0, 0
        photo_reviews = []

    rating_stats = {
        'average': avg_rating,
        'total': total_reviews,
        'stars_5': stars_5,
        'stars_4': stars_4,
        'stars_3': stars_3,
        'stars_2': stars_2,
        'stars_1': stars_1,
        'pct_5': pct_5,
        'pct_4': pct_4,
        'pct_3': pct_3,
        'pct_2': pct_2,
        'pct_1': pct_1,
        'photo_count': len(photo_reviews),
        'recommended_pct': 0 if total_reviews == 0 else min(100, round(((stars_5 + stars_4) / max(total_reviews, 1)) * 100)),
    }

    quantity_offer = getattr(product, 'quantity_offer', None)

    return render(request, 'store/product_detail.html', {
        'product': product,
        'offer': product.offer,
        'quantity_offer': quantity_offer,
        'gift_choices': gift_choices,   # free gifts the customer can pick (active + in stock)
        'trust_words': _trust_words(product),   # [(icon, text), ...] shown under the price
        'selected_color_obj': selected_color_obj,
        'suggested_products': suggested_products[:4],
        'reviews': reviews_qs[:30],
        'photo_reviews': photo_reviews[:16],
        'rating_stats': rating_stats,
        'outfit_choices': ProductReview.OUTFIT_TAG_CHOICES,
    })


@require_POST
def add_product_review(request, pk):
    """
    Submits a customer rating, feedback, outfit styling tag, and optional photo UGC.
    """
    product = get_object_or_404(Product, pk=pk, is_active=True)

    # Trim to the database column sizes (a too-long value used to crash the save) and strip HTML
    name = strip_tags(request.POST.get('name', '')).strip()[:120]
    email = request.POST.get('email', '').strip()[:254]
    rating_raw = request.POST.get('rating', '5').strip()
    headline = strip_tags(request.POST.get('headline', '')).strip()[:200]
    review_text = strip_tags(request.POST.get('review_text', '')).strip()[:3000]
    outfit_tag = request.POST.get('outfit_tag', '').strip()
    if outfit_tag not in {choice[0] for choice in ProductReview.OUTFIT_TAG_CHOICES}:
        outfit_tag = ''
    if email:
        try:
            validate_email(email)
        except ValidationError:
            email = ''   # the email is optional and private: drop an invalid one instead of failing
    uploaded_image = request.FILES.get('image')

    # Simple spam brake: one review per 30 seconds from the same browser session
    _now_ts = time.time()
    if _now_ts - request.session.get('last_review_ts', 0) < 30:
        _msg = 'Please wait a moment before submitting another review.'
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
            return JsonResponse({'status': 'error', 'message': _msg}, status=429)
        messages.error(request, _msg)
        return redirect('store:product_detail', pk=product.pk)

    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest' or
        'application/json' in request.headers.get('Accept', '')
    )

    if not name or not review_text:
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': 'Please provide your name and review message.'}, status=400)
        messages.error(request, 'Please provide your name and review message.')
        return redirect('store:product_detail', pk=product.pk)

    if uploaded_image:
        if uploaded_image.size > 4 * 1024 * 1024:
            msg = 'Review image must be under 4 MB.'
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect('store:product_detail', pk=product.pk)
        img_field = forms.ImageField()
        try:
            uploaded_image = img_field.clean(uploaded_image)
        except forms.ValidationError:
            msg = 'Please upload a valid image file (JPG, PNG, or WEBP).'
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect('store:product_detail', pk=product.pk)

    try:
        rating = int(rating_raw)
        rating = max(1, min(5, rating))
    except (ValueError, TypeError):
        rating = 5

    is_verified = (
        request.user.is_authenticated and
        OrderItem.objects.filter(order__user=request.user, product=product)
        .exclude(order__status='CANCELLED')
        .exists()
    )

    review = ProductReview(
        product=product,
        user=request.user if request.user.is_authenticated else None,
        name=name,
        email=email,
        rating=rating,
        headline=headline,
        review_text=review_text,
        outfit_tag=outfit_tag,
        is_verified=is_verified,
        # Verified buyers are published at once; everyone else waits for approval in Admin > Reviews
        is_approved=is_verified,
    )
    if uploaded_image:
        review.image = uploaded_image
    review.save()
    request.session['last_review_ts'] = _now_ts

    thanks = ('Thank you! Your review has been published.' if is_verified
              else 'Thank you! Your review will appear on the page once our team approves it.')
    if is_ajax:
        return JsonResponse({
            'status': 'success',
            'message': thanks,
            'review_id': review.pk,
        })

    messages.success(request, thanks)
    return redirect(f"{reverse('store:product_detail', args=[product.pk])}#customer-reviews")


@require_POST
def vote_review_helpful(request, review_id):
    """
    Helpful vote counter for social proof.
    """
    review = get_object_or_404(ProductReview, pk=review_id, is_approved=True)
    voted_key = f'voted_review_{review_id}'
    if request.session.get(voted_key):
        return JsonResponse({
            'status': 'already_voted',
            'helpful_count': review.helpful_count,
            'message': 'You have already marked this review as helpful.'
        })

    ProductReview.objects.filter(pk=review_id).update(helpful_count=F('helpful_count') + 1)
    review.refresh_from_db(fields=['helpful_count'])
    request.session[voted_key] = True
    return JsonResponse({
        'status': 'success',
        'helpful_count': review.helpful_count,
        'message': 'Thank you for your feedback!'
    })

# ---------------------------------------------------------------------------
# CART HELPERS
# ---------------------------------------------------------------------------

def _cart_id(request):
    """
    Return this visitor's active cart id and remember it in the session.
    """
    cart_id = request.session.get('cart_id')
    if not cart_id:
        if request.session.session_key:
            cart_id = request.session.session_key
        else:
            cart_id = uuid.uuid4().hex
        request.session['cart_id'] = cart_id
    return cart_id


def _sync_cart_user(request, cart):
    """Sync authenticated user and latest customer details to cart for admin follow-ups."""
    if not cart:
        return
    changed = False
    if request.user.is_authenticated:
        if cart.user_id != request.user.id:
            cart.user = request.user
            changed = True
        full_name = request.user.get_full_name() or request.user.first_name or request.user.username
        if not cart.customer_name and full_name:
            cart.customer_name = full_name
            changed = True
        if not cart.customer_email and request.user.email:
            cart.customer_email = request.user.email
            changed = True
        if not cart.customer_phone:
            latest_order = Order.objects.filter(user=request.user).exclude(mobile_number='').order_by('-date_ordered').first()
            if latest_order and latest_order.mobile_number:
                cart.customer_phone = latest_order.mobile_number
                changed = True
    if changed:
        cart.save(update_fields=['user', 'customer_name', 'customer_email', 'customer_phone', 'updated_at'])


def _get_cart(request, create=False):
    cart_id = _cart_id(request)
    cart = Cart.objects.filter(cart_id=cart_id, is_purchased=False).first()
    if cart is None and request.user.is_authenticated:
        user_cart = Cart.objects.filter(user=request.user, is_purchased=False).first()
        if user_cart:
            cart = user_cart
            request.session['cart_id'] = cart.cart_id
    if cart is None and create:
        cart = Cart.objects.create(cart_id=cart_id)
    if cart:
        _sync_cart_user(request, cart)
    return cart


def _stock_problems(cart_items, pricing=None):
    """Return human-readable problems (empty list = everything is available).

    Quantities are added up per product colour across paid lines, chosen gifts and automatic
    free items, because they all leave the same shelf.
    """
    needed = {}   # (product_id, variant_id) -> [product, variant, qty]
    problems = []
    for item in cart_items:
        product = item.product
        if not product.is_active:
            problems.append(f"{product.title} is no longer available. Please remove it from your cart.")
            continue
        variant = resolve_variant(product, item.variant, item.color_name, item.quantity)
        entry = needed.setdefault((product.pk, variant.pk if variant else None), [product, variant, 0])
        entry[2] += item.quantity
    if pricing:
        free = [(g.product, g.quantity) for g in pricing.get('gifts', [])]
        free += [(f['product'], f['quantity']) for f in pricing.get('auto_free_items', [])]
        for product, qty in free:
            variant = resolve_variant(product, quantity=qty)
            entry = needed.setdefault((product.pk, variant.pk if variant else None), [product, variant, 0])
            entry[2] += qty

    for product, variant, qty in needed.values():
        have = available_quantity(product, variant)
        label = f"{product.title} in {variant.name}" if variant else product.title
        if have <= 0:
            problems.append(f"{label} is out of stock. Please remove it or choose another colour.")
        elif qty > have:
            problems.append(f"Only {have} of {label} left. Please reduce the quantity.")
    return problems


# ---------------------------------------------------------------------------
# CART VIEWS
# ---------------------------------------------------------------------------


def _cart_url():
    """Cart page, scrolled to the free-gift box."""
    return reverse('store:cart_detail') + '#gifts'


def _handle_gift_after_add(request, cart, product):
    """
    Called right after a product was put in the cart. If it has a free-gift offer:
      * ?gift=<id> / POST gift=<id> (chosen on the product page) -> add that gift,
      * only one gift possible -> add it automatically,
      * several gifts possible -> tell the customer to pick one.
    Returns True when the customer should land on the cart's gift box.
    """
    offer = offer_by_main(live_offers()).get(product.pk)
    if offer is None:
        return False

    wanted = request.POST.get('gift') or request.GET.get('gift') or ''
    if wanted.isdigit():
        ok, text = add_gift(cart, offer, int(wanted))
        (messages.success if ok else messages.error)(request, text)
        return True

    added = auto_fill_single_gift(cart, offer)
    if added:
        messages.success(request, f"Free gift added: {added.title}. You pay only for {product.title}.")
    elif eligible_gifts(offer) and gift_slots_left(cart, offer) > 0:
        messages.info(request, f"Choose your FREE gift with your {product.title} below.")
    return True


def _requested_variant(request, product):
    """Colour asked for via variant_id / selected_color, else the default colour (None if the product has none)."""
    variant_id = request.POST.get('variant_id') or request.GET.get('variant_id')
    selected_color = (request.POST.get('selected_color') or request.GET.get('selected_color') or '').strip()
    variant = None
    if variant_id:
        try:
            variant = product.colors.filter(pk=int(variant_id)).first()
        except (ValueError, TypeError):
            variant = None
    return resolve_variant(product, variant, selected_color)


def _requested_quantity(request):
    try:
        qty = int(request.POST.get('quantity') or request.GET.get('quantity') or 1)
    except (ValueError, TypeError):
        qty = 1
    return min(max(qty, 1), 99)


@require_POST
def add_cart(request, product_id):
    product = get_object_or_404(Product, id=product_id, is_active=True)
    is_fragment = request.headers.get('x-cart-fragment') == '1'
    is_ajax = not is_fragment and (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or request.content_type == 'application/json'
    )

    def fail(msg):
        if is_ajax:
            return JsonResponse({'status': 'error', 'error': msg}, status=400)
        messages.error(request, msg)
        if is_fragment:
            return cart_detail(request)
        return redirect('store:product_detail', pk=product.pk)

    variant_obj = _requested_variant(request, product)
    var_label = f" ({variant_obj.name})" if variant_obj else ""
    max_stock = available_quantity(product, variant_obj)
    if max_stock <= 0:
        return fail(f"Sorry, {product.title}{var_label} is out of stock.")

    cart = _get_cart(request, create=True)

    # The +/- buttons on the cart page send item_id: it must be a line of THIS product
    item_id = request.GET.get('item_id') or request.POST.get('item_id')
    cart_item = None
    if item_id and str(item_id).isdigit():
        cart_item = CartItem.objects.filter(pk=item_id, cart=cart, product=product, is_active=True).select_related('variant').first()
        if cart_item:
            variant_obj = resolve_variant(product, cart_item.variant, cart_item.color_name)
            var_label = f" ({variant_obj.name})" if variant_obj else ""
            max_stock = available_quantity(product, variant_obj)
    if cart_item is None:
        cart_item = CartItem.objects.filter(product=product, cart=cart, is_active=True, variant=variant_obj).first()

    qty_to_add = _requested_quantity(request)
    current_qty = cart_item.quantity if cart_item else 0
    if current_qty + qty_to_add > max_stock:
        return fail(f"Only {max_stock} of {product.title}{var_label} available. You already have {current_qty} in your cart.")

    if cart_item:
        cart_item.quantity += qty_to_add
        cart_item.variant = variant_obj
        cart_item.color_name = variant_obj.name if variant_obj else ''
        cart_item.save(update_fields=['quantity', 'variant', 'color_name'])
    else:
        CartItem.objects.create(
            product=product,
            cart=cart,
            variant=variant_obj,
            color_name=variant_obj.name if variant_obj else '',
            quantity=qty_to_add
        )

    went_to_gifts = _handle_gift_after_add(request, cart, product)

    if is_ajax:
        total_items = sum(CartItem.objects.filter(cart=cart, is_active=True).values_list('quantity', flat=True))
        return JsonResponse({
            'status': 'success',
            'cart_count': total_items,
            'message': f"{product.title}{var_label} added to cart!"
        })

    return _cart_response(request, anchor=went_to_gifts)


@require_POST
def add_combo_cart(request, product_id, pair_id):
    product = get_object_or_404(Product, id=product_id, is_active=True)
    pair = get_object_or_404(Product, id=pair_id, is_active=True)
    cart = _get_cart(request, create=True)

    added = []
    for prod in (product, pair):
        variant = resolve_variant(prod)  # the default colour, as preselected on the product page
        label = f"{prod.title} ({variant.name})" if variant else prod.title
        have = available_quantity(prod, variant)
        item = CartItem.objects.filter(product=prod, cart=cart, is_active=True, variant=variant).first()
        current = item.quantity if item else 0
        if have <= 0:
            messages.warning(request, f"Sorry, {label} is out of stock.")
        elif current + 1 > have:
            messages.warning(request, f"Only {have} of {label} available in stock.")
        else:
            if item:
                item.quantity += 1
                item.save(update_fields=['quantity'])
            else:
                CartItem.objects.create(product=prod, cart=cart, quantity=1, variant=variant,
                                        color_name=variant.name if variant else '')
            added.append(label)

    if len(added) == 2:
        messages.success(request, f"✨ Complete The Look combo added! Both {product.title} and {pair.title} are in your cart.")
    elif added:
        messages.info(request, f"{added[0]} was added to your cart.")
    return redirect('store:cart_detail')


def _cart_response(request, anchor=False):
    """Return rendered cart fragment for in-page AJAX updates, or standard redirect."""
    if request.headers.get('x-cart-fragment') == '1':
        return cart_detail(request)
    return redirect(_cart_url() if anchor else 'store:cart_detail')


def _priced_cart(cart, request=None):
    """Drop invalid gifts, then price the cart. Returns (cart_items, pricing, notes)."""
    notes = sync_gifts(cart)
    cart_items = list(CartItem.objects.filter(cart=cart, is_active=True)
                      .select_related('product', 'product__offer_partner_product', 'variant')
                      .prefetch_related('product__colors'))
    for item in cart_items:
        # Lines added before colours were enforced: pin them to a real colour so price,
        # stock and the order all agree on what is being sold.
        if item.variant_id is None:
            variant = resolve_variant(item.product, None, item.color_name, item.quantity)
            if variant is not None:
                item.variant = variant
                item.color_name = variant.name
                item.save(update_fields=['variant', 'color_name'])
        item.selected_color = item.effective_color_name
    gifts = cart.gifts.select_related('product', 'offer__main_product')
    return cart_items, calculate_offers(cart_items, gifts), notes


def cart_detail(request):
    pricing = {'subtotal': 0, 'discount': 0, 'total': 0, 'applied': [], 'gifts': []}
    cart_items = None
    gifts_pending = False
    gift_anchor_id = None
    cart = _get_cart(request)
    if cart:
        cart_items, pricing, notes = _priced_cart(cart, request)
        for note in notes:
            messages.warning(request, note)
        for problem in _stock_problems(cart_items, pricing):
            messages.warning(request, problem)
        with_offer = [i for i in cart_items if i.offer]
        waiting = [i for i in with_offer if i.gift_slots_left > 0 and i.gift_choices]
        gifts_pending = bool(waiting)
        first = (waiting or with_offer or [None])[0]
        gift_anchor_id = first.product_id if first else None

    return render(request, 'store/cart.html', {
        'cart_items': cart_items,
        'gifts': pricing['gifts'],
        'subtotal': pricing['subtotal'],
        'savings': pricing['discount'],
        'total': pricing['total'],
        'applied_offers': pricing['applied'],
        'gifts_pending': gifts_pending,          # True -> show the "free gift waiting" banner
        'gift_anchor_id': gift_anchor_id,        # the gift box the page scrolls to
    })


@require_POST
def choose_gift(request):
    """The customer picks a free gift for a main product in their cart. Everything is re-checked on the server."""
    cart = _get_cart(request)
    try:
        main_id = int(request.POST.get('main_product_id', ''))
        gift_id = int(request.POST.get('gift_product_id', ''))
    except ValueError:
        return _cart_response(request)
    if not cart:
        return _cart_response(request)

    sync_gifts(cart)

    # The offer comes from the server (via the main product), never from the request
    offer = offer_by_main(live_offers()).get(main_id)
    if offer is None:
        messages.error(request, "That free gift offer isn't available.")
        return _cart_response(request)

    ok, text = add_gift(cart, offer, gift_id)
    (messages.success if ok else messages.error)(request, text)
    return _cart_response(request)


@require_POST
def remove_gift(request, gift_id):
    cart = _get_cart(request)
    if cart:
        CartGift.objects.filter(pk=gift_id, cart=cart).delete()
    return _cart_response(request)


@require_POST
def remove_cart(request, product_id):
    cart = _get_cart(request)
    product = get_object_or_404(Product, id=product_id)
    if cart:
        item_id = request.GET.get('item_id') or request.POST.get('item_id')
        if item_id and str(item_id).isdigit():
            cart_item = CartItem.objects.filter(pk=item_id, cart=cart).first()
        else:
            cart_item = CartItem.objects.filter(product=product, cart=cart).first()
        if cart_item:
            if cart_item.quantity > 1:
                cart_item.quantity -= 1
                cart_item.save(update_fields=['quantity'])
            else:
                cart_item.delete()
    return _cart_response(request)


@require_POST
def remove_cart_item(request, product_id):
    cart = _get_cart(request)
    product = get_object_or_404(Product, id=product_id)
    if cart:
        item_id = request.GET.get('item_id') or request.POST.get('item_id')
        if item_id and str(item_id).isdigit():
            CartItem.objects.filter(pk=item_id, cart=cart).delete()
        else:
            CartItem.objects.filter(product=product, cart=cart).delete()
    return _cart_response(request)


@require_POST
def buy_now(request, pk):
    """Put the product variant in the cart and go directly to checkout."""
    product = get_object_or_404(Product, pk=pk, is_active=True)
    variant_obj = _requested_variant(request, product)
    var_label = f" ({variant_obj.name})" if variant_obj else ""

    max_stock = available_quantity(product, variant_obj)
    if max_stock <= 0:
        messages.error(request, f"Sorry, {product.title}{var_label} is out of stock.")
        return redirect('store:product_detail', pk=product.pk)

    qty_to_buy = _requested_quantity(request)
    if qty_to_buy > max_stock:
        messages.error(request, f"Only {max_stock} of {product.title}{var_label} available in stock.")
        return redirect('store:product_detail', pk=product.pk)

    cart = _get_cart(request, create=True)
    cart_item = CartItem.objects.filter(product=product, cart=cart, is_active=True, variant=variant_obj).first()
    if cart_item:
        cart_item.quantity = max(cart_item.quantity, qty_to_buy)
        cart_item.save(update_fields=['quantity'])
    else:
        CartItem.objects.create(
            product=product,
            cart=cart,
            variant=variant_obj,
            color_name=variant_obj.name if variant_obj else '',
            quantity=qty_to_buy
        )

    went_to_gifts = _handle_gift_after_add(request, cart, product)
    if went_to_gifts and not request.POST.get('gift'):
        return redirect(_cart_url())
    return redirect('store:checkout')


# ---------------------------------------------------------------------------
# AUTHENTICATION VIEWS
# ---------------------------------------------------------------------------

def register_user(request):
    if request.method == 'POST':
        form = CustomRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            # Two login systems are installed (Django + allauth), so say which one to use
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            cart = _get_cart(request)
            if cart:
                phone = form.cleaned_data.get('phone_number')
                if phone and not cart.customer_phone:
                    cart.customer_phone = phone
                    cart.save(update_fields=['customer_phone'])
                _sync_cart_user(request, cart)
            return redirect('store:all_products')
    else:
        form = CustomRegistrationForm()
    return render(request, 'store/register.html', {'form': form})


def login_user(request):
    from django.core.cache import cache
    from .admin_security import get_client_ip

    next_url = request.POST.get('next') or request.GET.get('next') or ''
    ip = get_client_ip(request)
    cache_key = f'login_attempts:{ip}'
    max_attempts = 5
    lockout_seconds = 15 * 60

    if request.method == 'POST':
        attempts = cache.get(cache_key, 0)
        if attempts >= max_attempts:
            form = AuthenticationForm(request)
            messages.error(request, "Too many failed login attempts. Please try again in 15 minutes.")
            return render(request, 'store/login.html', {'form': form, 'next': next_url}, status=429)

        # Staff accounts share the database-backed admin lockout, so /login/ cannot be used to guess admin passwords
        from .admin_security import staff_login_locked, record_staff_login_failure
        if staff_login_locked(request, request.POST.get('username')):
            form = AuthenticationForm(request)
            messages.error(request, "Too many failed login attempts. Please try again in 15 minutes.")
            return render(request, 'store/login.html', {'form': form, 'next': next_url}, status=429)

        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            cache.delete(cache_key)
            login(request, form.get_user())
            cart = _get_cart(request)
            if cart:
                _sync_cart_user(request, cart)
            # Send the customer back to where they were going (e.g. checkout)
            if next_url and url_has_allowed_host_and_scheme(
                    next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                return redirect(next_url)
            return redirect('store:all_products')
        else:
            record_staff_login_failure(request, request.POST.get('username'))
            attempts += 1
            cache.set(cache_key, attempts, timeout=lockout_seconds)
            if attempts >= max_attempts:
                messages.error(request, "Too many failed login attempts. Please try again in 15 minutes.")
                return render(request, 'store/login.html', {'form': form, 'next': next_url}, status=429)
    else:
        form = AuthenticationForm()
    return render(request, 'store/login.html', {'form': form, 'next': next_url})


def logout_user(request):
    logout(request)
    return redirect('store:login_user')


# ---------------------------------------------------------------------------
# CHECKOUT VIEWS
# ---------------------------------------------------------------------------

# Checkout field limits (match the Order / Cart columns so long input can't crash the save)
CHECKOUT_FIELD_LIMITS = {
    'full_name': ('Full name', 120),
    'email': ('Email', 200),
    'flat_no': ('Flat / House no.', 120),
    'street_area': ('Street / Area', 250),
    'landmark': ('Landmark', 120),
    'city': ('City', 60),
    'state': ('State / region', 60),
}
MAX_OPEN_UNPAID_ORDERS = 3


class CouponUnavailable(Exception):
    """The coupon ran out between showing the page and placing the order."""


def _expire_unpaid_orders():
    """Cancel stale unpaid orders at most every 10 minutes per server instance (no cron needed)."""
    from django.core.cache import cache
    if cache.add('store_expire_unpaid_orders', 1, 600):
        try:
            Order.expire_unpaid()
        except Exception:  # never block a checkout because housekeeping failed
            pass


@login_required(login_url='store:login_user')
def checkout(request):
    _expire_unpaid_orders()
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    cart = _get_cart(request)
    if not cart or not CartItem.objects.filter(cart=cart, is_active=True).exists():
        if is_ajax:
            return JsonResponse({'ok': False, 'error': 'Your cart is empty.', 'redirect_url': reverse('store:all_products')}, status=400)
        messages.info(request, "Your cart is empty.")
        return redirect('store:all_products')

    # Re-validate offers and gifts on the server on EVERY request (dates, switches, stock, quantities)
    cart_items, pricing, notes = _priced_cart(cart, request)
    if not is_ajax:
        for note in notes:
            messages.warning(request, note)

    # Coupon calculation (stored in session and re-validated on every request)
    coupon_obj = None
    coupon_discount = Decimal('0.00')
    applied_coupon_code = (request.session.get('applied_coupon_code') or '').strip().upper()
    if applied_coupon_code:
        coupon_obj = Coupon.objects.filter(code__iexact=applied_coupon_code).first()
        if coupon_obj:
            disc, err = coupon_obj.calculate_discount(pricing['total'], user=request.user)
            if not err and disc > 0:
                coupon_discount = disc
            else:
                if err and not is_ajax:
                    messages.warning(request, f"Coupon {coupon_obj.code} was removed: {err}")
                coupon_obj = None
                request.session.pop('applied_coupon_code', None)
        else:
            request.session.pop('applied_coupon_code', None)

    final_total = max(Decimal('0.00'), pricing['total'] - coupon_discount)

    context = {
        'cart_items': cart_items,
        'gifts': pricing['gifts'],
        'subtotal': pricing['subtotal'],
        'savings': pricing['discount'],
        'coupon_code': coupon_obj.code if coupon_obj else '',
        'coupon_discount': coupon_discount,
        'total': final_total,
        'applied_offers': pricing['applied'],
        'razorpay_key_id': getattr(settings, 'RAZORPAY_KEY_ID', ''),
    }
    from . import address as address_rules
    from . import duty as duty_estimate
    ship_countries, address_cfg, phone_cfg, pin_map = address_rules.checkout_config()
    context.update({
        'ship_countries': [(c, address_rules.COUNTRY_RULES[c]['name']) for c in ship_countries],
        'indian_states': address_rules.INDIAN_STATES,
        'dial_options': address_rules.dial_options(),
        'address_cfg_json': json.dumps(address_cfg),
        'phone_cfg_json': json.dumps(phone_cfg),
        'pin_map_json': json.dumps(pin_map),
        'ship_cfg_json': json.dumps(address_rules.shipping_config()),
        'duty_cfg_json': json.dumps(duty_estimate.estimate_config()),
        'cart_qty': sum(i.quantity for i in cart_items),
    })

    if request.method == 'POST':
        fields = {name: (request.POST.get(name) or '').strip() for name in
                  ('full_name', 'email', 'mobile_number', 'flat_no', 'street_area', 'landmark', 'city', 'state', 'postal_code')}
        full_name, email, mobile_number = fields['full_name'], fields['email'], fields['mobile_number']
        flat_no, street_area, landmark = fields['flat_no'], fields['street_area'], fields['landmark']
        city, state, postal_code = fields['city'], fields['state'], fields['postal_code']
        payment_method = 'RAZORPAY'   # Razorpay Standard Checkout (never trust the browser for this)

        context['form_data'] = request.POST

        def _err_resp(msg, redirect_name=None, extra=None):
            if is_ajax:
                payload = {'ok': False, 'error': msg}
                if redirect_name:
                    payload['redirect_url'] = reverse(redirect_name)
                if extra:
                    payload.update(extra)
                return JsonResponse(payload, status=400)
            messages.error(request, msg)
            if redirect_name:
                return redirect(redirect_name)
            return render(request, 'store/checkout.html', context)

        # Save customer contact info immediately to cart for admin follow-up (trimmed to the column sizes)
        if full_name:
            cart.customer_name = full_name[:200]
        if email:
            cart.customer_email = email[:200]
        if mobile_number:
            cart.customer_phone = mobile_number[:30]
        cart.save(update_fields=['customer_name', 'customer_email', 'customer_phone', 'updated_at'])

        # 1. Validate the form (required fields, lengths, email, 10-digit Indian phone, 6-digit PIN)
        country_code = (request.POST.get('country') or address_rules.DEFAULT_COUNTRY).strip().upper()
        required = [full_name, email, mobile_number, flat_no, street_area, city]
        if not all(required):
            return _err_resp("Please fill in all required delivery fields (marked with *).")

        too_long = [label for name, (label, limit) in CHECKOUT_FIELD_LIMITS.items() if len(fields[name]) > limit]
        if too_long:
            return _err_resp(f"Please shorten: {', '.join(too_long)}.")

        try:
            validate_email(email)
        except ValidationError:
            return _err_resp("Please enter a valid email address.")

        addr, addr_error = address_rules.clean_address(country_code, state, postal_code, mobile_number, request.POST.get('phone_country') or '')
        if addr_error:
            return _err_resp(addr_error)
        mobile_number, state, postal_code = addr['mobile_number'], addr['state'], addr['postal_code']
        ship_fee = address_rules.shipping_fee(addr['country_code'], final_total)      # 0 for India, or above the free-shipping limit
        charge_total = final_total + ship_fee
        est_duty = duty_estimate.estimate_import_charges(addr['country_code'], final_total, sum(i.quantity for i in cart_items))   # shown only, NOT charged

        shipping_address = ', '.join(p for p in [flat_no, street_area, landmark] if p)

        # Unpaid orders hold stock: don't let one account lock up the catalogue
        if Order.unpaid_open().filter(user=request.user).count() >= MAX_OPEN_UNPAID_ORDERS:
            return _err_resp(
                f"You already have {MAX_OPEN_UNPAID_ORDERS} unpaid orders waiting. Please complete "
                "payment for one of them below (unpaid orders are cancelled automatically "
                f"after {getattr(settings, 'UNPAID_ORDER_EXPIRY_HOURS', 48)} hours) before placing another.",
                redirect_name='store:my_orders',
            )

        # 2. Quick stock check so the customer gets a clear message
        problems = _stock_problems(cart_items, pricing)
        if problems:
            if is_ajax:
                return _err_resp(" ".join(problems), redirect_name='store:cart_detail')
            for problem in problems:
                messages.error(request, problem)
            return redirect('store:cart_detail')

        # 3. If an offer or price changed since the page was shown, never charge a different amount
        #    silently: show the new total and let the customer confirm again.
        try:
            expected_total = Decimal(request.POST.get('expected_total', ''))
        except InvalidOperation:
            expected_total = None
        if expected_total is not None and expected_total != charge_total:
            msg = ("An offer, coupon, or price changed, so your total was updated. "
                   "Please review it and place the order again.")
            if is_ajax:
                return _err_resp(msg, extra={'updated_total': f"{charge_total:.2f}", 'updated_goods': f"{final_total:.2f}"})
            messages.warning(request, msg)
            return render(request, 'store/checkout.html', context)

        # 4. ONE transaction: lock the cart (a double click can't create two orders), claim the coupon,
        #    create the order and take the stock for paid items, chosen gifts and automatic free items.
        try:
            with transaction.atomic():
                locked_cart = Cart.objects.select_for_update().filter(pk=cart.pk, is_purchased=False).first()
                if locked_cart is None:
                    existing = Order.objects.filter(source_carts__pk=cart.pk, user=request.user).first()
                    if existing:
                        if is_ajax:
                            return JsonResponse({
                                'ok': True,
                                'order_id': existing.id,
                                'order_code': existing.order_code,
                                'amount_paise': int((existing.amount_paid * Decimal('100')).quantize(Decimal('1'))),
                                'currency': 'INR',
                                'pay_url': reverse('store:order_payment', args=[existing.id]),
                                'customer': {
                                    'name': existing.full_name,
                                    'email': existing.email,
                                    'contact': existing.mobile_number,
                                },
                            })
                        return redirect('store:order_payment', order_id=existing.pk)
                    if is_ajax:
                        return JsonResponse({'ok': False, 'error': 'This order was already placed.', 'redirect_url': reverse('store:my_orders')}, status=400)
                    messages.info(request, "This order was already placed.")
                    return redirect('store:my_orders')

                if coupon_obj and not coupon_obj.claim():
                    raise CouponUnavailable(coupon_obj.code)

                order = Order.objects.create(
                    user=request.user,
                    full_name=full_name,
                    email=email,
                    mobile_number=mobile_number,
                    shipping_address=shipping_address,
                    city=city[:100],
                    state=state,
                    country=addr['country'],
                    country_code=addr['country_code'],
                    postal_code=postal_code,
                    amount_paid=charge_total,
                    shipping_fee=ship_fee,
                    est_import_duty=est_duty,
                    gift_message=strip_tags(request.POST.get('gift_message') or '').strip()[:200],
                    discount_amount=pricing['discount'] + coupon_discount,
                    coupon_code=coupon_obj.code if coupon_obj else '',
                    coupon_discount=coupon_discount,
                    offers_applied=pricing['applied'],
                    payment_method=payment_method,
                    payment_state='AWAITING',
                )

                for item in cart_items:
                    variant_obj = resolve_variant(item.product, item.variant, item.color_name, item.quantity)
                    take_stock(item.product, variant_obj, item.quantity)
                    OrderItem.objects.create(
                        order=order,
                        product=item.product,
                        variant=variant_obj,
                        sku=((variant_obj.sku if variant_obj and variant_obj.sku else item.product.sku) or ''),
                        color=variant_obj.name if variant_obj else '',
                        price=getattr(item, 'unit_price', item.product.price),
                        quantity=item.quantity
                    )

                # Free gifts: a separate line at Rs.0, linked to the offer, and they leave the shelf too
                for gift in pricing['gifts']:
                    gift_variant = resolve_variant(gift.product, quantity=gift.quantity)
                    take_stock(gift.product, gift_variant, gift.quantity)
                    OrderItem.objects.create(order=order, product=gift.product, variant=gift_variant,
                                             color=gift_variant.name if gift_variant else '',
                                             price=0, quantity=gift.quantity,
                                             is_free_gift=True, bogo_offer_id=gift.offer_id)

                for auto_free in pricing.get('auto_free_items', []):
                    free_p, free_q = auto_free['product'], auto_free['quantity']
                    free_variant = resolve_variant(free_p, quantity=free_q)
                    take_stock(free_p, free_variant, free_q)
                    OrderItem.objects.create(order=order, product=free_p, variant=free_variant,
                                             color=free_variant.name if free_variant else '',
                                             price=0, quantity=free_q, is_free_gift=True)

                # Mark the cart purchased inside the same transaction
                locked_cart.is_purchased = True
                locked_cart.order = order
                locked_cart.customer_name = full_name[:200]
                locked_cart.customer_email = email[:200]
                locked_cart.customer_phone = mobile_number[:30]
                locked_cart.save()
                CartItem.objects.filter(cart=locked_cart, is_active=True).update(is_active=False)
        except OutOfStock as exc:
            return _err_resp(f"Sorry, {exc} just sold out. Please update your cart.", redirect_name='store:cart_detail')
        except CouponUnavailable as exc:
            request.session.pop('applied_coupon_code', None)
            return _err_resp(f"Sorry, coupon {exc} has just run out. Please review your total and place the order again.", redirect_name='store:checkout')

        request.session.pop('cart_id', None)
        request.session.pop('applied_coupon_code', None)
        request.session['last_order_id'] = order.id

        # Send the order-placed email only after the order is safely saved
        from .emails import send_order_placed_email
        send_order_placed_email(order)
        if not is_ajax:
            messages.success(request, "You have successfully placed an order!")
        if order.user_id:
            from .models import Notification
            Notification.objects.create(
                user=order.user,
                title=f"Order {order.order_code} Placed",
                message="You have successfully placed an order.",
                notification_type='info',
                badge_text='ORDER PLACED',
                link_url=f"/order/{order.id}/pay/",
                link_text="Pay Now",
                show_in_announcement_bar=False,
            )

        if is_ajax:
            return JsonResponse({
                'ok': True,
                'order_id': order.id,
                'order_code': order.order_code,
                'amount_paise': int((order.amount_paid * Decimal('100')).quantize(Decimal('1'))),
                'currency': 'INR',
                'pay_url': reverse('store:order_payment', args=[order.id]),
                'customer': {
                    'name': order.full_name,
                    'email': order.email,
                    'contact': order.mobile_number,
                },
            })

        # Next: the Razorpay payment page
        return redirect('store:order_payment', order_id=order.id)

    # GET: warn early if something in the cart is no longer available
    for problem in _stock_problems(cart_items, pricing):
        messages.warning(request, problem)

    if request.user.is_authenticated and 'form_data' not in context:
        initial_phone = ''
        if hasattr(request.user, 'profile') and request.user.profile.phone_number:
            initial_phone = request.user.profile.phone_number
        elif cart and cart.customer_phone:
            initial_phone = cart.customer_phone

        full_name = f"{request.user.first_name} {request.user.last_name}".strip()
        context['form_data'] = {
            'full_name': full_name or request.user.username,
            'email': request.user.email,
            'mobile_number': initial_phone,
        }

    return render(request, 'store/checkout.html', context)


@login_required(login_url='store:login_user')
@require_POST
def apply_coupon(request):
    """Validate and apply or remove a coupon code at checkout."""
    import json
    cart = _get_cart(request)
    if not cart:
        return JsonResponse({'ok': False, 'error': 'Your cart is empty.'}, status=400)

    _, pricing, _ = _priced_cart(cart, request)
    base_total = pricing['total']

    code = ''
    action = 'apply'
    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
            code = (payload.get('code') or '').strip().upper()
            action = (payload.get('action') or 'apply').strip().lower()
        except Exception:
            pass
    else:
        code = (request.POST.get('code') or '').strip().upper()
        action = (request.POST.get('action') or 'apply').strip().lower()

    if action == 'remove':
        request.session.pop('applied_coupon_code', None)
        return JsonResponse({
            'ok': True,
            'removed': True,
            'coupon_code': '',
            'coupon_discount': '0.00',
            'total': f"{base_total:.2f}",
            'message': 'Coupon removed.',
        })

    if not code:
        return JsonResponse({'ok': False, 'error': 'Please enter a coupon code.'}, status=400)

    # Anti-guessing brake: after 10 wrong codes in 15 minutes, wait before trying again
    _now_ts = time.time()
    _misses = [t for t in request.session.get('coupon_miss_ts', []) if _now_ts - t < 900]
    if len(_misses) >= 10:
        return JsonResponse({'ok': False, 'error': 'Too many wrong codes. Please try again in a few minutes.'}, status=429)

    coupon = Coupon.objects.filter(code__iexact=code).first()
    if not coupon:
        _misses.append(_now_ts)
        request.session['coupon_miss_ts'] = _misses
        return JsonResponse({'ok': False, 'error': 'Invalid coupon code.'}, status=400)

    discount, err = coupon.calculate_discount(base_total, user=request.user)
    if err:
        return JsonResponse({'ok': False, 'error': err}, status=400)

    final_total = max(Decimal('0.00'), base_total - discount)
    request.session['applied_coupon_code'] = coupon.code
    return JsonResponse({
        'ok': True,
        'coupon_code': coupon.code,
        'coupon_discount': f"{discount:.2f}",
        'total': f"{final_total:.2f}",
        'message': f"Coupon {coupon.code} applied! You saved ₹{discount:.2f}.",
    })


def _parse_json_body(request):
    import json
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode('utf-8'))
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return None


@csrf_exempt
@require_POST
def api_create_order(request):
    """Create a Razorpay order via POST https://api.razorpay.com/v1/orders."""
    from django.core.cache import cache
    from .razorpay_service import (
        MIN_ORDER_AMOUNT_PAISE,
        RazorpayAPIError,
        RazorpayAuthError,
        create_razorpay_order,
        get_razorpay_credentials,
    )

    payload = _parse_json_body(request)
    if payload is None:
        return JsonResponse({'error': 'Invalid JSON payload.'}, status=400)

    # Only a signed-in customer paying for one of their OWN orders may create a Razorpay order.
    # (Before, anyone could create orders of any amount on the shop's Razorpay account.)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)
    django_order_id = payload.get('django_order_id')
    if django_order_id is None or str(django_order_id).strip() == '':
        return JsonResponse({'error': 'Order ID is required.'}, status=400)
    try:
        order_pk = int(django_order_id)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Invalid order ID.'}, status=400)

    order = Order.objects.filter(pk=order_pk, user=request.user).first()
    if not order:
        return JsonResponse({'error': 'Order not found.'}, status=404)
    if order.status == 'CANCELLED' or order.is_paid:
        return JsonResponse({'error': 'This order cannot be paid.'}, status=400)

    amount_paise = int((order.amount_paid * Decimal('100')).quantize(Decimal('1')))
    currency = 'INR'
    receipt = f"order_{order.pk}"

    if amount_paise < MIN_ORDER_AMOUNT_PAISE:
        return JsonResponse(
            {'error': f'Minimum order amount is {MIN_ORDER_AMOUNT_PAISE} paise (₹1.00).'},
            status=400,
        )

    try:
        rz_order = create_razorpay_order(amount_paise=amount_paise, currency=currency, receipt=receipt)
    except ValueError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    except RazorpayAuthError as exc:
        return JsonResponse({'error': str(exc)}, status=401)
    except RazorpayAPIError as exc:
        return JsonResponse({'error': str(exc)}, status=500)

    if order is not None:
        order_meta = {
            'django_order_id': order.pk,
            'user_id': request.user.pk,
            'amount': rz_order['amount'],
        }
        cache.set(f"rzp_order:{rz_order['order_id']}", order_meta, timeout=86400)
        rzp_map = request.session.get('razorpay_order_map') or {}
        rzp_map[rz_order['order_id']] = order_meta
        request.session['razorpay_order_map'] = rzp_map
        request.session.modified = True

    key_id, _ = get_razorpay_credentials()
    return JsonResponse({
        'order_id': rz_order['order_id'],
        'amount': rz_order['amount'],
        'currency': rz_order['currency'],
        'key_id': key_id,
    })


def _order_meta_from_razorpay(razorpay_order_id):
    """Look a Razorpay order up on Razorpay and map it to our shop order via its receipt ("order_<id>")."""
    from .razorpay_service import fetch_razorpay_order
    remote = fetch_razorpay_order(razorpay_order_id)
    receipt = str((remote or {}).get('receipt') or '')
    m = re.fullmatch(r'order_(\d+)', receipt)
    if not m:
        return None
    return {'django_order_id': int(m.group(1)), 'amount': remote.get('amount')}


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    """Razorpay calls this by itself when a payment succeeds, even if the customer closed the browser.

    Setup: Razorpay Dashboard > Settings > Webhooks > Add. URL: https://<your-site>/api/razorpay-webhook/
    Event: order.paid. Secret: the same text as RAZORPAY_WEBHOOK_SECRET in the environment variables.
    """
    import hashlib
    import hmac
    import json

    secret = getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '')
    if not secret:
        return JsonResponse({'ok': False, 'error': 'Webhook is not configured.'}, status=503)

    signature = request.headers.get('X-Razorpay-Signature', '')
    expected = hmac.new(secret.encode('utf-8'), request.body, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(expected, signature):
        return JsonResponse({'ok': False, 'error': 'Bad signature.'}, status=400)

    try:
        event = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON.'}, status=400)

    if event.get('event') != 'order.paid':
        return JsonResponse({'ok': True, 'ignored': True})   # other events: nothing to do

    try:
        rz_order = event['payload']['order']['entity']
        payment = event['payload']['payment']['entity']
    except (KeyError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Unexpected payload.'}, status=400)

    m = re.fullmatch(r'order_(\d+)', str(rz_order.get('receipt') or ''))
    if not m:
        return JsonResponse({'ok': True, 'ignored': True})   # not one of this shop's orders

    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=int(m.group(1))).first()
        if order is None:
            return JsonResponse({'ok': True, 'ignored': True})
        expected_paise = int((order.amount_paid * Decimal('100')).quantize(Decimal('1')))
        if rz_order.get('amount_paid') != expected_paise or rz_order.get('currency') != 'INR':
            logger.error("Webhook amount mismatch for order %s (paid %s, expected %s).",
                         order.pk, rz_order.get('amount_paid'), expected_paise)
            return JsonResponse({'ok': False, 'error': 'Amount mismatch.'}, status=400)
        if order.status == 'CANCELLED':
            logger.error("PAID BUT CANCELLED: order %s received Razorpay payment %s. Refund it in the Razorpay Dashboard.",
                         order.pk, payment.get('id'))
            if not order.razorpay_payment_id:
                order.razorpay_order_id = str(rz_order.get('id') or '')[:64]
                order.razorpay_payment_id = str(payment.get('id') or '')[:64]
                order.save(update_fields=['razorpay_order_id', 'razorpay_payment_id'])   # shows under Admin > Payments > Refund needed
            return JsonResponse({'ok': True, 'cancelled_order': True})
        if not order.is_paid:
            order.payment_method = 'RAZORPAY'
            order.is_paid = True
            order.payment_state = 'CONFIRMED'
            order.payment_submitted_at = timezone.now()
            order.payment_rejection_reason = ''
            order.razorpay_order_id = str(rz_order.get('id') or '')[:64]
            order.razorpay_payment_id = str(payment.get('id') or '')[:64]
            if order.status == 'PENDING':
                order.status = 'CONFIRMED'
            order.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_POST
def api_verify_payment(request):
    """Verify Razorpay payment signature (HMAC-SHA256) and mark matching Order paid."""
    from django.core.cache import cache
    from .razorpay_service import RazorpayAuthError, verify_razorpay_signature

    payload = _parse_json_body(request)
    if payload is None:
        return JsonResponse({'success': False, 'error': 'Invalid JSON payload.'}, status=400)

    razorpay_order_id = str(payload.get('razorpay_order_id') or '').strip()
    razorpay_payment_id = str(payload.get('razorpay_payment_id') or '').strip()
    razorpay_signature = str(payload.get('razorpay_signature') or '').strip()

    if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return JsonResponse(
            {'success': False, 'error': 'Missing razorpay_order_id, razorpay_payment_id, or razorpay_signature.'},
            status=400,
        )

    try:
        is_valid = verify_razorpay_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature)
    except RazorpayAuthError as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=401)

    if not is_valid:
        return JsonResponse(
            {'success': False, 'error': 'Payment signature verification failed.'},
            status=400,
        )

    rzp_map = request.session.get('razorpay_order_map') or {}
    order_meta = cache.get(f"rzp_order:{razorpay_order_id}") or rzp_map.get(razorpay_order_id)

    req_django_order_id = payload.get('django_order_id')
    if not order_meta:
        # The server's memory of this payment is gone (cold start, other device, session cleared).
        # Ask Razorpay itself which shop order it belongs to: the signature already proves it is genuine.
        order_meta = _order_meta_from_razorpay(razorpay_order_id)

    if order_meta and req_django_order_id is not None and str(req_django_order_id).strip() != '':
        try:
            if int(req_django_order_id) != int(order_meta['django_order_id']):
                return JsonResponse({'success': False, 'error': 'Order ID mismatch.'}, status=400)
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'error': 'Invalid order ID.'}, status=400)

    if order_meta:
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=order_meta['django_order_id']).first()
            if not order:
                return JsonResponse({'success': False, 'error': 'Order not found.'}, status=404)
            if order.status == 'CANCELLED':
                logger.error("PAID BUT CANCELLED: order %s received Razorpay payment %s. Refund it in the Razorpay Dashboard.",
                             order.pk, razorpay_payment_id)
                if not order.razorpay_payment_id:
                    order.razorpay_order_id = razorpay_order_id[:64]
                    order.razorpay_payment_id = razorpay_payment_id[:64]
                    order.save(update_fields=['razorpay_order_id', 'razorpay_payment_id'])   # shows under Admin > Payments > Refund needed
                return JsonResponse({
                    'success': False,
                    'error': ('This order was cancelled before your payment arrived. Your money will be refunded. '
                              f'If it is not, contact us and quote payment ID {razorpay_payment_id}.'),
                }, status=400)

            expected_paise = int((order.amount_paid * Decimal('100')).quantize(Decimal('1')))
            if order_meta.get('amount') != expected_paise:
                return JsonResponse({'success': False, 'error': 'Order amount mismatch.'}, status=400)

            if not order.is_paid:
                order.payment_method = 'RAZORPAY'
                order.is_paid = True
                order.payment_state = 'CONFIRMED'
                order.payment_submitted_at = timezone.now()
                order.payment_rejection_reason = ''
                order.razorpay_order_id = razorpay_order_id[:64]
                order.razorpay_payment_id = razorpay_payment_id[:64]
                if order.status == 'PENDING':
                    order.status = 'CONFIRMED'
                order.save()

        cache.delete(f"rzp_order:{razorpay_order_id}")
        if razorpay_order_id in rzp_map:
            rzp_map.pop(razorpay_order_id, None)
            request.session['razorpay_order_map'] = rzp_map
            request.session.modified = True

        if request.user.is_authenticated and order.user_id == request.user.pk:
            request.session['last_order_id'] = order.pk

        return JsonResponse({
            'success': True,
            'message': 'Payment verified successfully.',
            'order_id': order.pk,
            'order_code': order.order_code,
            'redirect_url': reverse('store:checkout_success'),
        })

    # Signature is genuine but we could not tell which order it belongs to: do NOT claim success silently.
    logger.error("Razorpay payment %s (order %s) verified but no shop order matched. Check it by hand.",
                 razorpay_payment_id, razorpay_order_id)
    return JsonResponse({
        'success': False,
        'error': ('Your payment was received but we could not match it to your order yet. '
                  f'Please contact us and quote payment ID {razorpay_payment_id}.'),
    }, status=409)


@login_required(login_url='store:login_user')
def order_payment(request, order_id):
    """Pay for an order using Razorpay Standard Checkout."""
    order = get_object_or_404(Order, pk=order_id, user=request.user)
    if request.method == 'POST':
        return redirect('store:order_payment', order_id=order.pk)

    amount_paise = int((order.amount_paid * Decimal('100')).quantize(Decimal('1')))
    return render(request, 'store/order_payment.html', {
        'order': order,
        'items': order.items.select_related('product'),
        'razorpay_key_id': getattr(settings, 'RAZORPAY_KEY_ID', ''),
        'amount_paise': amount_paise,
        'currency': 'INR',
    })


def checkout_success(request):
    order = None
    order_id = request.session.get('last_order_id')
    if order_id and request.user.is_authenticated:
        order = Order.objects.filter(pk=order_id, user=request.user).first()
    return render(request, 'store/checkout_success.html', {'order': order})


# ---------------------------------------------------------------------------
# CUSTOMER DASHBOARD
# ---------------------------------------------------------------------------

@login_required(login_url='store:login_user')
def my_orders(request):
    orders = (Order.objects.filter(user=request.user)
              .prefetch_related('items__product')
              .order_by('-date_ordered'))
    return render(request, 'store/my_orders.html', {'orders': orders})


@login_required(login_url='store:login_user')
@require_POST
def buy_again(request, order_id):
    """Put the items of an earlier order back in the cart (same colour and quantity, limited to what is in stock now), then open the cart."""
    order = get_object_or_404(Order.objects.prefetch_related('items__product', 'items__variant'), pk=order_id, user=request.user)
    cart = _get_cart(request, create=True)
    added, skipped = [], []
    for item in order.items.all():
        if item.is_free_gift:
            continue                                   # free gifts come back by themselves when the offer applies
        product = item.product
        if not product.is_active:
            skipped.append(f"{product.title} (no longer sold)")
            continue
        variant = resolve_variant(product, item.variant, item.color, item.quantity)
        have = available_quantity(product, variant)
        line = CartItem.objects.filter(cart=cart, product=product, is_active=True, variant=variant).first()
        in_cart = line.quantity if line else 0
        qty = min(item.quantity, have - in_cart)
        if qty <= 0:
            skipped.append(f"{product.title} (out of stock)")
            continue
        if line:
            line.quantity += qty
            line.save(update_fields=['quantity'])
        else:
            CartItem.objects.create(product=product, cart=cart, variant=variant,
                                    color_name=variant.name if variant else '', quantity=qty)
        added.append(product.title if qty == item.quantity else f"{product.title} (only {qty} of {item.quantity})")
    if added:
        messages.success(request, f"Added to your cart: {', '.join(added)}.")
    if skipped:
        messages.warning(request, f"Could not add: {', '.join(skipped)}.")
    if not added and not skipped:
        messages.info(request, "There was nothing to add from that order.")
    return redirect('store:cart_detail' if added else 'store:my_orders')


@login_required(login_url='store:login_user')
@require_POST
def cancel_order(request, order_id):
    """Allow customers to cancel their own pending/confirmed (unshipped) orders and restore stock."""
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), pk=order_id, user=request.user)
        if order.status == 'CANCELLED':
            messages.info(request, f"Order {order.order_code} is already cancelled.")
            return redirect('store:my_orders')
        if order.status not in ('PENDING', 'CONFIRMED'):
            messages.error(request, f"Order {order.order_code} cannot be cancelled because it is already {order.get_status_display()}.")
            return redirect('store:my_orders')
        if not order.can_customer_cancel:
            messages.error(request, f"Order {order.order_code} can only be cancelled within {Order.CANCEL_WINDOW_HOURS} hour of placing the order.")
            return redirect('store:my_orders')

        order.status = 'CANCELLED'
        order.save(update_fields=['status'])
        order.release_reservations()

    messages.success(request, f"Order {order.order_code} has been cancelled.")
    return redirect('store:my_orders')


@login_required(login_url='store:login_user')
def account_profile(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        form = AccountProfileForm(request.POST, user=request.user)
        if form.is_valid():
            request.user.first_name = form.cleaned_data['first_name'].strip()
            request.user.last_name = form.cleaned_data['last_name'].strip()
            request.user.email = form.cleaned_data['email'].strip()
            request.user.save(update_fields=['first_name', 'last_name', 'email'])

            profile.phone_number = form.cleaned_data['phone_number']
            profile.address = form.cleaned_data['address'].strip()
            profile.city = form.cleaned_data['city'].strip()
            profile.pincode = form.cleaned_data['pincode'].strip()
            profile.save(update_fields=['phone_number', 'address', 'city', 'pincode', 'updated_at'])

            messages.success(request, "Your account details have been updated.")
            return redirect('store:account_profile')
    else:
        form = AccountProfileForm(
            user=request.user,
            initial={
                'first_name': request.user.first_name,
                'last_name': request.user.last_name,
                'email': request.user.email,
                'phone_number': profile.phone_number,
                'address': profile.address,
                'city': profile.city,
                'pincode': profile.pincode,
            },
        )

    is_google_linked = False
    try:
        from allauth.socialaccount.models import SocialAccount
        is_google_linked = SocialAccount.objects.filter(user=request.user, provider='google').exists()
    except Exception:
        is_google_linked = False

    return render(request, 'store/account_profile.html', {
        'form': form,
        'profile': profile,
        'is_google_linked': is_google_linked,
    })


@require_POST
def subscribe_restock_alert(request, pk):
    """Save an email restock alert for an out-of-stock product or colour variant."""
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError as DjangoValidationError
    import json

    product = get_object_or_404(Product, pk=pk, is_active=True)
    email = ''
    variant_id = None

    # Spam brake: at most 5 restock sign-ups per browser session per hour
    _now_ts = time.time()
    _recent = [t for t in request.session.get('restock_ts', []) if _now_ts - t < 3600]
    if len(_recent) >= 5:
        return JsonResponse({'ok': False, 'error': 'Too many requests. Please try again later.'}, status=429)

    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
            email = (payload.get('email') or '').strip()
            variant_id = payload.get('variant_id') or None
        except Exception:
            pass
    else:
        email = (request.POST.get('email') or '').strip()
        variant_id = request.POST.get('variant_id') or None

    if not email and request.user.is_authenticated and request.user.email:
        email = request.user.email.strip()

    try:
        validate_email(email)
    except DjangoValidationError:
        return JsonResponse({'ok': False, 'error': 'Please enter a valid email address.'}, status=400)

    color = None
    if variant_id:
        color = ProductColor.objects.filter(pk=variant_id, product=product).first()

    existing = RestockAlert.objects.filter(
        product=product,
        color=color,
        email__iexact=email,
        is_notified=False,
    ).exists()
    if not existing:
        RestockAlert.objects.create(
            product=product,
            color=color,
            user=request.user if request.user.is_authenticated else None,
            email=email,
        )

    _recent.append(_now_ts)
    request.session['restock_ts'] = _recent
    variant_text = f" ({color.name})" if color else ""
    return JsonResponse({
        'ok': True,
        'message': f"We'll email {email} as soon as {product.title}{variant_text} is back in stock!",
    })


# ---------------------------------------------------------------------------
# COLOR FILTER UTILITIES
# ---------------------------------------------------------------------------

def _get_collection_style_filters(category, products):
    """Computes active subcategories/styles under the given category with product counts."""
    if not category:
        subcats = list(Category.objects.filter(parent__isnull=False).select_related('parent').order_by('order', 'name'))
    else:
        target_cat = category.parent if category.parent else category
        subcats = list(target_cat.subcategories.all().order_by('order', 'name'))

    style_filters = []
    for sc in subcats:
        c = sum(1 for p in products if sc.slug.lower() in p.style_tags)
        if c > 0:
            style_filters.append({
                'id': sc.id,
                'name': sc.name,
                'slug': sc.slug.lower(),
                'count': c,
                'parent_slug': sc.parent.slug if sc.parent else '',
            })
    return style_filters


def _get_occasion_filters(products):
    """Computes occasion facet counts from Admin-configured FilterOption rows (with smart fallback)."""
    from django.core.cache import cache
    specs = None
    try:
        rows = cache.get_or_set(
            'store_filter_options_occasion',
            lambda: list(FilterOption.objects.filter(filter_type='occasion', is_active=True).order_by('order', 'id')),
            60,
        )
        if rows:
            specs = [
                {
                    'slug': r.slug,
                    'name': r.name,
                    'icon': r.icon or 'fa-tag',
                    'color': r.color_or_swatch or '#1F3A66',
                }
                for r in rows
            ]
    except Exception:
        specs = None
    if not specs:
        specs = [
            {'slug': 'wedding-bridal', 'name': 'Wedding & Bridal', 'icon': 'fa-crown', 'color': '#DC2626'},
            {'slug': 'daily-office', 'name': 'Daily Office Wear', 'icon': 'fa-briefcase', 'color': '#2563EB'},
            {'slug': 'cocktail-party', 'name': 'Cocktail & Party', 'icon': 'fa-glass-cheers', 'color': '#7C3AED'},
            {'slug': 'haldi-mehendi', 'name': 'Haldi & Mehendi', 'icon': 'fa-sun', 'color': '#D97706'},
        ]
    results = []
    for item in specs:
        count = sum(1 for p in products if item['slug'] in p.occasion_tags)
        results.append({**item, 'count': count})
    return results


def _get_metal_finish_filters(products):
    """Computes metal/finish facet counts from Admin-configured FilterOption rows (with smart fallback)."""
    from django.core.cache import cache
    specs = None
    try:
        rows = cache.get_or_set(
            'store_filter_options_metal',
            lambda: list(FilterOption.objects.filter(filter_type='metal', is_active=True).order_by('order', 'id')),
            60,
        )
        if rows:
            specs = [
                {
                    'slug': r.slug,
                    'name': r.name,
                    'swatch': r.color_or_swatch or '#D4AF37',
                }
                for r in rows
            ]
    except Exception:
        specs = None
    if not specs:
        specs = [
            {
                'slug': 'anti-tarnish-gold',
                'name': 'Anti-Tarnish Gold',
                'swatch': 'linear-gradient(135deg, #FDE68A 0%, #D97706 60%, #92400E 100%)',
            },
            {
                'slug': 'crystal-zircon',
                'name': 'Sparkling Crystal / Zircon',
                'swatch': 'linear-gradient(135deg, #FFFFFF 0%, #BAE6FD 55%, #38BDF8 100%)',
            },
            {
                'slug': 'oxidised-silver',
                'name': 'Oxidised Silver',
                'swatch': 'linear-gradient(135deg, #E2E8F0 0%, #94A3B8 55%, #334155 100%)',
            },
        ]
    results = []
    for item in specs:
        count = sum(1 for p in products if item['slug'] in p.metal_finish_tags)
        results.append({**item, 'count': count})
    return results


def _build_listing(request, products, *, mode, style_category=None, sub_filters=None, cats=(),
                   extra_params=None, occasion_aliases=None, anchor=''):
    """Facets + validated filter state for a product listing page.

    mode='client': every product is rendered and catalog_filters.js filters cards in the browser.
    mode='server': products are filtered and sorted here (before pagination) and filter clicks
                   reload the page with the new query string.
    """
    products = list(products)
    color_filters = color_facets(products)
    style_filters = _get_collection_style_filters(style_category, products)
    occasion_filters = _get_occasion_filters(products)
    finish_filters = _get_metal_finish_filters(products)
    if sub_filters is None:
        sub_filters = style_filters
    subs = [s['slug'] for s in sub_filters]

    state = parse_filter_state(
        request.GET,
        subs=subs,
        colors=[c['slug'] for c in color_filters],
        occasions=[o['slug'] for o in occasion_filters if o['count']],
        finishes=[f['slug'] for f in finish_filters if f['count']],
        cats=cats,
        occasion_aliases=occasion_aliases,
    )

    if mode == 'server':
        filtered = sort_products(apply_filters(products, state), state['sort'])
    else:
        filtered = products

    qs = state_querystring(state, extra_params)
    return {
        'filtered': filtered,
        'state': state,
        'context': {
            'color_filters': color_filters,
            'style_filters': style_filters,
            'sub_filters': sub_filters,
            'occasion_filters': occasion_filters,
            'finish_filters': finish_filters,
            'price_filters': price_facets(products),
            'special_filters': special_facets(products),
            'sort_options': list(SORT_LABELS.items()),
            'filter_state': state,
            'filter_count': active_filter_count(state),
            'filter_config': {**client_state(state, mode, extra_params), 'anchor': anchor},
            'page_prefix': '?' + qs + '&' if qs else '?',
        },
    }


# ---------------------------------------------------------------------------
# COLLECTIONS
# ---------------------------------------------------------------------------

def collections(request):
    main_categories = list(Category.objects.filter(parent__isnull=True).exclude(name__icontains='test').exclude(slug__icontains='test').prefetch_related('subcategories').order_by('order', 'id'))

    active_cat_slug = request.GET.get('cat', '').strip().lower()

    # Legacy/short occasion names used in banner links -> the 4 core occasion facets.
    # Any other value (e.g. an admin-added FilterOption slug) is validated by parse_filter_state.
    OCCASION_ALIAS = {
        'bridal': 'wedding-bridal',
        'wedding': 'wedding-bridal',
        'daily': 'daily-office',
        'office': 'daily-office',
        'cocktail': 'cocktail-party',
        'party': 'cocktail-party',
        'sangeet': 'cocktail-party',
        'reception': 'cocktail-party',
        'haldi': 'haldi-mehendi',
        'mehendi': 'haldi-mehendi',
    }

    # Determine active main category
    active_main_cat = None
    if active_cat_slug:
        active_main_cat = next((c for c in main_categories if c.slug.lower() == active_cat_slug), None)

    # Occasion curation mapping for header copy
    OCCASION_MAP = {
        'wedding-bridal': {
            'key': 'wedding-bridal',
            'title': 'Wedding & Bridal Jewellery',
            'eyebrow': 'Royal Wedding Edit',
            'desc': 'Heritage bridal chokers, statement necklace sets with maang tikka, and royal jhumkas crafted for wedding ceremonies.',
            'badge': 'Wedding & Bridal',
        },
        'daily-office': {
            'key': 'daily-office',
            'title': 'Daily Office Wear Jewellery',
            'eyebrow': 'Everyday Minimal Edit',
            'desc': 'Featherlight solitaire studs, sleek pendants, and anti-tarnish everyday accents tailored for effortless office elegance.',
            'badge': 'Daily Office Wear',
        },
        'cocktail-party': {
            'key': 'cocktail-party',
            'title': 'Cocktail & Party Glam',
            'eyebrow': 'Evening Statement Edit',
            'desc': 'High-sparkle baguette crystals, radiant zircons, and tiara-flow sets made to dazzle evening receptions and cocktail nights.',
            'badge': 'Cocktail & Party',
        },
        'haldi-mehendi': {
            'key': 'haldi-mehendi',
            'title': 'Haldi & Mehendi Festive Edit',
            'eyebrow': 'Festive Celebration Edit',
            'desc': 'Auspicious gold tones, emerald greens, floral drops, and traditional chandbalis curated for vibrant Haldi & Mehendi celebrations.',
            'badge': 'Haldi & Mehendi',
        },
    }

    FINISH_MAP = {
        'anti-tarnish-gold': {
            'title': 'Anti-Tarnish Gold Jewellery',
            'desc': 'Anti-tarnish gold-plated pieces made for lasting shine and comfortable everyday wear.',
        },
        'crystal-zircon': {
            'title': 'Sparkling Crystal & Zircon Jewellery',
            'desc': 'Precision-cut American diamond, crystal, and zircon silhouettes with high-shine brilliance.',
        },
        'oxidised-silver': {
            'title': 'Oxidised Silver Jewellery',
            'desc': 'Artisanal antique silver and boho statement silhouettes for timeless ethnic and fusion styling.',
        },
    }

    # Base products for category context (all products loaded for instant client-side faceted filtering)
    base_products_qs = Product.objects.filter(is_active=True).select_related('category', 'category__parent').prefetch_related('colors', 'sub_categories__parent', 'category__subcategories', 'category__parent__subcategories', 'gallery_images').distinct().order_by('-created')
    if active_main_cat:
        base_products_qs = base_products_qs.filter(Q(category=active_main_cat) | Q(category__parent=active_main_cat))

    base_products = list(base_products_qs)
    total_count = len(base_products)

    # Subcategories to display inside the filter drawer
    if active_main_cat:
        subcategories = list(active_main_cat.subcategories.all().order_by('order', 'id'))
    else:
        subcategories = list(Category.objects.filter(parent__isnull=False).exclude(name__icontains='test').exclude(slug__icontains='test').select_related('parent').order_by('parent__order', 'order', 'name'))

    for sub in subcategories:
        sub.slug_lower = sub.slug.lower()
        sub.product_count = sum(1 for p in base_products if sub.slug_lower in p.style_tags)
    subcategories = [s for s in subcategories if s.product_count > 0]

    products = attach_offers(base_products)
    attach_review_stats(products)
    listing = _build_listing(
        request, products, mode='client',
        sub_filters=[{'slug': s.slug_lower, 'name': s.name, 'count': s.product_count} for s in subcategories],
        extra_params={'cat': active_main_cat.slug.lower()} if active_main_cat else None,
        occasion_aliases=OCCASION_ALIAS,
    )
    state = listing['state']
    occasion_data = OCCASION_MAP.get(state['occasion'])
    finish_data = FINISH_MAP.get(state['finish'])

    return render(request, 'store/collections.html', {
        **listing['context'],
        'categories': main_categories,
        'active_main_cat': active_main_cat,
        'active_cat_slug': active_main_cat.slug.lower() if active_main_cat else '',
        'active_sub_slug': '' if state['sub'] == 'all' else state['sub'],
        'active_occasion': '' if state['occasion'] == 'all' else state['occasion'],
        'active_finish': '' if state['finish'] == 'all' else state['finish'],
        'occasion_data': occasion_data,
        'finish_data': finish_data,
        'subcategories': subcategories,
        'total_count': total_count,
        'products': products,
    })


def collection_detail(request, slug):
    category = Category.objects.filter(slug__iexact=slug).select_related('parent').first()
    if category is None:
        raise Http404("Collection not found")
    is_subcollection = (category.parent is not None or category.slug == 'layered-necklaces')
    parent_category = category.parent if category.parent else (Category.objects.filter(slug='necklaces').first() if is_subcollection else None)
    if is_subcollection and parent_category is None:
        # e.g. 'layered-necklaces' exists but 'necklaces' was renamed: treat it as a main collection
        is_subcollection = False
    main_cat = parent_category if is_subcollection else category

    # Fetch all products under main category
    all_main_products = list(Product.objects.filter(
        Q(category=main_cat) | Q(category__parent=main_cat),
        is_active=True
    ).select_related('category', 'category__parent').prefetch_related('colors', 'sub_categories__parent', 'category__subcategories', 'category__parent__subcategories', 'gallery_images').distinct().order_by('-created'))
    total_main_count = len(all_main_products)

    # A sub-collection page (/collections/studs/) shows only that sub-category; every other
    # filter, including ?sub= on a main collection, is applied in the browser.
    other_collection_products = []
    if is_subcollection:
        cat_slug = category.slug.lower()
        products = [p for p in all_main_products if p.category_id == category.id or cat_slug in p.style_tags]
        matched_ids = {p.pk for p in products}
        other_collection_products = [p for p in all_main_products if p.pk not in matched_ids][:12]
        if other_collection_products:
            other_collection_products = attach_offers(other_collection_products)
            attach_review_stats(other_collection_products)
    else:
        products = all_main_products
    products = attach_offers(products)
    attach_review_stats(products)

    listing = _build_listing(request, products, mode='client', style_category=category)

    CATEGORY_TAGLINES = {
        'earrings': 'Anti-tarnish plated earrings — delivered in a signature velvet jewellery box',
        'necklaces': 'Anti-tarnish necklaces, chokers & bridal sets — delivered in a velvet jewellery pouch',
        'bracelets': 'Cuffs, bracelets & hathphool accents for everyday and festive wear',
        'rings': 'Anti-tarnish adjustable and solitaire rings',
    }
    CATEGORY_INTROS = {
        'earrings': (
            'Discover MAPScart’s curated earring collection featuring anti-tarnish gold-plated daily studs, '
            'pearl and crystal drops, festive jhumkas, chandbalis, and statement chandelier earrings. '
            'Each pair is designed for comfortable '
            'all-day wear across office routines, weddings, and evening celebrations. '
            'Every pair of earrings arrives gift-ready inside our signature velvet jewellery box '
            'with a microfiber polishing cloth and fast insured dispatch across Delhi NCR and India.'
        ),
        'necklaces': (
            'Explore MAPScart’s necklace and bridal set collection — spanning minimal anti-tarnish daily chains, '
            'delicate solitaires, luminous pearl chokers, and heirloom-inspired wedding necklace sets paired with '
            'matching earrings and maang tikka. Each piece is selected in Delhi for balanced weight, secure clasp '
            'finishing, and comfortable wear. Packed inside our plush velvet '
            'jewellery pouch with complimentary care tips and free delivery across India, our demi-fine necklaces '
            'are made to transition effortlessly from everyday styling to Haldi, Sangeet, and reception celebrations.'
        ),
        'bracelets': (
            'Shop MAPScart bracelets, cuffs, and handcrafted hathphool accents designed for effortless wrist stacking '
            'and festive elegance. Finished with a protective anti-tarnish coating, '
            'each piece delivers refined shine without heavy weight. Whether you are dressing for daily office wear or pairing a bridal ensemble, '
            'every bracelet arrives in velvet keepsake packaging with free insured delivery across Delhi NCR and India.'
        ),
        'rings': (
            'Explore adjustable rings, solitaire silhouettes, and everyday statement bands finished with '
            'anti-tarnish plating for comfortable wear across daily and festive occasions.'
        ),
    }
    lookup_slug = category.slug.lower()
    category_tagline = CATEGORY_TAGLINES.get(lookup_slug) or (
        f"Curated {category.name.lower()} from our {main_cat.name.lower()} edit — anti-tarnish finish"
        if is_subcollection else
        "Anti-tarnish plated & demi-fine jewellery crafted for comfortable everyday and festive wear"
    )
    category_intro = (getattr(category, 'description', '') or '').strip()
    if not category_intro:
        category_intro = CATEGORY_INTROS.get(lookup_slug) or (
            f"Browse MAPScart’s curated {category.name.lower()} edit from our {main_cat.name.lower()} collection. "
            f"Each demi-fine piece is finished with anti-tarnish plating. "
            f"Lightweight for extended festive and everyday wear, your order is hand-inspected "
            f"in Delhi and packed gift-ready in our signature velvet box or pouch with free insured delivery across India."
            if is_subcollection else
            f"Explore MAPScart’s {category.name.lower()} collection — curated in Delhi with anti-tarnish plating, "
            f"signature velvet keepsake packaging, and free delivery across Delhi NCR and India."
        )

    return render(request, 'store/collection_detail.html', {
        **listing['context'],
        'category': category,
        'main_cat': main_cat,
        'is_subcollection': is_subcollection,
        'parent_category': parent_category,
        'total_main_count': total_main_count,
        'category_tagline': category_tagline,
        'category_intro': category_intro,
        'products': products,
        'other_collection_products': other_collection_products,
    })


# ---------------------------------------------------------------------------
# STATIC PAGES
# ---------------------------------------------------------------------------

def about(request):
    return render(request, 'store/about.html')


def faq(request):
    return render(request, 'store/faq.html')


def privacy_policy(request):
    return render(request, 'store/privacy.html')


def shipping_policy(request):
    return render(request, 'store/shipping_policy.html')


def return_policy(request):
    return render(request, 'store/return_policy.html')


def terms_conditions(request):
    return render(request, 'store/terms.html')


def _validate_contact_inquiry(name, email, phone, subject, message):
    """
    Rigorously validates contact form inputs against junk data, fake domains,
    invalid mobile numbers, and spam submissions.
    Returns: (is_valid, error_message, cleaned_dict)
    """
    cleaned_name = strip_tags(name or '').strip()
    cleaned_email = strip_tags(email or '').strip()
    cleaned_phone = strip_tags(phone or '').strip()
    cleaned_subject = strip_tags(subject or '').strip()
    cleaned_message = strip_tags(message or '').strip()

    # 1. Missing fields
    if not cleaned_name:
        return False, "Please enter your full name.", None
    if not cleaned_email:
        return False, "Please enter your email address.", None
    if not cleaned_phone:
        return False, "Please enter your mobile number.", None
    if not cleaned_subject:
        return False, "Please enter a subject.", None
    if not cleaned_message:
        return False, "Please enter your message.", None

    # 2. Name validation
    if len(cleaned_name) < 2 or len(cleaned_name) > 60:
        return False, "Full name must be between 2 and 60 characters.", None

    # Only alphabetic letters, spaces, dots, hyphens, and apostrophes
    # (letters of ANY language are fine: José, Müller, 李明, محمد, अनिल ...)
    # (category L = letters, M = the vowel signs / accents that go with them)
    if not all(unicodedata.category(ch)[0] in 'LM' or ch in " .'\u2019-" for ch in cleaned_name):
        return False, "Full name may only contain letters, spaces, dots, hyphens, and apostrophes.", None

    # Must contain at least two actual letters
    letters = [ch for ch in cleaned_name if unicodedata.category(ch)[0] == 'L']
    if len(letters) < 2:
        return False, "Please enter a genuine full name with at least 2 letters.", None

    # Reject repeated junk characters (e.g., 'aaaaa', 'xxxxxx')
    if re.search(r"(.)\1{3,}", cleaned_name.lower()):
        return False, "Please enter a genuine full name without repeated random characters.", None

    # 3. Email validation
    EMAIL_PATTERN = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,10}$"
    if not re.match(EMAIL_PATTERN, cleaned_email):
        return False, "Please enter a valid email address with a domain extension (e.g. name@example.com).", None

    domain_part = cleaned_email.split('@')[-1].lower()
    if '.' not in domain_part:
        return False, "Email address must include a valid domain extension like .com or .in (e.g. name@example.com).", None

    domain_parts = domain_part.rsplit('.', 1)
    domain_body, tld = domain_parts[0], domain_parts[1]
    if len(domain_body) < 2 or len(tld) < 2:
        return False, "Please enter a complete and valid email address (e.g. name@gmail.com).", None

    # Reject fake/dummy domains like 'xxxxx', 'fake', 'mailinator', single repeated character domains
    if re.search(r"^(.)\1+$", domain_body) or domain_body in ['xxxxx', 'test', 'tempmail', 'mailinator', 'example']:
        return False, "Please provide a genuine, active email address so we can reach you.", None

    # 4. Mobile Number validation
    raw_digits = re.sub(r"[^\d+]", "", cleaned_phone)
    digits_only = re.sub(r"\D", "", raw_digits)

    standard_10 = ""
    if len(digits_only) == 10:
        standard_10 = digits_only
    elif len(digits_only) == 11 and digits_only.startswith('0'):
        standard_10 = digits_only[1:]
    elif len(digits_only) == 12 and digits_only.startswith('91'):
        standard_10 = digits_only[2:]
    elif raw_digits.startswith('+91') and len(digits_only) == 12:
        standard_10 = digits_only[2:]

    if standard_10:
        # Check prefix: In India, valid mobile numbers MUST start with 6, 7, 8, or 9
        if not re.match(r"^[6-9]\d{9}$", standard_10):
            return False, "Mobile number must be a valid 10-digit number starting with 6, 7, 8, or 9 (numbers starting with 2, 3, 4, 5 are invalid).", None

        # Check for dummy repetitive numbers (e.g., 9999999999, 8888888888, 1234567890)
        if len(set(standard_10)) <= 2 or standard_10 in ['9876543210', '9898989898', '9090909090', '9191919191']:
            return False, "Please enter a genuine, working mobile number.", None

        cleaned_phone = standard_10
    elif raw_digits.startswith('+') and 10 <= len(digits_only) <= 15:
        # International phone with +CountryCode
        if len(set(digits_only)) <= 2:
            return False, "Please enter a genuine international phone number.", None
        cleaned_phone = raw_digits
    else:
        return False, "Please enter a valid 10-digit mobile number starting with 6, 7, 8, or 9 (e.g. 9876543210).", None

    # 5. Subject validation
    if len(cleaned_subject) < 3 or len(cleaned_subject) > 120:
        return False, "Subject must be between 3 and 120 characters.", None

    if len(re.sub(r"[^a-zA-Z0-9]", "", cleaned_subject)) < 2:
        return False, "Please enter a meaningful subject for your inquiry.", None

    # 6. Message validation
    if len(cleaned_message) < 10 or len(cleaned_message) > 2000:
        return False, "Message must be between 10 and 2,000 characters.", None

    if len(re.sub(r"[^a-zA-Z0-9]", "", cleaned_message)) < 5:
        return False, "Please enter a detailed message describing your inquiry.", None

    cleaned_data = {
        'name': cleaned_name,
        'email': cleaned_email.lower(),
        'phone': cleaned_phone,
        'subject': cleaned_subject,
        'message': cleaned_message,
    }
    return True, None, cleaned_data


def contact(request):
    form_data = {}
    if request.method == 'POST':
        # 1. Anti-bot honeypot check (hidden field)
        if request.POST.get('website'):
            # Automated bot triggered honeypot; silently succeed without saving
            messages.success(request, "Thank you. Your inquiry has been forwarded to our atelier.")
            return redirect('store:contact')

        # 2. Rate limiting (anti-spam cooldown: 10s per session)
        now = time.time()
        last_ts = request.session.get('last_contact_ts', 0)
        if now - last_ts < 10:
            messages.error(request, "Please wait a few seconds before submitting another inquiry.")
            return render(request, 'store/contact.html', {
                'form_data': {
                    'name': request.POST.get('name', ''),
                    'email': request.POST.get('email', ''),
                    'phone': request.POST.get('phone', ''),
                    'subject': request.POST.get('subject', ''),
                    'message': request.POST.get('message', ''),
                }
            })

        # 3. Comprehensive server-side validation
        is_valid, err_msg, cleaned = _validate_contact_inquiry(
            name=request.POST.get('name'),
            email=request.POST.get('email'),
            phone=request.POST.get('phone'),
            subject=request.POST.get('subject'),
            message=request.POST.get('message'),
        )

        if not is_valid:
            messages.error(request, err_msg)
            return render(request, 'store/contact.html', {
                'form_data': {
                    'name': request.POST.get('name', ''),
                    'email': request.POST.get('email', ''),
                    'phone': request.POST.get('phone', ''),
                    'subject': request.POST.get('subject', ''),
                    'message': request.POST.get('message', ''),
                }
            })

        # 4. Save validated and sanitized inquiry to DB
        inquiry = ContactInquiry.objects.create(
            name=cleaned['name'],
            email=cleaned['email'],
            phone=cleaned['phone'],
            subject=cleaned['subject'],
            message=cleaned['message']
        )
        from .emails import send_contact_inquiry_email
        send_contact_inquiry_email(inquiry)
        request.session['last_contact_ts'] = now
        messages.success(request, "Thank you! Your inquiry has been received. Our advisors will contact you shortly.")
        return redirect('store:contact')

    return render(request, 'store/contact.html', {'form_data': form_data})


def search_products(request):
    query = clean_search_query(request.GET.get('q', ''))

    if query:
        q_lower = query.lower()
        occasion_filter = None
        if 'haldi' in q_lower:
            occasion_filter = Q(title__icontains='gold') | Q(title__icontains='yellow') | Q(colors__name__icontains='yellow') | Q(sub_categories__slug__in=['jhumke', 'chandbali'])
        elif 'mehendi' in q_lower or 'mehndi' in q_lower:
            occasion_filter = Q(title__icontains='green') | Q(title__icontains='verdant') | Q(title__icontains='emerald') | Q(colors__name__icontains='green')
        elif 'sangeet' in q_lower or 'cocktail' in q_lower:
            occasion_filter = Q(title__icontains='baguette') | Q(title__icontains='crystal') | Q(title__icontains='blue') | Q(title__icontains='crown') | Q(title__icontains='starlight')
        elif 'bridal' in q_lower or 'wedding' in q_lower or 'dulhan' in q_lower:
            occasion_filter = Q(category__slug='necklaces') | Q(sub_categories__slug__in=['chokers-sets', 'chokers-sets-1']) | Q(title__icontains='set') | Q(title__icontains='bridal')
        elif 'reception' in q_lower:
            occasion_filter = Q(title__icontains='tiara') | Q(title__icontains='solitaire') | Q(title__icontains='serenity') | Q(title__icontains='halo') | Q(sub_categories__slug__in=['tennis-bracelets', 'studs'])

        base_search = (
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(sku__icontains=query)
            | Q(colors__sku__icontains=query)
            | Q(category__name__icontains=query)
            | Q(sub_categories__name__icontains=query)
        )
        if occasion_filter:
            base_search = base_search | occasion_filter

        # Filter for active products matching the query
        product_list = Product.objects.filter(
            base_search,
            is_active=True
        ).select_related('category', 'category__parent').prefetch_related('colors', 'sub_categories__parent', 'category__subcategories', 'category__parent__subcategories', 'gallery_images').distinct().order_by('-id')
    else:
        product_list = Product.objects.none()

    listing = _build_listing(request, product_list, mode='server', extra_params={'q': query} if query else None, anchor='search-results')
    page_obj = Paginator(listing['filtered'], 20).get_page(request.GET.get('page'))
    attach_offers(page_obj.object_list)
    attach_review_stats(page_obj.object_list)

    user_wishlist = []
    if request.user.is_authenticated:
        user_wishlist = list(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))

    return render(request, 'store/search.html', {
        **listing['context'],
        'page_obj': page_obj,
        'result_total': len(listing['filtered']),
        'query': query,
        'user_wishlist': user_wishlist,
    })

def sale_products(request):
    # On sale = base price or any available colour discounted below its MRP
    all_active = Product.objects.filter(is_active=True).select_related('category', 'category__parent').prefetch_related('colors', 'sub_categories__parent', 'category__subcategories', 'category__parent__subcategories', 'gallery_images').order_by('-id')
    sale_list = [p for p in all_active if p.is_on_sale]

    # Root-category tabs, only for categories that actually have deals
    root_categories = list(Category.objects.filter(parent__isnull=True).exclude(name__icontains='test').exclude(slug__icontains='test').order_by('order', 'id'))
    categories = [c for c in root_categories if any(product_matches(p, {'cat': c.slug.lower()}) for p in sale_list)]

    # ?category= matches the category itself plus all of its sub-categories
    category_slug = request.GET.get('category', '').strip().lower()
    selected_category = next((c for c in categories if c.slug.lower() == category_slug), None)
    if selected_category:
        sale_list = [p for p in sale_list if product_matches(p, {'cat': selected_category.slug.lower()})]

    page_obj = Paginator(sale_list, 12).get_page(request.GET.get('page'))
    attach_offers(page_obj.object_list)
    attach_review_stats(page_obj.object_list)

    user_wishlist = []
    if request.user.is_authenticated:
        user_wishlist = list(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))

    return render(request, 'store/sale.html', {
        'page_obj': page_obj,
        'categories': categories,
        'selected_category': selected_category,
        'page_prefix': ('?' + urlencode({'category': selected_category.slug.lower()}) + '&') if selected_category else '?',
        'user_wishlist': user_wishlist,
    })


@login_required(login_url='store:login_user')
def wishlist(request):
    # Fetch all wishlist records for this user and pull in the product data
    wishlist_records = Wishlist.objects.filter(user=request.user).select_related('product', 'product__category')

    return render(request, 'store/wishlist.html', {
        'wishlist_records': wishlist_records,
    })


def toggle_wishlist(request, product_id):
    # Used by the heart buttons (AJAX). Always answers with JSON.
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'login_required'}, status=401)

    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)

    product = get_object_or_404(Product, id=product_id)
    # get_or_create looks for the like. If it doesn't exist, it creates it.
    w_item, created = Wishlist.objects.get_or_create(user=request.user, product=product)

    if not created:
        # It already existed, so the user is "un-liking" it
        w_item.delete()
        return JsonResponse({'status': 'removed'})

    return JsonResponse({'status': 'added'})


# ---------------------------------------------------------------------------
# ERROR PAGES (400 / 403 / 404 / 500)
# Shown with the real status code, then the page sends the visitor to the home page.
# These only run when DEBUG = False.
# ---------------------------------------------------------------------------

def _error_page(request, status):
    try:
        return render(request, 'store/error.html', {'status': status}, status=status)
    except Exception:
        from django.http import HttpResponse
        return HttpResponse(
            f"<!DOCTYPE html><html><head><title>Error {status}</title><style>body{{font-family:sans-serif;text-align:center;padding:60px 20px;color:#132639}}h1{{font-size:36px;margin-bottom:12px}}p{{color:#52637a;font-size:16px}}a{{display:inline-block;margin-top:20px;padding:12px 24px;background:#1F3A66;color:#fff;text-decoration:none;border-radius:999px}}</style></head><body><h1>Something went wrong ({status})</h1><p>We are temporarily experiencing connection issues. Please refresh or try again in a moment.</p><a href='/'>Return to Home</a></body></html>",
            status=status
        )


def bad_request(request, exception=None):
    return _error_page(request, 400)


def permission_denied(request, exception=None):
    return _error_page(request, 403)


def page_not_found(request, exception=None):
    return _error_page(request, 404)


def server_error(request):
    return _error_page(request, 500)

@require_POST
def save_cart_contact(request):
    """
    Real-time AJAX endpoint called on checkout page when user fills in contact details.
    Allows capturing customer name, email, and mobile number even if they abandon checkout.
    """
    cart = _get_cart(request, create=False)
    if not cart:
        return JsonResponse({'status': 'no_cart'})

    full_name = (request.POST.get('full_name') or '').strip()[:200]
    email = (request.POST.get('email') or '').strip()[:200]
    mobile_number = (request.POST.get('mobile_number') or '').strip()[:30]

    changed = False
    if full_name and cart.customer_name != full_name:
        cart.customer_name = full_name
        changed = True
    if email and cart.customer_email != email:
        cart.customer_email = email
        changed = True
    if mobile_number and cart.customer_phone != mobile_number:
        cart.customer_phone = mobile_number
        changed = True
    if request.user.is_authenticated and not cart.user:
        cart.user = request.user
        changed = True

    if changed:
        cart.save(update_fields=['customer_name', 'customer_email', 'customer_phone', 'user', 'updated_at'])

    return JsonResponse({'status': 'saved'})


def google_products_feed(request):
    """Product list for Google Merchant Center (free Google Shopping listings).
    Add this address in Merchant Center > Products > Feeds: https://www.mapscart.com/feeds/google-products.xml
    Shipping and tax are set inside Merchant Center, not here."""
    from xml.sax.saxutils import escape as xml_escape
    base = getattr(settings, 'SITE_BASE_URL', 'https://www.mapscart.com').rstrip('/')
    items = []
    qs = Product.objects.filter(is_active=True).select_related('category')
    for p in qs:
        if not p.image:
            continue          # Google rejects products without a picture
        desc = strip_tags(p.description or '').strip() or p.title
        desc = ' '.join(desc.split())[:4900]
        price = Decimal(str(p.price))
        mrp = Decimal(str(p.mrp)) if getattr(p, 'mrp', None) else None
        price_xml = f"<g:price>{(mrp if mrp and mrp > price else price):.2f} INR</g:price>"
        if mrp and mrp > price:
            price_xml += f"<g:sale_price>{price:.2f} INR</g:sale_price>"
        items.append(
            "<item>"
            f"<g:id>{xml_escape(str(p.sku or p.pk))}</g:id>"
            f"<title>{xml_escape(p.title[:150])}</title>"
            f"<description>{xml_escape(desc)}</description>"
            f"<link>{base}{reverse('store:product_detail', args=[p.pk])}</link>"
            f"<g:image_link>{xml_escape(p.image.url)}</g:image_link>"
            f"<g:availability>{'in_stock' if p.in_stock else 'out_of_stock'}</g:availability>"
            f"{price_xml}"
            "<g:condition>new</g:condition>"
            "<g:brand>MAPScart</g:brand>"
            "<g:identifier_exists>no</g:identifier_exists>"
            "<g:google_product_category>188</g:google_product_category>"
            f"<g:product_type>{xml_escape(p.category.name if p.category else 'Jewellery')}</g:product_type>"
            "<g:gender>female</g:gender><g:age_group>adult</g:age_group>"
            "</item>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0"><channel>'
        f"<title>MAPScart</title><link>{base}/</link><description>MAPScart demi-fine and anti-tarnish jewellery</description>"
        + ''.join(items) + '</channel></rss>'
    )
    return HttpResponse(xml, content_type='application/xml; charset=utf-8')


# ---------------------------------------------------------------------------
# GUIDES (buying and care articles, see store/guides.py)
# ---------------------------------------------------------------------------

def _guide_links(guide):
    out = []
    for label, name, arg in guide.get('links', []):
        if name == 'store:collections_occasion':
            url = f"{reverse('store:collections')}?occasion={arg}"
        elif arg:
            url = reverse(name, args=[arg])
        else:
            url = reverse(name)
        out.append({'label': label, 'url': url})
    return out


def guides_index(request):
    from .guides import GUIDES
    return render(request, 'store/guides.html', {'guides': GUIDES})


def guide_detail(request, slug):
    from .guides import GUIDES, GUIDES_BY_SLUG
    guide = GUIDES_BY_SLUG.get(slug)
    if guide is None:
        raise Http404("Guide not found")
    return render(request, 'store/guide_detail.html', {
        'guide': guide,
        'shop_links': _guide_links(guide),
        'other_guides': [g for g in GUIDES if g['slug'] != slug][:3],
    })


# ---------------------------------------------------------------------------
# SITE CHECK (staff only): opens every public page the way a visitor would and lists any that crash
# ---------------------------------------------------------------------------

def site_health_check(request):
    import traceback
    from html import escape
    from django.shortcuts import redirect
    from django.test import Client

    if not (request.user.is_authenticated and request.user.is_active and request.user.is_staff):
        return redirect('/admin/login/?next=/admin/site-check/')

    try:
        start = max(0, int(request.GET.get('start', 0)))
    except ValueError:
        start = 0
    size = 25

    urls = []
    if start == 0:
        from .guides import GUIDES
        urls += ['/', reverse('store:collections'), '/sale/', reverse('store:faq'), reverse('store:shipping_policy'),
                 reverse('store:return_policy'), reverse('store:privacy'), reverse('store:terms'), reverse('store:guides'),
                 reverse('store:google_products_feed'), '/sitemap.xml', '/robots.txt', '/llms.txt']
        urls += [f"/guides/{g['slug']}/" for g in GUIDES]
        urls += [f"{reverse('store:collections')}?occasion={k}" for k in ('haldi', 'mehendi', 'sangeet', 'bridal', 'reception')]
        for c in Category.objects.all():
            urls.append(reverse('store:collection_detail', args=[c.slug]) if c.slug else f'/collections/(blank slug for category id {c.pk})/')
    ids = list(Product.objects.filter(is_active=True).order_by('pk').values_list('pk', flat=True))
    batch = ids[start:start + size]
    urls += [f'/item/{pk}/' for pk in batch]

    client = Client(raise_request_exception=True)
    host = request.get_host()
    bad, ok = [], 0
    for url in urls:
        try:
            r = client.get(url, HTTP_HOST=host, secure=True)
            if r.status_code >= 400:
                bad.append((url, f'HTTP {r.status_code}'))
            else:
                ok += 1
        except Exception:
            bad.append((url, traceback.format_exc().strip().splitlines()[-1]))

    rows = ''.join(
        f'<tr><td><a href="{escape(u)}" target="_blank">{escape(u)}</a></td><td style="color:#b00020">{escape(m)}</td></tr>'
        for u, m in bad
    ) or '<tr><td colspan="2" style="color:#0a7a3d">No problems found in this batch.</td></tr>'
    nxt = start + size
    nav = (f'<a href="?start={nxt}">Check the next {size} products &rarr;</a>' if nxt < len(ids)
           else '<b>All products checked.</b>')
    html = (
        '<!doctype html><meta charset="utf-8"><title>Site check</title>'
        '<body style="font-family:system-ui,sans-serif;max-width:900px;margin:30px auto;padding:0 16px">'
        '<h2>Site check</h2>'
        f'<p>Pages opened this round: {len(urls)} &middot; fine: {ok} &middot; <b>problems: {len(bad)}</b>. '
        f'Products {start + 1} to {min(nxt, len(ids))} of {len(ids)}.</p>'
        f'<table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse;width:100%">{rows}</table>'
        f'<p style="margin-top:20px">{nav}</p></body>'
    )
    return HttpResponse(html)
