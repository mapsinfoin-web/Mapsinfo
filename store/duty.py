"""Estimated import duties and VAT for international orders.

IMPORTANT: this is an ESTIMATE shown to the customer. It is NOT charged by us (Razorpay only collects
items + shipping). The customer pays any real duty/VAT to customs on delivery, so if customs charges
more than the estimate, MAPScart loses nothing.

Rates come from the "Import duty & VAT estimates" table in the admin (one row per country). Where a country
has no row, the built-in starting values below are used, and for any other country the general fallback.
All numbers are rough starting points: edit them in the admin whenever you learn better ones.
"""
from decimal import Decimal, ROUND_HALF_UP

from . import address as address_rules

# (duty %, tax %, flat duty per item in USD, flat applies only up to this order value in USD)
_EU = ('AT BE HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT SK SI ES SE').split()
STARTING = {c: (Decimal('0'), Decimal('20'), Decimal('3.5'), Decimal('175')) for c in _EU}   # EU: EUR 3 per item up to EUR 150, plus VAT (rate differs per country)
STARTING['GB'] = (Decimal('0'), Decimal('20'), Decimal('0'), None)                            # UK VAT 20%
FALLBACK = (Decimal('5'), Decimal('10'), Decimal('0'), None)                                   # general rough estimate for any other country
Q2 = Decimal('0.01')


def _db_rates():
    try:
        from .models import ImportTaxRate
        return {r.country_code: r for r in ImportTaxRate.objects.all()}
    except Exception:       # table not created yet: fall back to the built-in values instead of breaking checkout
        return {}


def _rule_for(code, db):
    """(duty %, tax %, flat USD, flat limit USD) or None when no estimate should be shown."""
    code = (code or '').upper()
    if code == address_rules.DEFAULT_COUNTRY:
        return None
    r = db.get(code)
    if r is not None:
        if not r.enabled:
            return None
        return (Decimal(r.duty_percent), Decimal(r.tax_percent), Decimal(r.flat_per_item_usd),
                Decimal(r.flat_limit_usd) if r.flat_limit_usd else None)
    return STARTING.get(code, FALLBACK)


def _calc(rule, goods_inr, qty, rate):
    duty_p, tax_p, flat_usd, limit_usd = rule
    goods = Decimal(goods_inr)
    value_usd = goods / rate if rate else Decimal(0)
    if flat_usd > 0 and (limit_usd is None or value_usd <= limit_usd):
        duty = flat_usd * rate * max(int(qty), 1)
    else:
        duty = goods * duty_p / 100
    tax = (goods + duty) * tax_p / 100
    return (duty + tax).quantize(Q2, rounding=ROUND_HALF_UP)


def estimate_import_charges(country_code, goods_total, qty=1):
    """Estimated duties + VAT in rupees (0 for India or a switched-off country). Never charged."""
    rule = _rule_for(country_code, _db_rates())
    if rule is None:
        return Decimal('0.00')
    return _calc(rule, goods_total, qty, address_rules.usd_to_inr())


def estimate_config():
    """Everything the checkout JavaScript needs to show the estimate when the customer changes country."""
    rate = address_rules.usd_to_inr()
    db = _db_rates()
    out = {}
    for code in address_rules.shipping_countries():
        rule = _rule_for(code, db)
        if rule is None:
            continue
        out[code] = {'duty': float(rule[0]), 'tax': float(rule[1]), 'flat': float(rule[2] * rate),
                     'limit': float(rule[3] * rate) if rule[3] else 0}
    return out
