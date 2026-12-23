"""
Stock rules, in one place.

Stock lives on two levels:
  * ProductColor.stock  - the real count for each colour variant;
  * Product.stock       - for products WITH colours, the total of their available colours
                          (the admin recalculates it on save); for products without colours,
                          the real count.

So every sale or return of a colour must move BOTH numbers, and a product that has colours is
always sold as a specific colour: if the customer didn't pick one (e.g. "Add to cart" on a product
card or the combo button), the default colour is used - the same one the product page preselects.
"""
from django.db.models import F
from django.db.models.functions import Greatest


class OutOfStock(Exception):
    """A product/colour can't cover the quantity requested."""


def default_variant(product, quantity=1):
    """The colour a shopper gets when they didn't choose one (None for products without colours)."""
    colours = product.available_colors
    if not colours:
        return None
    return (
        next((c for c in colours if c.in_stock and c.stock >= quantity), None)
        or next((c for c in colours if c.in_stock), None)
        or colours[0]
    )


def resolve_variant(product, variant=None, color_name='', quantity=1):
    """Which colour a cart line / gift really is. Never returns a colour of another product."""
    if variant is not None and variant.product_id == product.pk:
        return variant
    name = (color_name or '').strip().lower()
    if name:
        for c in product.all_colors:
            if c.name.strip().lower() == name:
                return c
    return default_variant(product, quantity)


def available_quantity(product, variant):
    if variant is not None:
        return variant.stock if variant.in_stock else 0
    if product.available_colors:
        return 0  # a product with colours can't be sold without one
    return product.stock


def take(product, variant, quantity):
    """Atomically remove stock (call inside transaction.atomic). Raises OutOfStock."""
    from .models import Product, ProductColor

    if variant is not None:
        updated = ProductColor.objects.filter(
            pk=variant.pk, product_id=product.pk, is_available=True, stock__gte=quantity,
        ).update(stock=F('stock') - quantity)
        if not updated:
            raise OutOfStock(f"{product.title} ({variant.name})")
        Product.objects.filter(pk=product.pk).update(stock=Greatest(F('stock') - quantity, 0))
        return

    updated = Product.objects.filter(pk=product.pk, stock__gte=quantity).update(stock=F('stock') - quantity)
    if not updated:
        raise OutOfStock(product.title)


def give_back(product_id, variant_id, quantity, color_name=''):
    """Return stock taken by `take` (order cancelled / expired)."""
    from .models import Product, ProductColor

    if variant_id:
        updated = ProductColor.objects.filter(pk=variant_id).update(stock=F('stock') + quantity)
    elif color_name:
        updated = ProductColor.objects.filter(
            product_id=product_id, name__iexact=color_name,
        ).update(stock=F('stock') + quantity)
    else:
        updated = 0
    # The colour total (or the plain product count) goes back up either way
    Product.objects.filter(pk=product_id).update(stock=F('stock') + quantity)
    return updated


def recalc_product_stock(product_id):
    """A product WITH colours shows the total of its available colours: recompute it after any colour change."""
    from django.db.models import Sum
    from .models import Product, ProductColor

    colours = ProductColor.objects.filter(product_id=product_id)
    if not colours.exists():
        return
    total = colours.filter(is_available=True).aggregate(s=Sum('stock'))['s'] or 0
    Product.objects.filter(pk=product_id).update(stock=total)
