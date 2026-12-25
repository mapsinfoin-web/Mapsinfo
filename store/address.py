"""Delivery-address and phone rules per country (checkout).

Which countries can order?  India plus high-income countries (the SHIP_TO_COUNTRIES list below). Set SHIP_TO_COUNTRIES in Vercel
(e.g. IN or IN,US,GB, or ALL for every country) to change it.
The big markets have their own state / postal-code / phone rules; the rest use simple optional rules.
(You must still decide its shipping charge and currency: checkout charges in rupees.)

Phone numbers: the customer picks a dial code (any country in the table can be a phone country, even if delivery is in India).
India numbers are stored as 10 digits; every other number is stored as +<dial><digits>.
"""
import re

from django.conf import settings

# India + high-income countries only (decision of the owner). Add or remove codes here, or set SHIP_TO_COUNTRIES in Vercel.
SHIP_TO_COUNTRIES = [
    'IN', 'US', 'CA', 'GB', 'AU', 'NZ', 'AE', 'SA', 'QA', 'KW', 'OM', 'BH', 'SG', 'HK', 'MO', 'JP', 'KR', 'TW', 'BN',
    'DE', 'FR', 'IT', 'ES', 'PT', 'NL', 'BE', 'AT', 'CH', 'IE', 'SE', 'NO', 'DK', 'FI', 'IS', 'LU', 'MT', 'CY', 'GR',
    'CZ', 'EE', 'LV', 'LT', 'SI', 'SK', 'HR', 'PL', 'HU', 'IL', 'LI', 'MC', 'AD',
]
DEFAULT_COUNTRY = 'IN'

INDIAN_STATES = [
    'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh', 'Goa', 'Gujarat', 'Haryana',
    'Himachal Pradesh', 'Jharkhand', 'Karnataka', 'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya',
    'Mizoram', 'Nagaland', 'Odisha', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura',
    'Uttar Pradesh', 'Uttarakhand', 'West Bengal', 'Andaman and Nicobar Islands', 'Chandigarh',
    'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Jammu and Kashmir', 'Ladakh', 'Lakshadweep', 'Puducherry',
]
US_STATES = [
    'Alabama', 'Alaska', 'Arizona', 'Arkansas', 'California', 'Colorado', 'Connecticut', 'Delaware', 'District of Columbia',
    'Florida', 'Georgia', 'Hawaii', 'Idaho', 'Illinois', 'Indiana', 'Iowa', 'Kansas', 'Kentucky', 'Louisiana', 'Maine',
    'Maryland', 'Massachusetts', 'Michigan', 'Minnesota', 'Mississippi', 'Missouri', 'Montana', 'Nebraska', 'Nevada',
    'New Hampshire', 'New Jersey', 'New Mexico', 'New York', 'North Carolina', 'North Dakota', 'Ohio', 'Oklahoma', 'Oregon',
    'Pennsylvania', 'Rhode Island', 'South Carolina', 'South Dakota', 'Tennessee', 'Texas', 'Utah', 'Vermont', 'Virginia',
    'Washington', 'West Virginia', 'Wisconsin', 'Wyoming',
]
CA_PROVINCES = [
    'Alberta', 'British Columbia', 'Manitoba', 'New Brunswick', 'Newfoundland and Labrador', 'Northwest Territories',
    'Nova Scotia', 'Nunavut', 'Ontario', 'Prince Edward Island', 'Quebec', 'Saskatchewan', 'Yukon',
]
AU_STATES = [
    'Australian Capital Territory', 'New South Wales', 'Northern Territory', 'Queensland', 'South Australia', 'Tasmania',
    'Victoria', 'Western Australia',
]
AE_EMIRATES = ['Abu Dhabi', 'Ajman', 'Dubai', 'Fujairah', 'Ras Al Khaimah', 'Sharjah', 'Umm Al Quwain']

# Postal-code shapes (uppercase, spaces optional where people type them either way).
_P5, _P4, _P6 = r'\d{5}', r'\d{4}', r'\d{6}'
_GENERIC = r'[A-Z0-9][A-Z0-9 \-]{1,9}'

# code, name, dial, phone digits (min, max), postal (regex or None, label, hint), state (label, required, list)
# A postal regex of None means "this country has no postal codes / optional": the box is optional.
_TABLE = [
    ('IN', 'India', '91', (10, 10), (r'\d{6}', 'PIN Code', '6-digit PIN'), ('State', True, INDIAN_STATES)),
    ('US', 'United States', '1', (10, 10), (r'\d{5}(-\d{4})?', 'ZIP Code', 'e.g. 10001'), ('State', True, US_STATES)),
    ('CA', 'Canada', '1', (10, 10), (r'[A-Z]\d[A-Z] ?\d[A-Z]\d', 'Postal Code', 'e.g. M5V 2T6'), ('Province', True, CA_PROVINCES)),
    ('GB', 'United Kingdom', '44', (9, 10), (r'[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}', 'Postcode', 'e.g. SW1A 1AA'), ('County (optional)', False, None)),
    ('AU', 'Australia', '61', (9, 9), (_P4, 'Postcode', '4-digit postcode'), ('State / Territory', True, AU_STATES)),
    ('NZ', 'New Zealand', '64', (8, 10), (_P4, 'Postcode', '4-digit postcode'), ('Region (optional)', False, None)),
    ('AE', 'United Arab Emirates', '971', (8, 9), (None, 'Postal Code (optional)', 'optional'), ('Emirate', True, AE_EMIRATES)),
    ('SA', 'Saudi Arabia', '966', (9, 9), (r'\d{5}(-\d{4})?', 'Postal Code', '5-digit code'), ('Province (optional)', False, None)),
    ('QA', 'Qatar', '974', (8, 8), (None, 'Postal Code (optional)', 'optional'), ('City / Municipality (optional)', False, None)),
    ('KW', 'Kuwait', '965', (8, 8), (_P5, 'Postal Code', '5-digit code'), ('Governorate (optional)', False, None)),
    ('OM', 'Oman', '968', (8, 8), (r'\d{3}', 'Postal Code', '3-digit code'), ('Governorate (optional)', False, None)),
    ('BH', 'Bahrain', '973', (8, 8), (r'\d{3,4}', 'Postal Code', '3 or 4 digits'), ('Governorate (optional)', False, None)),
    ('SG', 'Singapore', '65', (8, 8), (_P6, 'Postal Code', '6-digit code'), (None, False, None)),
    ('MY', 'Malaysia', '60', (9, 10), (_P5, 'Postcode', '5-digit postcode'), ('State', True, None)),
    ('HK', 'Hong Kong', '852', (8, 8), (None, 'Postal Code (optional)', 'optional'), ('District (optional)', False, None)),
    ('JP', 'Japan', '81', (9, 10), (r'\d{3}-?\d{4}', 'Postal Code', 'e.g. 100-0001'), ('Prefecture', True, None)),
    ('KR', 'South Korea', '82', (9, 10), (_P5, 'Postal Code', '5-digit code'), ('Province / City (optional)', False, None)),
    ('CN', 'China', '86', (11, 11), (_P6, 'Postal Code', '6-digit code'), ('Province', True, None)),
    ('TH', 'Thailand', '66', (9, 9), (_P5, 'Postal Code', '5-digit code'), ('Province', True, None)),
    ('ID', 'Indonesia', '62', (9, 12), (_P5, 'Postal Code', '5-digit code'), ('Province', True, None)),
    ('PH', 'Philippines', '63', (10, 10), (_P4, 'ZIP Code', '4-digit code'), ('Province (optional)', False, None)),
    ('VN', 'Vietnam', '84', (9, 10), (r'\d{5,6}', 'Postal Code', '5 or 6 digits'), ('Province (optional)', False, None)),
    ('LK', 'Sri Lanka', '94', (9, 9), (_P5, 'Postal Code', '5-digit code'), ('Province (optional)', False, None)),
    ('NP', 'Nepal', '977', (10, 10), (_P5, 'Postal Code', '5-digit code'), ('Province (optional)', False, None)),
    ('BD', 'Bangladesh', '880', (10, 10), (_P4, 'Postcode', '4-digit code'), ('Division (optional)', False, None)),
    ('PK', 'Pakistan', '92', (10, 10), (_P5, 'Postal Code', '5-digit code'), ('Province (optional)', False, None)),
    ('DE', 'Germany', '49', (10, 11), (_P5, 'Postcode', '5-digit postcode'), ('State (optional)', False, None)),
    ('FR', 'France', '33', (9, 9), (_P5, 'Postcode', '5-digit postcode'), (None, False, None)),
    ('IT', 'Italy', '39', (9, 10), (_P5, 'Postcode', '5-digit postcode'), ('Province (optional)', False, None)),
    ('ES', 'Spain', '34', (9, 9), (_P5, 'Postcode', '5-digit postcode'), ('Province (optional)', False, None)),
    ('PT', 'Portugal', '351', (9, 9), (r'\d{4}-\d{3}', 'Postcode', 'e.g. 1000-001'), (None, False, None)),
    ('NL', 'Netherlands', '31', (9, 9), (r'\d{4} ?[A-Z]{2}', 'Postcode', 'e.g. 1012 AB'), (None, False, None)),
    ('BE', 'Belgium', '32', (8, 9), (_P4, 'Postcode', '4-digit postcode'), (None, False, None)),
    ('AT', 'Austria', '43', (9, 13), (_P4, 'Postcode', '4-digit postcode'), (None, False, None)),
    ('CH', 'Switzerland', '41', (9, 9), (_P4, 'Postcode', '4-digit postcode'), ('Canton (optional)', False, None)),
    ('IE', 'Ireland', '353', (8, 9), (None, 'Eircode (optional)', 'optional'), ('County', True, None)),
    ('SE', 'Sweden', '46', (7, 10), (r'\d{3} ?\d{2}', 'Postcode', 'e.g. 114 55'), (None, False, None)),
    ('NO', 'Norway', '47', (8, 8), (_P4, 'Postcode', '4-digit postcode'), (None, False, None)),
    ('DK', 'Denmark', '45', (8, 8), (_P4, 'Postcode', '4-digit postcode'), (None, False, None)),
    ('FI', 'Finland', '358', (7, 12), (_P5, 'Postcode', '5-digit postcode'), (None, False, None)),
    ('PL', 'Poland', '48', (9, 9), (r'\d{2}-?\d{3}', 'Postcode', 'e.g. 00-001'), (None, False, None)),
    ('TR', 'Turkey', '90', (10, 10), (_P5, 'Postcode', '5-digit postcode'), ('Province (optional)', False, None)),
    ('RU', 'Russia', '7', (10, 10), (_P6, 'Postcode', '6-digit postcode'), ('Region (optional)', False, None)),
    ('IL', 'Israel', '972', (8, 9), (r'\d{5,7}', 'Postcode', '5 to 7 digits'), (None, False, None)),
    ('ZA', 'South Africa', '27', (9, 9), (_P4, 'Postal Code', '4-digit code'), ('Province', True, None)),
    ('NG', 'Nigeria', '234', (10, 10), (_P6, 'Postal Code', '6-digit code'), ('State', True, None)),
    ('KE', 'Kenya', '254', (9, 9), (_P5, 'Postal Code', '5-digit code'), ('County (optional)', False, None)),
    ('EG', 'Egypt', '20', (10, 10), (_P5, 'Postal Code', '5-digit code'), ('Governorate (optional)', False, None)),
    ('MU', 'Mauritius', '230', (7, 8), (None, 'Postal Code (optional)', 'optional'), ('District (optional)', False, None)),
    ('MX', 'Mexico', '52', (10, 10), (_P5, 'Postal Code', '5-digit code'), ('State', True, None)),
    ('BR', 'Brazil', '55', (10, 11), (r'\d{5}-?\d{3}', 'CEP', 'e.g. 01310-100'), ('State', True, None)),
]

# The rest of the world: country name + dial code. Rule = postal code optional, state / region optional, phone 6 to 15 digits
# (10 digits for the +1 countries). Countries under trade sanctions (Iran, Syria, Cuba, North Korea) are left out on purpose.
_OTHER = [
    ('AF', 'Afghanistan', '93'), ('AL', 'Albania', '355'), ('DZ', 'Algeria', '213'), ('AD', 'Andorra', '376'), ('AO', 'Angola', '244'),
    ('AR', 'Argentina', '54'), ('AM', 'Armenia', '374'), ('AZ', 'Azerbaijan', '994'), ('BS', 'Bahamas', '1'), ('BB', 'Barbados', '1'),
    ('BY', 'Belarus', '375'), ('BZ', 'Belize', '501'), ('BJ', 'Benin', '229'), ('BT', 'Bhutan', '975'), ('BO', 'Bolivia', '591'),
    ('BA', 'Bosnia and Herzegovina', '387'), ('BW', 'Botswana', '267'), ('BN', 'Brunei', '673'), ('BG', 'Bulgaria', '359'),
    ('BF', 'Burkina Faso', '226'), ('BI', 'Burundi', '257'), ('KH', 'Cambodia', '855'), ('CM', 'Cameroon', '237'),
    ('CV', 'Cape Verde', '238'), ('CF', 'Central African Republic', '236'), ('TD', 'Chad', '235'), ('CL', 'Chile', '56'),
    ('CO', 'Colombia', '57'), ('CR', 'Costa Rica', '506'), ('HR', 'Croatia', '385'), ('CY', 'Cyprus', '357'), ('CZ', 'Czechia', '420'),
    ('CD', 'DR Congo', '243'), ('CG', 'Republic of the Congo', '242'), ('DJ', 'Djibouti', '253'), ('DO', 'Dominican Republic', '1'),
    ('EC', 'Ecuador', '593'), ('SV', 'El Salvador', '503'), ('EE', 'Estonia', '372'), ('ET', 'Ethiopia', '251'), ('FJ', 'Fiji', '679'),
    ('GA', 'Gabon', '241'), ('GM', 'Gambia', '220'), ('GE', 'Georgia', '995'), ('GH', 'Ghana', '233'), ('GR', 'Greece', '30'),
    ('GT', 'Guatemala', '502'), ('GN', 'Guinea', '224'), ('GY', 'Guyana', '592'), ('HT', 'Haiti', '509'), ('HN', 'Honduras', '504'),
    ('HU', 'Hungary', '36'), ('IS', 'Iceland', '354'), ('IQ', 'Iraq', '964'), ('JM', 'Jamaica', '1'), ('JO', 'Jordan', '962'),
    ('KZ', 'Kazakhstan', '7'), ('KG', 'Kyrgyzstan', '996'), ('LA', 'Laos', '856'), ('LV', 'Latvia', '371'), ('LB', 'Lebanon', '961'),
    ('LS', 'Lesotho', '266'), ('LR', 'Liberia', '231'), ('LY', 'Libya', '218'), ('LI', 'Liechtenstein', '423'), ('LT', 'Lithuania', '370'),
    ('LU', 'Luxembourg', '352'), ('MO', 'Macau', '853'), ('MG', 'Madagascar', '261'), ('MW', 'Malawi', '265'), ('MV', 'Maldives', '960'),
    ('ML', 'Mali', '223'), ('MT', 'Malta', '356'), ('MR', 'Mauritania', '222'), ('MD', 'Moldova', '373'), ('MC', 'Monaco', '377'),
    ('MN', 'Mongolia', '976'), ('ME', 'Montenegro', '382'), ('MA', 'Morocco', '212'), ('MZ', 'Mozambique', '258'), ('MM', 'Myanmar', '95'),
    ('NA', 'Namibia', '264'), ('NI', 'Nicaragua', '505'), ('NE', 'Niger', '227'), ('MK', 'North Macedonia', '389'), ('PA', 'Panama', '507'),
    ('PG', 'Papua New Guinea', '675'), ('PY', 'Paraguay', '595'), ('PE', 'Peru', '51'), ('PS', 'Palestine', '970'), ('RO', 'Romania', '40'),
    ('RW', 'Rwanda', '250'), ('SN', 'Senegal', '221'), ('RS', 'Serbia', '381'), ('SC', 'Seychelles', '248'), ('SL', 'Sierra Leone', '232'),
    ('SK', 'Slovakia', '421'), ('SI', 'Slovenia', '386'), ('SO', 'Somalia', '252'), ('SD', 'Sudan', '249'), ('SR', 'Suriname', '597'),
    ('TW', 'Taiwan', '886'), ('TJ', 'Tajikistan', '992'), ('TZ', 'Tanzania', '255'), ('TL', 'Timor-Leste', '670'), ('TG', 'Togo', '228'),
    ('TT', 'Trinidad and Tobago', '1'), ('TN', 'Tunisia', '216'), ('TM', 'Turkmenistan', '993'), ('UG', 'Uganda', '256'),
    ('UA', 'Ukraine', '380'), ('UY', 'Uruguay', '598'), ('UZ', 'Uzbekistan', '998'), ('VE', 'Venezuela', '58'), ('YE', 'Yemen', '967'),
    ('ZM', 'Zambia', '260'), ('ZW', 'Zimbabwe', '263'),
]
_known = {row[0] for row in _TABLE}
for _code, _name, _dial in _OTHER:
    if _code not in _known:
        _lo, _hi = (10, 10) if _dial == '1' else (6, 15)
        _TABLE.append((_code, _name, _dial, (_lo, _hi), (None, 'Postal Code (optional)', 'optional'),
                       ('State / Region (optional)', False, None)))


# India: first digits of a PIN code -> states / union territories it can belong to (used for a friendly warning, never to block).
INDIA_PIN_REGIONS = {
    '11': ['Delhi'], '12': ['Haryana', 'Delhi'], '13': ['Haryana'], '14': ['Punjab', 'Chandigarh'], '15': ['Punjab'],
    '16': ['Punjab', 'Chandigarh', 'Haryana'], '17': ['Himachal Pradesh'], '18': ['Jammu and Kashmir'],
    '19': ['Jammu and Kashmir', 'Ladakh'],
    '20': ['Uttar Pradesh', 'Delhi'], '21': ['Uttar Pradesh'], '22': ['Uttar Pradesh'], '23': ['Uttar Pradesh'],
    '24': ['Uttarakhand', 'Uttar Pradesh'], '25': ['Uttar Pradesh'], '26': ['Uttar Pradesh', 'Uttarakhand'],
    '27': ['Uttar Pradesh'], '28': ['Uttar Pradesh'],
    '30': ['Rajasthan'], '31': ['Rajasthan'], '32': ['Rajasthan'], '33': ['Rajasthan'], '34': ['Rajasthan'],
    '36': ['Gujarat'], '37': ['Gujarat'], '38': ['Gujarat'], '39': ['Gujarat', 'Dadra and Nagar Haveli and Daman and Diu'],
    '40': ['Maharashtra', 'Goa'], '41': ['Maharashtra'], '42': ['Maharashtra'], '43': ['Maharashtra'], '44': ['Maharashtra'],
    '45': ['Madhya Pradesh'], '46': ['Madhya Pradesh'], '47': ['Madhya Pradesh'], '48': ['Madhya Pradesh'],
    '49': ['Chhattisgarh'],
    '50': ['Telangana'], '51': ['Andhra Pradesh', 'Telangana'], '52': ['Andhra Pradesh'], '53': ['Andhra Pradesh', 'Puducherry'],
    '56': ['Karnataka'], '57': ['Karnataka'], '58': ['Karnataka'], '59': ['Karnataka'],
    '60': ['Tamil Nadu'], '61': ['Tamil Nadu'], '62': ['Tamil Nadu'], '63': ['Tamil Nadu'], '64': ['Tamil Nadu'],
    '67': ['Kerala', 'Puducherry'], '68': ['Kerala', 'Lakshadweep'], '69': ['Kerala'],
    '70': ['West Bengal'], '71': ['West Bengal'], '72': ['West Bengal'], '73': ['West Bengal', 'Sikkim'], '74': ['West Bengal', 'Andaman and Nicobar Islands'],
    '75': ['Odisha'], '76': ['Odisha'], '77': ['Odisha'],
    '78': ['Assam'], '79': ['Arunachal Pradesh', 'Meghalaya', 'Manipur', 'Mizoram', 'Nagaland', 'Tripura', 'Assam'],
    '80': ['Bihar', 'Jharkhand'], '81': ['Bihar', 'Jharkhand'], '82': ['Bihar', 'Jharkhand'], '83': ['Jharkhand'], '84': ['Bihar'], '85': ['Bihar', 'Jharkhand'],
}
INDIA_PIN_REGIONS_3 = {   # three-digit exceptions inside the groups above
    '160': ['Chandigarh', 'Punjab'], '403': ['Goa'], '605': ['Puducherry', 'Tamil Nadu'], '533': ['Andhra Pradesh', 'Puducherry'],
    '673': ['Kerala', 'Puducherry'], '682': ['Kerala', 'Lakshadweep'], '737': ['Sikkim'], '744': ['Andaman and Nicobar Islands'],
    '396': ['Gujarat', 'Dadra and Nagar Haveli and Daman and Diu', 'Maharashtra'], '362': ['Gujarat', 'Dadra and Nagar Haveli and Daman and Diu'],
    '194': ['Ladakh', 'Jammu and Kashmir'], '201': ['Uttar Pradesh', 'Delhi'], '122': ['Haryana', 'Delhi'], '124': ['Haryana', 'Delhi'],
}


def _build_rules():
    rules = {}
    for code, name, dial, (plo, phi), (pre, plabel, phint), (slabel, sreq, slist) in _TABLE:
        numeric = bool(pre) and re.fullmatch(r'(\\d(\{[\d,]+\})?)+', pre) is not None      # digits only, e.g. \d{6}
        pmax = max(int(n) for n in re.findall(r'\d+', pre.replace('\\d', ''))) if numeric else 12
        rules[code] = dict(
            name=name, dial=dial, phone_digits=(plo, phi), phone_hint=(f'{plo}-digit number' if plo == phi else f'{plo} to {phi} digits'),
            postal_re=pre, postal_label=plabel, postal_hint=phint, postal_max=pmax, postal_numeric=numeric,
            state_label=slabel, state_required=sreq, states=slist,
        )
    return rules


COUNTRY_RULES = _build_rules()


def shipping_countries():
    """Countries the shop delivers to: India first, then A to Z.
    Default = India plus high-income countries (list above). To change it, set the environment variable SHIP_TO_COUNTRIES (e.g. "IN" or "IN,US,GB,AE"),
    or the Django setting of the same name."""
    import os
    wanted = getattr(settings, 'SHIP_TO_COUNTRIES', None) or SHIP_TO_COUNTRIES
    env = (os.environ.get('SHIP_TO_COUNTRIES') or '').strip()
    if env:
        wanted = [c.strip().upper() for c in env.split(',') if c.strip()]
    if not wanted or 'ALL' in [str(w).upper() for w in wanted]:
        wanted = list(COUNTRY_RULES)
    ok = [c for c in wanted if c in COUNTRY_RULES]
    if not ok:
        ok = [DEFAULT_COUNTRY]
    return sorted(ok, key=lambda c: (c != DEFAULT_COUNTRY, COUNTRY_RULES[c]['name']))


def dial_options():
    """[(iso, 'India (+91)'), ...] for the phone country drop-down: India first, then A to Z."""
    rows = sorted(((c, r['name'], r['dial']) for c, r in COUNTRY_RULES.items()), key=lambda x: (x[0] != 'IN', x[1]))
    return [(c, f'{n} (+{d})') for c, n, d in rows]


def checkout_config():
    """What the checkout page's JavaScript needs: delivery countries, each country's rules, phone rules and the India PIN map."""
    countries = shipping_countries()
    rules = {}
    for code in countries:
        r = COUNTRY_RULES[code]
        rules[code] = {
            'name': r['name'], 'dial': r['dial'], 'stateLabel': r['state_label'], 'stateRequired': r['state_required'],
            'states': r['states'], 'postalLabel': r['postal_label'], 'postalRe': r['postal_re'],
            'postalHint': r['postal_hint'], 'postalMax': r['postal_max'], 'postalNumeric': r['postal_numeric'],
        }
    phones = {c: {'dial': r['dial'], 'min': r['phone_digits'][0], 'max': r['phone_digits'][1], 'hint': r['phone_hint'], 'name': r['name']}
              for c, r in COUNTRY_RULES.items()}
    pin = {'two': INDIA_PIN_REGIONS, 'three': INDIA_PIN_REGIONS_3}
    return countries, rules, phones, pin


def india_pin_note(pin, state):
    """A friendly warning (or '') when an Indian PIN code does not usually belong to the chosen state."""
    pin = re.sub(r'\D', '', pin or '')
    if len(pin) != 6 or not state:
        return ''
    allowed = INDIA_PIN_REGIONS_3.get(pin[:3]) or INDIA_PIN_REGIONS.get(pin[:2])
    if allowed and state not in allowed:
        return f"PIN {pin} usually belongs to {' / '.join(allowed)}, but you chose {state}. Please double-check."
    return ''


def clean_phone(phone_country, phone):
    """Check a phone number against the chosen phone country. Returns (stored_number, error)."""
    code = (phone_country or DEFAULT_COUNTRY).strip().upper()
    r = COUNTRY_RULES.get(code)
    if r is None:
        return None, 'Please choose the country code for your phone number.'
    digits = re.sub(r'\D', '', phone or '')
    lo, hi = r['phone_digits']
    if code == 'IN':
        if len(digits) == 12 and digits.startswith('91'):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith('0'):
            digits = digits[1:]
        if not re.fullmatch(r'[6-9]\d{9}', digits):
            return None, 'Please enter a valid 10-digit Indian mobile number (it starts with 6, 7, 8 or 9).'
        return digits, None
    if digits.startswith(r['dial']) and len(digits) > hi:
        digits = digits[len(r['dial']):]
    digits = digits.lstrip('0')
    if not lo <= len(digits) <= hi:
        return None, f"Please enter a valid phone number for {r['name']} ({r['phone_hint']}). We add +{r['dial']} for you."
    if len(set(digits)) <= 1:
        return None, 'Please enter a genuine phone number.'
    return f"+{r['dial']}{digits}", None


def clean_address(country, state, postal, phone, phone_country=None):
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
    elif r['states'] and state and state not in r['states']:
        return None, f"Please choose a valid {r['state_label'].lower().replace(' (optional)', '')} from the list."
    if len(state) > 60:
        return None, 'Please shorten the state / region.'

    postal = ' '.join((postal or '').upper().split())
    if r['postal_re'] is None:
        if len(postal) > 12:
            return None, 'Please shorten the postal code.'
    else:
        compact = postal.replace(' ', '') if r['postal_numeric'] else postal
        if not re.fullmatch(r['postal_re'], compact):
            return None, f"Please enter a valid {r['postal_label'].replace(' (optional)', '')} for {r['name']} ({r['postal_hint']})."
        postal = compact
        if code == 'GB':
            postal = postal.replace(' ', ''); postal = postal[:-3] + ' ' + postal[-3:]
        elif code == 'CA':
            postal = postal.replace(' ', ''); postal = postal[:3] + ' ' + postal[3:]

    mobile, err = clean_phone(phone_country or code, phone)
    if err:
        return None, err
    return {'country_code': code, 'country': r['name'], 'state': state, 'postal_code': postal, 'mobile_number': mobile}, None


# ---------------------------------------------------------------------------
# International shipping fee (India is always free)
# ---------------------------------------------------------------------------
INTL_FREE_ABOVE_USD = 75          # goods total (after discounts) at or above this ships free
INTL_FEE_NEAR_USD = 12            # Gulf, Asia-Pacific and Israel
INTL_FEE_FAR_USD = 15             # USA, Canada, Europe, UK, Australia, New Zealand ...
INTL_NEAR = ['AE', 'SA', 'QA', 'KW', 'OM', 'BH', 'SG', 'HK', 'MO', 'JP', 'KR', 'TW', 'BN', 'IL']


def usd_to_inr():
    """Rupees per US dollar used for the free-shipping limit and the fee (Vercel variable USD_TO_INR, default 85)."""
    import os
    from decimal import Decimal
    try:
        v = Decimal(str(os.environ.get('USD_TO_INR') or getattr(settings, 'USD_TO_INR', 85)))
        return v if v > 0 else Decimal(85)
    except Exception:
        return Decimal(85)


def shipping_fee(country_code, goods_total):
    """Shipping fee in rupees for an order whose goods total (after discounts, before shipping) is goods_total."""
    from decimal import Decimal
    code = (country_code or DEFAULT_COUNTRY).upper()
    if code == DEFAULT_COUNTRY:
        return Decimal('0.00')
    rate = usd_to_inr()
    if Decimal(goods_total) >= INTL_FREE_ABOVE_USD * rate:
        return Decimal('0.00')
    usd = INTL_FEE_NEAR_USD if code in INTL_NEAR else INTL_FEE_FAR_USD
    return (usd * rate).quantize(Decimal('1')).quantize(Decimal('0.01'))


def shipping_config():
    """Numbers the checkout page's JavaScript needs to show the fee while the customer picks a country."""
    rate = usd_to_inr()
    return {
        'freeAbove': float(INTL_FREE_ABOVE_USD * rate), 'near': INTL_NEAR,
        'feeNear': float((INTL_FEE_NEAR_USD * rate).quantize(__import__('decimal').Decimal('1'))),
        'feeFar': float((INTL_FEE_FAR_USD * rate).quantize(__import__('decimal').Decimal('1'))),
    }
