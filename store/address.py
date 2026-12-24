"""Delivery-address rules per country (checkout).

To start delivering to another country later:
  1. add its code to SHIP_TO_COUNTRIES (here, or in core/settings.py as SHIP_TO_COUNTRIES = ['IN', 'AE']);
  2. decide its shipping charge and currency (checkout still charges in rupees).
Every country listed in COUNTRY_RULES already has the right state / postal-code / phone checks.
"""
import re

from django.conf import settings

INDIAN_STATES = [
    'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh', 'Goa', 'Gujarat', 'Haryana',
    'Himachal Pradesh', 'Jharkhand', 'Karnataka', 'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya',
    'Mizoram', 'Nagaland', 'Odisha', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura',
    'Uttar Pradesh', 'Uttarakhand', 'West Bengal', 'Andaman and Nicobar Islands', 'Chandigarh',
    'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Jammu and Kashmir', 'Ladakh', 'Lakshadweep', 'Puducherry',
]

# code: name, phone dial code, state label (None = no state box), state required, postal label, postal regex
# (None = no postal code), postal placeholder, how the postal code is tidied
COUNTRY_RULES = {
    'IN': dict(name='India', dial='91', state_label='State', state_required=True, states=INDIAN_STATES,
               postal_label='PIN Code', postal_re=r'\d{6}', postal_hint='6-digit PIN', postal_max=6, postal_numeric=True,
               phone_digits=(10, 10), phone_hint='10-digit mobile number'),
    'US': dict(name='United States', dial='1', state_label='State', state_required=True, states=None,
               postal_label='ZIP Code', postal_re=r'\d{5}(-\d{4})?', postal_hint='e.g. 10001', postal_max=10, postal_numeric=False,
               phone_digits=(10, 10), phone_hint='10-digit phone number'),
    'GB': dict(name='United Kingdom', dial='44', state_label='County (optional)', state_required=False, states=None,
               postal_label='Postcode', postal_re=r'[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}', postal_hint='e.g. SW1A 1AA', postal_max=8, postal_numeric=False,
               phone_digits=(9, 10), phone_hint='mobile number without 0'),
    'CA': dict(name='Canada', dial='1', state_label='Province', state_required=True, states=None,
               postal_label='Postal Code', postal_re=r'[A-Z]\d[A-Z] ?\d[A-Z]\d', postal_hint='e.g. M5V 2T6', postal_max=7, postal_numeric=False,
               phone_digits=(10, 10), phone_hint='10-digit phone number'),
    'AU': dict(name='Australia', dial='61', state_label='State / Territory', state_required=True, states=None,
               postal_label='Postcode', postal_re=r'\d{4}', postal_hint='4-digit postcode', postal_max=4, postal_numeric=True,
               phone_digits=(9, 9), phone_hint='mobile number without 0'),
    'AE': dict(name='United Arab Emirates', dial='971', state_label='Emirate', state_required=True, states=None,
               postal_label='Postal Code (optional)', postal_re=None, postal_hint='optional', postal_max=10, postal_numeric=False,
               phone_digits=(8, 9), phone_hint='mobile number without 0'),
    'SG': dict(name='Singapore', dial='65', state_label=None, state_required=False, states=None,
               postal_label='Postal Code', postal_re=r'\d{6}', postal_hint='6-digit postal code', postal_max=6, postal_numeric=True,
               phone_digits=(8, 8), phone_hint='8-digit phone number'),
}

DEFAULT_COUNTRY = 'IN'


def shipping_countries():
    """Countries the shop delivers to right now (India only until you add more)."""
    wanted = getattr(settings, 'SHIP_TO_COUNTRIES', None) or [DEFAULT_COUNTRY]
    return [c for c in wanted if c in COUNTRY_RULES] or [DEFAULT_COUNTRY]


def checkout_config():
    """What the checkout page needs: the country list and each country's rules (sent to the page's JavaScript)."""
    countries = shipping_countries()
    rules = {}
    for code in countries:
        r = COUNTRY_RULES[code]
        rules[code] = {
            'name': r['name'], 'dial': r['dial'], 'stateLabel': r['state_label'], 'stateRequired': r['state_required'],
            'states': r['states'], 'postalLabel': r['postal_label'], 'postalRe': r['postal_re'],
            'postalHint': r['postal_hint'], 'postalMax': r['postal_max'], 'postalNumeric': r['postal_numeric'],
            'phoneMin': r['phone_digits'][0], 'phoneMax': r['phone_digits'][1], 'phoneHint': r['phone_hint'],
        }
    return countries, rules


def clean_address(country, state, postal, phone):
    """Check state, postal code and phone for the chosen country.
    Returns (data, error). data = dict(country_code, country, state, postal_code, mobile_number)."""
    code = (country or DEFAULT_COUNTRY).strip().upper()
    if code not in shipping_countries():
        return None, "Sorry, we don't deliver to that country yet. Please choose a country from the list."
    r = COUNTRY_RULES[code]

    state = ' '.join((state or '').split())
    if r['state_label'] is None:
        state = ''
    elif r['state_required'] and not state:
        return None, f"Please enter your {r['state_label'].lower()}."
    elif r['states'] and state not in r['states']:
        return None, f"Please choose a valid {r['state_label'].lower()} from the list."
    if len(state) > 60:
        return None, "Please shorten the state / region."

    postal = ' '.join((postal or '').upper().split())
    if r['postal_re'] is None:
        if len(postal) > 12:
            return None, "Please shorten the postal code."
    else:
        compact = postal.replace(' ', '') if r['postal_numeric'] else postal
        if not re.fullmatch(r['postal_re'], compact):
            return None, f"Please enter a valid {r['postal_label'].replace(' (optional)', '')} for {r['name']} ({r['postal_hint']})."
        postal = compact
        if code == 'GB':
            postal = postal.replace(' ', ''); postal = postal[:-3] + ' ' + postal[-3:]
        elif code == 'CA':
            postal = postal.replace(' ', ''); postal = postal[:3] + ' ' + postal[3:]

    digits = re.sub(r'\D', '', phone or '')
    if code == 'IN':
        if len(digits) == 12 and digits.startswith('91'):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith('0'):
            digits = digits[1:]
        if len(digits) != 10:
            return None, "Please enter a valid 10-digit Indian mobile number."
        mobile = digits
    else:
        if digits.startswith(r['dial']) and len(digits) > r['phone_digits'][1]:
            digits = digits[len(r['dial']):]
        digits = digits.lstrip('0')
        lo, hi = r['phone_digits']
        if not lo <= len(digits) <= hi:
            return None, f"Please enter a valid phone number for {r['name']} ({r['phone_hint']}). We add +{r['dial']} for you."
        mobile = f"+{r['dial']}{digits}"

    return {'country_code': code, 'country': r['name'], 'state': state, 'postal_code': postal, 'mobile_number': mobile}, None
