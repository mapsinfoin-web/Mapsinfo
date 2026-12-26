import re
import uuid
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import F
from django.utils import timezone
from django.utils.text import slugify
from store.storages import video_storage


class Category(models.Model):
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='subcategories',
        help_text="Optional parent category. For example, select 'Earrings' to create a sub-category / style like 'Jhumke', 'Studs', 'Drops'."
    )
    keywords = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text="Optional keywords (comma-separated) for automatically tagging matching products (e.g. 'jhumk, jhumka, jhumki')."
    )
    order = models.PositiveIntegerField(default=0, help_text="Display order in filters")

    class Meta:
        verbose_name_plural = 'Categories'
        ordering = ['order', 'name']

    def __str__(self):
        if self.parent:
            return f"{self.parent.name} → {self.name}"
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete('store_nav_categories')

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from django.core.cache import cache
        cache.delete('store_nav_categories')
        return result


class Product(models.Model):
    category = models.ForeignKey(Category, related_name='products', on_delete=models.PROTECT)
    sub_categories = models.ManyToManyField(
        Category,
        blank=True,
        related_name='tagged_products',
        verbose_name='Sub-categories / Filter Styles',
        help_text="Assign this product to specific filter sub-categories / styles (e.g. Jhumke, Studs, Halos). Also auto-matches based on keywords in title."
    )
    title = models.CharField(max_length=255)
    sku = models.CharField(max_length=50, unique=True, blank=True, null=True, help_text="Unique Product ID")
    brand = models.CharField(max_length=120, blank=True, default='MAPSCART', help_text="Brand name")
    product_type = models.CharField(max_length=120, blank=True, default='', help_text="Product Type (e.g. Necklace, Earrings, Bracelet, Ring, Jewellery Set)")
    description = models.TextField(blank=True)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True,
                              help_text="Original Retail Price (crossed out)")
    price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Current Sale Price")
    image = models.ImageField(
        upload_to='images/',
        max_length=255,
        blank=True,
        null=True,
        help_text="1st Image (Main): Upload the closest, clearest jewellery close-up. Upload the model-wearing photo as the 2nd image in Gallery."
    )
    video = models.FileField(
        storage=video_storage,
        upload_to='videos/',
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Product Video Clip",
        help_text="Optional short video clip (stored in 2nd Cloudinary storage: xcqh7rih)."
    )

    # Single source of truth for availability. "In stock" is computed from this number.
    stock = models.PositiveIntegerField(default=10, help_text="Units available. 0 = Out of Stock")

    # Jewellery Specifications
    weight_grams = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        help_text="Weight in grams (e.g. 12.50). Leave blank for smart category default."
    )
    weight_hint = models.CharField(
        max_length=120, blank=True, default='',
        verbose_name='Gross Weight Subtitle',
        help_text="Optional custom subtitle under Gross Weight (default: 'Lightweight & comfort fit')."
    )
    dimensions = models.CharField(
        max_length=150, blank=True, default='',
        help_text="Dimensions string (e.g. 'Length: 5.2 cm | Width: 2.1 cm' or 'Drop: 45 cm (Adjustable)')."
    )
    dimensions_hint = models.CharField(
        max_length=120, blank=True, default='',
        verbose_name='Dimensions Subtitle',
        help_text="Optional custom subtitle under Dimensions (default: 'Approximate, may vary slightly' when a size is entered, otherwise 'Message us on WhatsApp for exact size')."
    )
    closure_type = models.CharField(
        max_length=100, blank=True, default='',
        help_text="Fastening type (e.g. 'Push-back stud', 'Lobster clasp', 'Adjustable cord / Dori', 'Openable cuff')."
    )
    closure_hint = models.CharField(
        max_length=120, blank=True, default='',
        verbose_name='Lock / Closure Subtitle',
        help_text="Optional custom subtitle under Lock / Closure (default: 'Secure hold')."
    )
    finish_plating = models.CharField(
        max_length=120, blank=True, default='',
        verbose_name='Finish & Plating',
        help_text="Custom Finish & Plating value (default: 'Anti-Tarnish Plating')."
    )
    finish_hint = models.CharField(
        max_length=120, blank=True, default='',
        verbose_name='Finish & Plating Subtitle',
        help_text="Optional custom subtitle under Finish & Plating (default: 'Lead & nickel-free alloy')."
    )
    pair_with = models.ManyToManyField(
        'self', blank=True, symmetrical=False, related_name='paired_by',
        help_text="Optional 1-2 curated matching pieces to feature in 'Complete The Look' on the PDP."
    )

    # Faceted Discovery Attributes (Occasion & Metal/Finish)
    OCCASION_CHOICES = [
        ('wedding-bridal', 'Wedding & Bridal'),
        ('daily-office', 'Daily Office Wear'),
        ('cocktail-party', 'Cocktail & Party'),
        ('haldi-mehendi', 'Haldi & Mehendi'),
    ]
    METAL_FINISH_CHOICES = [
        ('anti-tarnish-gold', 'Anti-Tarnish Gold'),
        ('crystal-zircon', 'Sparkling Crystal / Zircon'),
        ('oxidised-silver', 'Oxidised Silver'),
    ]
    occasions = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text="Comma-separated occasions (e.g. wedding-bridal, daily-office, cocktail-party, haldi-mehendi). Leave empty for smart auto-matching."
    )
    metal_finish = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='Metal / Finish',
        help_text="Comma-separated finishes (e.g. anti-tarnish-gold, crystal-zircon, oxidised-silver). Leave empty for smart auto-matching."
    )

    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True, help_text="Uncheck to hide this product from the store.")
    is_trending = models.BooleanField(
        default=False,
        verbose_name='Trending Item',
        help_text="Tick to feature this product in the 'Trending Items' carousel on the Homepage."
    )
    show_preview_video = models.BooleanField(
        default=False,
        verbose_name='Show Preview Video',
        help_text="Tick to show this product's video clip as a live preview on product cards on the home screen."
    )

    # Single-Product Admin Offer Selector (Offers 1-4)
    PRODUCT_OFFER_CHOICES = [
        ('NONE', 'No Special Product Offer'),
        ('BOGO', 'Offer 1: Buy 1 Get 1 Free (BOGO)'),
        ('SECOND_10_OFF', 'Offer 2: Buy 1 Get 10% Off on the Second Item'),
        ('BUY_2_10_OFF', 'Offer 3: Buy 2 Get 10% Off (Total of Both)'),
        ('CROSS_10_OFF', 'Offer 4: Cross-Product Purchase Offer (Buy X, Get Y — 10% Off Both)'),
    ]
    offer_type = models.CharField(
        max_length=20,
        choices=PRODUCT_OFFER_CHOICES,
        default='NONE',
        verbose_name='Product Offer',
        help_text='Choose which one offer applies to this product.'
    )
    offer_partner_product = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='partner_offer_products',
        verbose_name='Partner Product Y (for Offer 4 or optional BOGO)',
        help_text='Required for Offer 4 (Product Y): customer gets 10% off BOTH when both are in cart. Optional for Offer 1 (leave blank for same-product BOGO).'
    )

    def clean(self):
        super().clean()
        if self.offer_type == 'CROSS_10_OFF':
            if not self.offer_partner_product_id:
                raise ValidationError({
                    'offer_partner_product': 'Please select Partner Product Y for Offer 4 (Cross-Product Purchase Offer).'
                })
            if self.pk and self.offer_partner_product_id == self.pk:
                raise ValidationError({
                    'offer_partner_product': 'Partner Product Y must be a different product from this one.'
                })

    @property
    def product_offer_badge(self):
        if self.offer_type == 'BOGO':
            if self.offer_partner_product_id:
                return f"Buy 1 Get {self.offer_partner_product.title} FREE"
            return "Buy 1 Get 1 FREE"
        if self.offer_type == 'SECOND_10_OFF':
            return "Buy 1 Get 10% Off on 2nd Item"
        if self.offer_type == 'BUY_2_10_OFF':
            return "Buy 2 Get 10% Off"
        if self.offer_type == 'CROSS_10_OFF' and self.offer_partner_product_id:
            return f"Buy with {self.offer_partner_product.title} & Get 10% Off Both"
        return ""

    # ADD THE META CLASS HERE:
    class Meta:
        ordering = ['-created']
        indexes = [
            models.Index(fields=['is_active', '-created'], name='prod_active_created_idx'),
            models.Index(fields=['is_active', 'is_trending'], name='prod_active_trending_idx'),
        ]

    # Show a "Only X left" warning when stock is at or below this number
    LOW_STOCK_THRESHOLD = 5

    @property
    def in_stock(self):
        return self.stock > 0

    @property
    def is_low_stock(self):
        return 0 < self.stock <= self.LOW_STOCK_THRESHOLD

    @property
    def discount_percent(self):
        """Returns the percentage discount if mrp > price, rounded to whole number (e.g. 20)."""
        if self.mrp and self.mrp > self.price and self.mrp > 0:
            return round(((self.mrp - self.price) / self.mrp) * 100)
        return 0

    @property
    def discount_amount(self):
        """Returns the amount saved in rupees."""
        if self.mrp and self.mrp > self.price:
            return self.mrp - self.price
        return 0

    @property
    def secondary_image(self):
        """Returns a general gallery image (not tied to another colour variant) for card hover preview, if available."""
        if hasattr(self, '_prefetched_objects_cache') and 'gallery_images' in self._prefetched_objects_cache:
            for g in self.gallery_images.all():
                if g.color_id is None and g.image and (not self.image or g.image.name != self.image.name):
                    return g.image
        else:
            try:
                g = self.gallery_images.filter(color__isnull=True, image__isnull=False).exclude(image='').first()
                if g and g.image and (not self.image or g.image.name != self.image.name):
                    return g.image
            except Exception:
                pass
        return None

    @property
    def video_url(self):
        """Returns the safe URL of this product's video clip, if any, or empty string."""
        if self.video:
            try:
                return self.video.url
            except Exception:
                return ''
        return ''

    @property
    def preview_video_urls(self):
        """Ordered list of video URLs ticked for live preview on product cards (base product + colour variants)."""
        urls = []
        if self.show_preview_video and self.video_url:
            urls.append(self.video_url)
        try:
            colors = sorted(self.colors.all(), key=lambda c: (c.order, c.id))
            for c in colors:
                v_url = c.video_url
                if c.show_preview_video and v_url and v_url not in urls:
                    urls.append(v_url)
            # If product-level Show Preview Video is ticked with no base video and no
            # per-variant toggle ticked, fall back to the product's colour variant videos.
            if self.show_preview_video and not urls:
                for c in colors:
                    v_url = c.video_url
                    if v_url and v_url not in urls:
                        urls.append(v_url)
        except Exception:
            pass
        return urls

    @property
    def preview_videos_json(self):
        import json
        return json.dumps(self.preview_video_urls)

    @property
    def video_thumbnail_url(self):
        """
        Returns a thumbnail image URL for the video clip.
        If hosted on Cloudinary, generates an auto-extracted video frame thumbnail.
        Falls back to the product's primary image if available.
        """
        if self.video:
            try:
                v_url = self.video.url
                if 'res.cloudinary.com' in v_url:
                    base_url = re.sub(r'\.(mp4|webm|mov|mkv|ogv)$', '', v_url, flags=re.IGNORECASE)
                    if '/video/upload/' in base_url:
                        return base_url.replace('/video/upload/', '/video/upload/so_auto,w_250,h_250,c_fill/') + '.jpg'
                    return base_url + '.jpg'
                elif self.image:
                    return self.image.url
            except Exception:
                pass
        if self.image:
            return self.image.url
        return ''

    @property
    def available_colors(self):
        """Returns active colors for this product if defined, otherwise empty list."""
        if hasattr(self, '_prefetched_objects_cache') and 'colors' in self._prefetched_objects_cache:
            colors = [c for c in self.colors.all() if c.is_available]
            return sorted(colors, key=lambda c: (c.order, c.id))
        try:
            return list(self.colors.filter(is_available=True).order_by('order', 'id'))
        except Exception:
            return []

    @property
    def all_colors(self):
        """Returns ALL colour variants (in-stock and out-of-stock) so they always
        appear in the colour picker — OOS ones are shown with a strikethrough badge."""
        if hasattr(self, '_prefetched_objects_cache') and 'colors' in self._prefetched_objects_cache:
            return sorted(self.colors.all(), key=lambda c: (c.order, c.id))
        try:
            return list(self.colors.order_by('order', 'id'))
        except Exception:
            return []

    @property
    def has_variants(self):
        """Returns True if this product has at least one colour variant."""
        if hasattr(self, '_prefetched_objects_cache') and 'colors' in self._prefetched_objects_cache:
            return len(self.colors.all()) > 0
        return self.colors.exists()

    @property
    def min_variant_price(self):
        """Returns lowest effective selling price across all available variants (or default product price)."""
        avail = self.available_colors
        if avail:
            return min(c.effective_price for c in avail)
        return self.price

    @property
    def max_variant_price(self):
        """Returns highest effective selling price across all available variants (or default product price)."""
        avail = self.available_colors
        if avail:
            return max(c.effective_price for c in avail)
        return self.price

    @property
    def packaging_text(self):
        """Returns custom packaging text: velvet jewellery box for earrings, velvet jewellery pouch for necklaces & others."""
        cat_slug = (self.category.slug.lower() if self.category and self.category.slug else '')
        title_lower = (self.title.lower() if self.title else '')
        if 'earring' in cat_slug or 'earring' in title_lower:
            return 'Includes velvet jewellery box'
        return 'Includes velvet jewellery pouch'

    @property
    def display_weight(self):
        """Returns formatted weight string, or lightweight/comfort label if not yet set in DB."""
        if self.weight_grams:
            val = f"{self.weight_grams:.1f}".rstrip('0').rstrip('.')
            return f"{val}g"
        cat_slug = (self.category.slug.lower() if self.category and self.category.slug else '')
        title_lower = (self.title.lower() if self.title else '')
        if 'earring' in cat_slug or 'earring' in title_lower:
            if 'stud' in cat_slug or 'stud' in title_lower:
                return "Featherlight"
            return "Lightweight"
        if 'necklace' in cat_slug or 'set' in title_lower or 'choker' in title_lower:
            return "Comfort Fit"
        if 'ring' in cat_slug:
            return "Featherlight"
        if 'bracelet' in cat_slug:
            return "Lightweight"
        return "Lightweight"

    @property
    def display_dimensions(self):
        """The size typed into the Dimensions box in admin, or a plain note when none was entered.

        We never guess a size: a made-up number could mislead a buyer.
        """
        if self.dimensions:
            return self.dimensions
        return "Size on request"

    @property
    def display_closure(self):
        """Returns closure type, or standard closure based on category."""
        if self.closure_type:
            return self.closure_type
        cat_slug = (self.category.slug.lower() if self.category and self.category.slug else '')
        title_lower = (self.title.lower() if self.title else '')
        if 'earring' in cat_slug or 'earring' in title_lower:
            if 'stud' in title_lower:
                return "Comfort Push-Back Post"
            return "Secure Push-Back Clasp"
        if 'necklace' in cat_slug or 'set' in title_lower or 'choker' in title_lower:
            return "Adjustable Silk Thread Dori & Clasp"
        if 'ring' in cat_slug:
            return "Smooth Comfort Fit Band"
        if 'bracelet' in cat_slug:
            return "Secure Box Clasp with Safety Latch"
        return "Secure Handcrafted Fastening"

    @property
    def has_stock(self):
        """Variant-aware availability: any in-stock colour, or base stock when there are no colours."""
        variants = self.available_colors
        if variants:
            return any(c.in_stock for c in variants)
        return self.stock > 0

    @property
    def is_on_sale(self):
        """True if the base price or any available colour is discounted below its MRP."""
        if self.mrp and self.mrp > self.price:
            return True
        return any(c.discount_percent > 0 for c in self.available_colors)

    @property
    def color_tags(self):
        """Colour slugs (see catalog.color_slug) a shopper can filter this product by.

        Built from in-stock colour variants; if every variant is sold out, all available
        variants are used so the product still shows (as sold out) under its colours.
        Products without variants fall back to colour words in the title.
        """
        if hasattr(self, '_cached_color_tags'):
            return self._cached_color_tags
        from store.catalog import color_slug
        variants = self.available_colors
        tags = set()
        if variants:
            in_stock = [c for c in variants if c.in_stock] or variants
            for c in in_stock:
                s = color_slug(c.name)
                if s:
                    tags.add(s)
        else:
            palette = ['blue', 'pink', 'green', 'purple', 'crystal', 'white', 'yellow', 'gold', 'black', 'multicolour', 'ruby', 'silver']
            t = (self.title or '').lower()
            for p in palette:
                if re.search(r'\b' + p + r'\b', t):
                    tags.add(p)
        self._cached_color_tags = sorted(tags)
        return self._cached_color_tags

    @property
    def color_tags_str(self):
        """Space-separated list for data-colors attribute (slugs never contain spaces)."""
        return " ".join(self.color_tags)

    @property
    def color_images_json(self):
        """JSON mapping of color slug -> image url for instant frontend image switching."""
        if hasattr(self, '_cached_color_images_json'):
            return self._cached_color_images_json
        import json
        from store.catalog import color_slug
        cmap = {}
        for c in self.available_colors:
            s = color_slug(c.name)
            if s and c.image and s not in cmap:
                cmap[s] = c.image.url
        default_img = self.image.url if self.image else ''
        for tag in self.color_tags:
            if tag not in cmap and default_img:
                cmap[tag] = default_img
        self._cached_color_images_json = json.dumps(cmap)
        return self._cached_color_images_json

    @property
    def color_names_json(self):
        """JSON mapping of color slug -> real variant name, used to build ?color= product links."""
        import json
        from store.catalog import color_slug
        names = {}
        for c in self.available_colors:
            s = color_slug(c.name)
            if s and s not in names:
                names[s] = c.name.strip()
        return json.dumps(names)

    @property
    def filter_price(self):
        """Lowest purchasable price, used for price sorting on listing pages."""
        from store.catalog import product_prices
        return product_prices(self)[0]

    @property
    def price_bucket_str(self):
        """Space-separated price bucket keys for the data-price-buckets attribute."""
        from store.catalog import price_bucket_keys
        return " ".join(price_bucket_keys(self))

    @property
    def is_new_arrival(self):
        from store.catalog import product_is_new
        return product_is_new(self)

    @property
    def style_tags(self):
        """Returns list of subcategory / style slugs for this product (explicit assignment first, safe keyword fallback only when uncategorized)."""
        if hasattr(self, '_cached_style_tags'):
            return self._cached_style_tags
        tags = set()
        explicit_sub_tags = set()
        # 0. Direct category slug itself (crucial when product.category is a subcategory)
        if self.category and self.category.slug:
            cat_slug = self.category.slug.lower()
            tags.add(cat_slug)
            if self.category.parent_id is not None:
                explicit_sub_tags.add(cat_slug)
        # 1. Explicit M2M subcategories
        # Only styles that belong to THIS product's main category count (a stud ticked with a bracelet style is ignored).
        root_slug = ''
        if self.category:
            root = self.category.parent if self.category.parent_id else self.category
            root_slug = (root.slug or '').lower()
        try:
            for sc in self.sub_categories.all():
                sc_slug = sc.slug.lower()
                sc_root = (sc.parent.slug.lower() if sc.parent_id else sc_slug)
                if root_slug and sc_root != root_slug:
                    continue
                tags.add(sc_slug)
                explicit_sub_tags.add(sc_slug)
        except Exception:
            pass
        # 2. Keyword fallback ONLY when the product has no explicit subcategory assigned,
        # ignoring generic parent/occasion words that would misclassify sibling styles.
        if not explicit_sub_tags and self.category:
            generic_keywords = {
                'necklace', 'necklaces', 'earring', 'earrings', 'bracelet', 'bracelets',
                'ring', 'rings', 'set', 'sets', 'party', 'party wear', 'daily wear',
                'wedding', 'celebration', 'crystal', 'silver', 'gold', 'pearl',
            }
            title_lower = (self.title or '').lower()
            target_cat = self.category.parent if self.category.parent_id else self.category
            subcats = getattr(target_cat, '_cached_subcategories', None)
            if subcats is None:
                if hasattr(target_cat, '_prefetched_objects_cache') and 'subcategories' in target_cat._prefetched_objects_cache:
                    subcats = list(target_cat.subcategories.all())
                else:
                    try:
                        subcats = list(target_cat.subcategories.all())
                    except Exception:
                        subcats = []
                target_cat._cached_subcategories = subcats
            for sc in subcats:
                if sc.slug.lower() in tags:
                    continue
                kws = [k.strip().lower() for k in (sc.keywords or sc.name).split(',') if k.strip()]
                for kw in kws:
                    if kw in generic_keywords:
                        continue
                    if re.search(r'\b' + re.escape(kw) + r'\b', title_lower):
                        tags.add(sc.slug.lower())
                        break
        self._cached_style_tags = sorted(list(tags))
        return self._cached_style_tags

    @property
    def style_tags_str(self):
        """Space-separated list for data-styles attribute."""
        return " ".join(self.style_tags)

    @property
    def occasion_tags(self):
        """Returns normalized occasion slugs for faceted filtering (explicit DB field or smart auto-match)."""
        if hasattr(self, '_cached_occasion_tags'):
            return self._cached_occasion_tags
        tags = set()
        if self.occasions:
            for item in self.occasions.split(','):
                s = item.strip().lower()
                if s:
                    tags.add(s)
        if not tags:
            title_l = (self.title or '').lower()
            desc_l = (self.description or '').lower()
            cat_slug = (self.category.slug.lower() if self.category and self.category.slug else '')
            styles = set(self.style_tags)
            colors = set(self.color_tags)
            price_val = float(self.price or 0)

            def has_word(text, words):
                return any(re.search(r'\b' + re.escape(w), text) for w in words)

            # 1. Wedding & Bridal
            if (
                has_word(title_l, ['bridal', 'wedding', 'choker', 'tikka', 'set', 'kundan', 'jhumk', 'chandbali', 'maharani', 'luna', 'aurora', 'starlight', 'mehrunissa'])
                or cat_slug in ('necklaces', 'chokers-sets', 'chokers-sets-1')
                or bool(styles & {'chokers-sets', 'chokers-sets-1', 'jhumke', 'chandbali'})
                or price_val >= 900
            ):
                tags.add('wedding-bridal')

            # 2. Daily Office Wear (featherlight studs, minimal line/solitaire pieces, everyday essentials; excludes heavy bridal/sets)
            is_heavy_bridal = has_word(title_l, ['bridal', 'choker', 'tikka', 'set']) or price_val >= 800
            if not is_heavy_bridal and (
                has_word(title_l, ['stud', 'solitaire', 'pearl', 'trinity', 'minimal', 'daily', 'office', 'pendant', 'line', 'pyramid', 'bracelet'])
                or cat_slug in ('rings', 'bracelets')
                or bool(styles & {'studs', 'pendants', 'solitaire-rings', 'adjustable-rings', 'tennis-bracelets', 'charm-bracelets', 'layered-necklaces'})
                or price_val <= 300
            ):
                tags.add('daily-office')

            # 3. Cocktail & Party
            if (
                has_word(title_l, ['crystal', 'baguette', 'halo', 'tiara', 'serenity', 'starlight', 'aurora', 'luminesc', 'pyramid', 'crown', 'elysian', 'talisman', 'statement', 'cocktail', 'party', 'drop', 'diamond', 'zircon'])
                or bool(styles & {'halos', 'drops', 'drop-necklace', 'statement-rings', 'tennis-bracelets'})
                or bool(colors & {'blue', 'pink', 'purple', 'black', 'ruby'})
            ):
                tags.add('cocktail-party')

            # 4. Haldi & Mehendi
            if (
                has_word(title_l, ['yellow', 'gold', 'haldi', 'mehendi', 'green', 'emerald', 'verdant', 'floral', 'bloom', 'multicolour', 'jhumk', 'chandbali', 'lattice', 'mehrunissa'])
                or bool(styles & {'jhumke', 'chandbali', 'bangles-cuffs'})
                or bool(colors & {'yellow', 'gold', 'green', 'multicolour'})
                or has_word(desc_l, ['haldi', 'mehendi'])
            ):
                tags.add('haldi-mehendi')

            # Ensure every product appears in at least one occasion
            if not tags:
                tags.add('daily-office')

        self._cached_occasion_tags = sorted(list(tags))
        return self._cached_occasion_tags

    @property
    def occasion_tags_str(self):
        """Space-separated list for data-occasions attribute."""
        return " ".join(self.occasion_tags)

    @property
    def metal_finish_tags(self):
        """Returns normalized metal/finish slugs for faceted filtering (explicit DB field or smart auto-match)."""
        if hasattr(self, '_cached_metal_finish_tags'):
            return self._cached_metal_finish_tags
        tags = set()
        if self.metal_finish:
            for item in self.metal_finish.split(','):
                s = item.strip().lower()
                if s:
                    tags.add(s)
        if not tags:
            title_l = (self.title or '').lower()
            desc_l = (self.description or '').lower()
            cat_slug = (self.category.slug.lower() if self.category and self.category.slug else '')
            styles = set(self.style_tags)
            colors = set(self.color_tags)

            def has_word(text, words):
                return any(re.search(r'\b' + re.escape(w), text) for w in words)

            # 1. Sparkling Crystal / Zircon
            if (
                has_word(title_l, ['crystal', 'zircon', 'solitaire', 'baguette', 'halo', 'tiara', 'radiant', 'diamond', 'sparkl', 'starlight', 'aurora', 'serenity', 'luminesc', 'crown', 'elysian', 'pyramid', 'symphony'])
                or bool(styles & {'halos', 'solitaire-rings', 'tennis-bracelets'})
                or 'crystal' in colors
            ):
                tags.add('crystal-zircon')

            # 2. Oxidised Silver
            if (
                has_word(title_l, ['oxidised', 'oxidized', 'silver', 'boho', 'antique', 'tribal', 'black', 'mehrunissa', 'talisman', 'jhumk', 'chandbali'])
                or has_word(desc_l, ['oxidised', 'oxidized'])
                or bool(styles & {'jhumke', 'chandbali', 'bangles-cuffs'})
                or bool(colors & {'silver', 'black'})
            ):
                tags.add('oxidised-silver')

            # 3. Anti-Tarnish Gold
            if (
                has_word(title_l, ['gold', 'anti-tarnish', 'kundan', 'pearl', 'bridal', 'choker', 'bloom', 'set', 'royal', 'yellow', 'lattice', 'trinity', 'drop'])
                or cat_slug in ('necklaces', 'chokers-sets', 'chokers-sets-1', 'drop-necklace', 'bracelets', 'rings')
                or bool(colors & {'gold', 'yellow', 'multicolour'})
                or not tags
            ):
                tags.add('anti-tarnish-gold')

        self._cached_metal_finish_tags = sorted(list(tags))
        return self._cached_metal_finish_tags

    @property
    def metal_finish_tags_str(self):
        """Space-separated list for data-finishes attribute."""
        return " ".join(self.metal_finish_tags)

    @property
    def primary_subcategory(self):
        """Returns the primary subcategory for display badges and chips."""
        if hasattr(self, '_prefetched_objects_cache') and 'sub_categories' in self._prefetched_objects_cache:
            subs = list(self.sub_categories.all())
            if subs:
                return subs[0]
        else:
            try:
                sub = self.sub_categories.first()
                if sub:
                    return sub
            except Exception:
                pass
        if self.category and self.category.parent:
            return self.category
        return None

    @property
    def approved_reviews(self):
        return self.reviews.filter(is_approved=True)

    @property
    def average_rating(self):
        if hasattr(self, '_cached_average_rating'):
            return self._cached_average_rating
        reviews = self.approved_reviews
        if not reviews.exists():
            return None
        from django.db.models import Avg
        avg = reviews.aggregate(Avg('rating'))['rating__avg']
        return round(float(avg), 1) if avg else None

    @property
    def review_count(self):
        if hasattr(self, '_cached_review_count'):
            return self._cached_review_count
        return self.approved_reviews.count()

    def save(self, *args, **kwargs):
        if not self.sku:
            self.sku = uuid.uuid4().hex[:8].upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} (ID: {self.sku})"


class BogoOffer(models.Model):
    """
    Buy X, Get Y Free or at a Discount % (BOGO & Bundle Offers).
    The admin picks ONE paid "main" product and the bundle / gift products the customer gets.
    If discount_percentage = 100%, the second item is 100% FREE.
    If discount_percentage < 100% (e.g. 10%), the customer gets 10% off the second product!
    """
    name = models.CharField(max_length=150, blank=True,
                            help_text="Optional. Leave empty and it is named automatically.")
    is_active = models.BooleanField(default=True, help_text="Master switch. Untick to turn the offer off immediately.")
    main_product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='bogo_offers', verbose_name='Main product (paid)',
        help_text="The product the customer must buy to qualify.")
    free_products = models.ManyToManyField(
        Product, related_name='free_gift_offers', verbose_name='Second / Bundle products (discounted or free)',
        help_text="The customer gets this product at a discount or free when buying the main product.")
    discount_percentage = models.DecimalField(
        max_digits=5, decimal_places=2, default=100.0,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        verbose_name='Discount % on Second Product',
        help_text='100% = Free Gift (Buy 1 Get 1 Free). Less than 100% = percentage discount (e.g. 10 for 10% off the second product).'
    )
    free_per_main = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)], verbose_name='Discounted units per main product',
        help_text="Buying 1 unit of the main product gives discount on this many second products (usually 1).")
    max_free_per_order = models.PositiveIntegerField(
        null=True, blank=True, verbose_name='Max discounted units per order',
        help_text="Most discounted items one order can get from this offer. Empty = no limit.")
    start_date = models.DateTimeField(null=True, blank=True, help_text="Leave empty to start immediately.")
    end_date = models.DateTimeField(null=True, blank=True, help_text="Leave empty for no end date.")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        verbose_name = 'BOGO & Bundle Offer'
        verbose_name_plural = 'BOGO & Bundle Offers'

    def clean(self):
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError({'end_date': 'End date must be after the start date.'})
        if self.is_active and self.main_product_id:
            clash = BogoOffer.objects.filter(main_product_id=self.main_product_id, is_active=True).exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError({'main_product': f'"{clash.first().name}" is already an active offer for this '
                                                       f'product. Switch it off first or edit that one.'})

    def save(self, *args, **kwargs):
        if not self.name:
            if self.discount_percentage and self.discount_percentage < 100:
                self.name = f"Buy {self.main_product.title} + get {int(self.discount_percentage)}% off 2nd product"
            else:
                self.name = f"{self.main_product.title} + free gift"
        super().save(*args, **kwargs)

    @property
    def badge_text(self):
        if self.discount_percentage and self.discount_percentage < 100:
            return f"Buy 1, Get {int(self.discount_percentage)}% Off"
        return "Buy 1 Get 1 Free"

    @property
    def headline(self):
        if self.discount_percentage and self.discount_percentage < 100:
            return f"Buy this {self.main_product.title} & get {int(self.discount_percentage)}% off second piece!"
        return f"Buy this {self.main_product.title} & get a free gift!"

    def status(self, now=None):
        now = now or timezone.now()
        if not self.is_active:
            return 'Disabled'
        if self.start_date and now < self.start_date:
            return 'Scheduled'
        if self.end_date and now > self.end_date:
            return 'Expired'
        return 'Live'

    def is_live(self, now=None):
        return self.status(now) == 'Live'

    def __str__(self):
        return f"{self.name} ({self.main_product.title})"


class QuantityOffer(models.Model):
    """
    Progressive Tiered Quantity Discount Offer.
    Allows admin to customize:
    - Tier 1 discount % (default 0%)
    - Tier 2 discount % (default 10%)
    - Tier 3 discount % (default 25%)
    - Tier 4 discount % (default 80%)
    - Scope: All products or specific categories / products
    - Custom headline, badge text, dates, active switch
    """
    name = models.CharField(
        max_length=150,
        default="Buy More, Save More (10%, 25%, 80%)",
        help_text="Name of this offer (e.g. 'Festive Progressive Quantity Discount')."
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Master switch. Untick to turn this offer off immediately."
    )
    apply_to_all = models.BooleanField(
        default=True,
        verbose_name="Apply to all products",
        help_text="When ticked, all active products in the store get this tiered discount. Untick to pick specific categories or products below."
    )
    categories = models.ManyToManyField(
        Category,
        blank=True,
        related_name='quantity_offers',
        verbose_name="Specific Categories (optional)",
        help_text="If not applied to all, apply to products belonging to these categories."
    )
    products = models.ManyToManyField(
        Product,
        blank=True,
        related_name='quantity_offers',
        verbose_name="Specific Products (optional)",
        help_text="If not applied to all, apply to these specific products."
    )
    tier_1_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=0.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="1st Item Discount (%)",
        help_text="Discount percentage for 1st unit (default 0%)."
    )
    tier_2_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=10.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="2nd Item Discount (%)",
        help_text="Discount percentage for 2nd unit (e.g. 10%)."
    )
    tier_3_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=25.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="3rd Item Discount (%)",
        help_text="Discount percentage for 3rd unit (e.g. 25%)."
    )
    tier_4_discount = models.DecimalField(
        max_digits=5, decimal_places=2, default=80.0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="4th Item & Above Discount (%)",
        help_text="Discount percentage for 4th unit and all subsequent units (e.g. 80%)."
    )
    badge_text = models.CharField(
        max_length=60,
        default="Buy More, Save More",
        help_text="Short badge shown on product card & detail (e.g. 'Buy 2 Get 10% Off', 'Up to 80% Off')."
    )
    headline = models.CharField(
        max_length=200,
        default="Buy 2 & Get 10% Off 2nd • Buy 3 & Get 25% Off 3rd • Buy 4 & Get 80% Off 4th",
        blank=True,
        help_text="Promotional headline displayed above the quantity selector on product page."
    )
    start_date = models.DateTimeField(null=True, blank=True, help_text="Leave empty to start immediately.")
    end_date = models.DateTimeField(null=True, blank=True, help_text="Leave empty for no expiration.")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-id']
        verbose_name = 'Quantity / Tiered Offer'
        verbose_name_plural = 'Quantity / Tiered Offers'

    def clean(self):
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValidationError({'end_date': 'End date must be after the start date.'})

    def status(self, now=None):
        now = now or timezone.now()
        if not self.is_active:
            return 'Disabled'
        if self.start_date and now < self.start_date:
            return 'Scheduled'
        if self.end_date and now > self.end_date:
            return 'Expired'
        return 'Live'

    def is_live(self, now=None):
        return self.status(now) == 'Live'

    def get_tier_rate(self, unit_index):
        """Returns Decimal discount rate between 0.0 and 1.0 for unit_index (1-based)."""
        if unit_index == 1:
            pct = self.tier_1_discount
        elif unit_index == 2:
            pct = self.tier_2_discount
        elif unit_index == 3:
            pct = self.tier_3_discount
        else:
            pct = self.tier_4_discount
        return Decimal(str(pct)) / Decimal('100')

    def calculate_units(self, unit_price, quantity):
        unit_price = Decimal(str(unit_price))
        total_undiscounted = unit_price * quantity
        total_discount = Decimal('0')
        breakdown = []
        for i in range(1, quantity + 1):
            rate = self.get_tier_rate(i)
            disc = (unit_price * rate).quantize(Decimal('0.01'))
            pay = unit_price - disc
            total_discount += disc
            pct = (rate * Decimal('100')).quantize(Decimal('1'))
            breakdown.append({
                'unit': i,
                'rate_percent': int(pct),
                'discount': disc,
                'price': pay
            })
        total_payable = total_undiscounted - total_discount
        return total_undiscounted, total_discount, total_payable, breakdown

    def __str__(self):
        return f"{self.name} ({self.status()})"


class Cart(models.Model):
    cart_id = models.CharField(max_length=250, blank=True)
    date_added = models.DateField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Customer & user details for admin follow-up
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='carts')
    customer_name = models.CharField(max_length=200, blank=True, default='', help_text="Customer name for follow-up")
    customer_email = models.CharField(max_length=200, blank=True, default='', help_text="Customer email for follow-up")
    customer_phone = models.CharField(max_length=30, blank=True, default='', help_text="Mobile number for follow-up")

    # Purchase state
    is_purchased = models.BooleanField(default=False, help_text="True if order was completed, False if abandoned/active")
    order = models.ForeignKey('Order', on_delete=models.SET_NULL, null=True, blank=True, related_name='source_carts')

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Cart / Abandoned Cart'
        verbose_name_plural = 'Carts & Abandoned Follow-Ups'
        indexes = [
            models.Index(fields=['cart_id'], name='cart_session_idx'),
            models.Index(fields=['user', 'is_purchased'], name='cart_user_purchased_idx'),
        ]

    def __str__(self):
        user_info = self.customer_name or (self.user.username if self.user else f"Guest ({self.cart_id[:8]})")
        return f"Cart #{self.pk} - {user_info}"

    def total_items(self):
        qs = self.cartitem_set.filter(is_active=True) if not self.is_purchased else self.cartitem_set.all()
        return sum(item.quantity for item in qs)

    def total_value(self):
        qs = self.cartitem_set.filter(is_active=True) if not self.is_purchased else self.cartitem_set.all()
        return sum(item.sub_total() for item in qs)

    def product_summary(self):
        items = list(self.cartitem_set.select_related('product'))
        if not items:
            return "Empty"
        return ", ".join(f"{item.quantity}x {item.product.title}" for item in items[:3])


class CartItem(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE)
    variant = models.ForeignKey('ProductColor', on_delete=models.SET_NULL, null=True, blank=True, related_name='cart_items')
    color_name = models.CharField(max_length=60, blank=True, default='', help_text="Colour variant name at time of addition")
    quantity = models.IntegerField(default=1, validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)

    class Meta:
        indexes = [
            models.Index(fields=['cart', 'is_active'], name='cartitem_cart_active_idx'),
        ]

    @property
    def unit_price(self):
        """Returns the price for the selected colour variant if defined, else product base price."""
        if self.variant and self.variant.price is not None:
            return self.variant.price
        if hasattr(self, 'selected_color') and self.selected_color:
            color_obj = self.product.colors.filter(name__iexact=self.selected_color).first()
            if color_obj and color_obj.price is not None:
                return color_obj.price
        return self.product.price

    @property
    def display_image(self):
        """Returns variant image if available, else product image."""
        if self.variant and self.variant.image:
            return self.variant.image
        if hasattr(self, 'selected_color') and self.selected_color:
            color_obj = self.product.colors.filter(name__iexact=self.selected_color).first()
            if color_obj and color_obj.image:
                return color_obj.image
        return self.product.image

    @property
    def display_sku(self):
        """Returns variant SKU if available, else product SKU."""
        if self.variant and self.variant.sku:
            return self.variant.sku
        if hasattr(self, 'selected_color') and self.selected_color:
            color_obj = self.product.colors.filter(name__iexact=self.selected_color).first()
            if color_obj and color_obj.sku:
                return color_obj.sku
        return self.product.sku

    @property
    def effective_color_name(self):
        """Returns color name from variant or color_name or selected_color."""
        if self.variant and self.variant.name:
            return self.variant.name
        if self.color_name:
            return self.color_name
        return getattr(self, 'selected_color', '') or ''

    def sub_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        v = f" [{self.effective_color_name}]" if self.effective_color_name else ""
        return f"{self.product.title}{v}"


class CartGift(models.Model):
    """A free gift the customer picked for a BOGO offer. Always re-validated on the server."""
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='gifts')
    offer = models.ForeignKey(BogoOffer, on_delete=models.CASCADE, related_name='cart_gifts')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    class Meta:
        unique_together = ('cart', 'offer', 'product')

    def __str__(self):
        return f"FREE {self.product.title} x{self.quantity}"


class ProductGallery(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='gallery_images')
    color = models.ForeignKey(
        'ProductColor',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='gallery_images',
        help_text="Optional: link this picture to a specific colour variant (e.g. Blue, Pink)"
    )
    image = models.ImageField(upload_to='images/gallery/', max_length=255)
    is_primary = models.BooleanField(default=False, help_text="Set as primary/cover image for this colour variant")
    order = models.PositiveIntegerField(default=0, help_text="Display order inside gallery")

    def __str__(self):
        color_str = f" [{self.color.name}]" if self.color else ""
        primary_str = " (Primary)" if self.is_primary else ""
        return f"Image for {self.product.title}{color_str}{primary_str}"

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Product Gallery'
        verbose_name_plural = 'Product Galleries'


COLOR_NAME_TO_HEX = {
    'blue': '#2563EB',
    'sapphire': '#1D4ED8',
    'royal blue': '#1E40AF',
    'sky blue': '#38BDF8',
    'light blue': '#60A5FA',
    'navy': '#1E3A8A',
    'pink': '#EC4899',
    'rose pink': '#F472B6',
    'hot pink': '#DB2777',
    'baby pink': '#FBCFE8',
    'magenta': '#D946EF',
    'green': '#059669',
    'emerald': '#047857',
    'emerald green': '#047857',
    'mint': '#6EE7B7',
    'olive': '#65A30D',
    'sage': '#84CC16',
    'purple': '#9333EA',
    'violet': '#7C3AED',
    'lavender': '#C084FC',
    'crystal': '#CBD5E1',
    'clear': '#E2E8F0',
    'white': '#FFFFFF',
    'silver': '#94A3B8',
    'grey': '#94A3B8',
    'gray': '#94A3B8',
    'yellow': '#EAB308',
    'yello': '#EAB308',
    'gold': '#D4AF37',
    'yellow gold': '#D4AF37',
    'rose gold': '#B76E79',
    'red': '#DC2626',
    'ruby': '#E11D48',
    'maroon': '#881337',
    'wine': '#831843',
    'black': '#1E293B',
    'multicolour': '#8B5CF6',
    'multicolor': '#8B5CF6',
    'multi': '#8B5CF6',
    'bronze': '#CD7F32',
    'copper': '#B87333',
    'champagne': '#F7E7CE',
    'peach': '#FDBA74',
    'orange': '#F97316',
    'coral': '#FB7185',
    'turquoise': '#14B8A6',
    'teal': '#0D9488',
    'brown': '#78350F',
    'amber': '#D97706',
}

def resolve_color_hex(name, current_hex=None):
    """
    Returns the real hex color code based on color name or explicit custom hex.
    If current_hex was explicitly set to a custom hex code (other than default gold), it keeps it.
    Otherwise, it maps the name to its true jewellery color hex.
    """
    if not name:
        return current_hex or '#D4AF37'
    n = name.strip().lower()
    if current_hex and current_hex.strip().upper() not in ('#D4AF37', 'D4AF37'):
        return current_hex.strip()
    if 'gold' in n:
        if 'rose' in n:
            return '#B76E79'
        if 'white' in n:
            return '#F8FAFC'
        return '#D4AF37'
    if n in ('yellow', 'yello'):
        return '#EAB308'
    if n in COLOR_NAME_TO_HEX:
        return COLOR_NAME_TO_HEX[n]
    for k, v in COLOR_NAME_TO_HEX.items():
        if k in n:
            return v
    return current_hex or '#D4AF37'


class ProductColor(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='colors')
    order = models.PositiveIntegerField(
        default=0,
        help_text="Position / display order (e.g. 1 for first, 2 for second, 3 for third)"
    )
    name = models.CharField(max_length=60, help_text="Color name, e.g. Rose Gold, Yellow Gold, Silver, Emerald Green")
    sku = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        help_text="SKU ID for this color variant (e.g. MAPS-CSE-192-BLU). Auto-generated if left empty."
    )
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Sale price for this colour (optional; leave blank to use the product's default price)"
    )
    mrp = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Original retail price (crossed out) for this colour (optional)"
    )
    special_offer_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Optional special offer price for this colour variant"
    )
    stock = models.PositiveIntegerField(
        default=10,
        help_text="Units available for this colour variant. 0 = Out of Stock"
    )
    hex_code = models.CharField(max_length=20, default="#D4AF37", help_text="Hex color code for swatch dot (e.g. #D4AF37 for Gold, #C0C0C0 for Silver, #B76E79 for Rose Gold)")
    image = models.ImageField(upload_to='images/colors/', max_length=255, blank=True, null=True, help_text="Main / cover photo for this color variant (switches main image when selected)")
    video = models.FileField(
        storage=video_storage,
        upload_to='videos/colors/',
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Colour Video Clip",
        help_text="Optional video clip for this specific colour variant."
    )
    is_available = models.BooleanField(default=True, help_text="Tick if this color is in stock")
    show_preview_video = models.BooleanField(
        default=False,
        verbose_name='Show Preview Video',
        help_text="Tick to show this colour variant's video clip as a live preview on product cards on the home screen."
    )

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Product Color Option'
        verbose_name_plural = 'Product Color Options'
        indexes = [
            models.Index(fields=['product', 'order'], name='color_prod_order_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['product', 'name'],
                name='unique_product_color_name'
            ),
            models.UniqueConstraint(
                fields=['sku'],
                condition=models.Q(sku__isnull=False) & ~models.Q(sku=''),
                name='unique_productcolor_nonempty_sku'
            ),
        ]

    @property
    def in_stock(self):
        """Returns True if marked available and stock is greater than 0."""
        return bool(self.is_available and self.stock > 0)

    @property
    def is_low_stock(self):
        """Returns True if stock is at or below low stock threshold."""
        return bool(self.is_available and 0 < self.stock <= Product.LOW_STOCK_THRESHOLD)

    @property
    def display_hex(self):
        """Returns the actual visual hex color code for this variant."""
        return resolve_color_hex(self.name, self.hex_code)

    @property
    def display_bg(self):
        """Returns CSS background (rainbow gradient for Multi Colour, otherwise hex)."""
        if self.name and 'multi' in self.name.strip().lower():
            return 'linear-gradient(135deg, #FF00E5 0%, #FF2E2E 35%, #FFE600 65%, #00D9FF 100%)'
        return self.display_hex or self.hex_code

    @property
    def effective_price(self):
        """Returns variant price if set, otherwise the main product price."""
        if self.price is not None:
            return self.price
        return self.product.price

    @property
    def effective_mrp(self):
        """Returns variant MRP if set, otherwise the main product MRP."""
        if self.mrp is not None:
            return self.mrp
        return self.product.mrp

    @property
    def discount_percent(self):
        """Calculates discount percentage for this variant."""
        p = self.effective_price
        m = self.effective_mrp
        if m and m > p:
            return round(((m - p) / m) * 100)
        return 0

    @property
    def selling_price(self):
        """Alias for effective_price (selling price for this colour variant)."""
        return self.effective_price

    @property
    def original_price(self):
        """Alias for effective_mrp (MRP for this colour variant)."""
        return self.effective_mrp

    @property
    def video_url(self):
        """Returns the URL of this colour's video clip, if any."""
        if self.video:
            try:
                return self.video.url
            except Exception:
                return ''
        return ''

    @property
    def video_thumbnail_url(self):
        """
        Returns a thumbnail image URL for this colour's video clip.
        If hosted on Cloudinary, generates an auto-extracted video frame thumbnail.
        Falls back to the colour's image if available.
        """
        if self.video:
            try:
                v_url = self.video.url
                if 'res.cloudinary.com' in v_url:
                    base_url = re.sub(r'\.(mp4|webm|mov|mkv|ogv)$', '', v_url, flags=re.IGNORECASE)
                    return f"{base_url}.jpg"
                return v_url
            except Exception:
                pass
        if self.image:
            try:
                return self.image.url
            except Exception:
                pass
        return ''

    @property
    def all_images(self):
        """Returns all image URLs for this colour: main image + all assigned gallery images, deduplicated."""
        urls = []
        seen_keys = set()

        def _key(u):
            if not u:
                return ""
            clean = u.split('?')[0].split('#')[0].rstrip('/')
            return clean.split('/')[-1].lower()

        if self.image:
            try:
                u = self.image.url
                k = _key(u)
                if k:
                    seen_keys.add(k)
                urls.append(u)
            except Exception:
                pass
        for g in self.gallery_images.all():
            try:
                if g.image:
                    gu = g.image.url
                    gk = _key(gu)
                    if gk and gk in seen_keys:
                        continue
                    if gu not in urls:
                        if gk:
                            seen_keys.add(gk)
                        urls.append(gu)
            except Exception:
                pass
        return urls

    @property
    def status_label(self):
        """Returns human-readable stock status ('In Stock' or 'Out of Stock')."""
        return "In Stock" if self.in_stock else "Out of Stock"

    def clean(self):
        super().clean()
        if self.name:
            self.name = self.name.strip()
        if self.product_id and self.name:
            dups = ProductColor.objects.filter(
                product_id=self.product_id,
                name__iexact=self.name
            ).exclude(pk=self.pk)
            if dups.exists():
                raise ValidationError({
                    'name': f"A colour variant named '{self.name}' already exists for this product. Please edit the existing variant instead of adding a duplicate."
                })

    def save(self, *args, **kwargs):
        if self.name:
            self.name = self.name.strip()
        # Auto-assign real hex code if hex_code is empty or left as default gold on non-gold colors
        if not self.hex_code or (self.hex_code.strip().upper() in ('#D4AF37', 'D4AF37') and 'gold' not in (self.name or '').lower()):
            self.hex_code = resolve_color_hex(self.name, self.hex_code)
        if not self.sku:
            base = (self.product.sku if self.product and self.product.sku else "PRD").strip()
            name_clean = re.sub(r'[^A-Za-z0-9]', '', self.name or '').upper()
            common_abbr = {
                'BLUE': 'BLU', 'PINK': 'PNK', 'GREEN': 'GRN', 'CRYSTAL': 'CRYS',
                'BLACK': 'BLK', 'WHITE': 'WHT', 'RED': 'RED', 'YELLOW': 'YEL',
                'GOLD': 'GLD', 'ROSEGOLD': 'RGLD', 'SILVER': 'SLV', 'PURPLE': 'PURP',
            }
            code = common_abbr.get(name_clean, name_clean[:4] if name_clean else uuid.uuid4().hex[:4].upper())
            candidate = f"{base}-{code}"[:64]
            if ProductColor.objects.filter(sku=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base[:55]}-{code[:4]}-{uuid.uuid4().hex[:3].upper()}"
            self.sku = candidate
        else:
            cleaned_sku = self.sku.strip()[:64]
            if cleaned_sku and ProductColor.objects.filter(sku=cleaned_sku).exclude(pk=self.pk).exists():
                cleaned_sku = f"{cleaned_sku[:59]}-{uuid.uuid4().hex[:4].upper()}"
            self.sku = cleaned_sku or None
        super().save(*args, **kwargs)

    def __str__(self):
        sku_part = f" ({self.sku})" if self.sku else ""
        price_part = f" - ₹{self.price}" if self.price is not None else ""
        return f"{self.product.title} - {self.name}{sku_part}{price_part}"


# Alias ProductVariant to ProductColor
ProductVariant = ProductColor


class Coupon(models.Model):
    """Discount coupon codes usable at checkout."""
    DISCOUNT_TYPE_CHOICES = [
        ('PERCENT', 'Percentage (%)'),
        ('FLAT', 'Flat Amount (₹)'),
    ]
    code = models.CharField(max_length=40, unique=True, db_index=True)
    discount_type = models.CharField(max_length=10, choices=DISCOUNT_TYPE_CHOICES, default='PERCENT')
    discount_value = models.DecimalField(max_digits=10, decimal_places=2)
    min_order_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_discount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True,
                                              help_text="Total uses across all customers. Blank = unlimited.")
    per_user_limit = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Uses per customer (e.g. 1 for a first-order code). Blank = unlimited. Cancelled orders don't count.")
    times_used = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def clean(self):
        super().clean()
        if self.discount_value is not None and self.discount_value <= 0:
            raise ValidationError({'discount_value': 'The discount must be more than 0.'})
        if self.discount_type == 'PERCENT' and self.discount_value is not None and self.discount_value > 100:
            raise ValidationError({'discount_value': 'A percentage discount cannot be more than 100%.'})

    def save(self, *args, **kwargs):
        self.code = (self.code or '').strip().upper()
        super().save(*args, **kwargs)

    def uses_by(self, user):
        if not user or not getattr(user, 'is_authenticated', False):
            return 0
        return Order.objects.filter(user=user, coupon_code__iexact=self.code).exclude(status='CANCELLED').count()

    def calculate_discount(self, subtotal, user=None):
        from decimal import Decimal
        subtotal = Decimal(subtotal or 0)
        if not self.is_active:
            return Decimal('0.00'), 'This coupon is no longer active.'
        now = timezone.now()
        if self.valid_from and now < self.valid_from:
            return Decimal('0.00'), 'This coupon is not active yet.'
        if self.valid_until and now > self.valid_until:
            return Decimal('0.00'), 'This coupon has expired.'
        if self.usage_limit is not None and self.times_used >= self.usage_limit:
            return Decimal('0.00'), 'This coupon has reached its usage limit.'
        if self.per_user_limit is not None and user is not None and self.uses_by(user) >= self.per_user_limit:
            return Decimal('0.00'), 'You have already used this coupon.'
        if subtotal < (self.min_order_amount or Decimal('0')):
            return Decimal('0.00'), f'Minimum order of ₹{self.min_order_amount} required for this coupon.'
        if self.discount_type == 'PERCENT':
            pct = min(Decimal(self.discount_value or 0), Decimal('100'))
            disc = (subtotal * pct / Decimal('100')).quantize(Decimal('0.01'))
            if self.max_discount and disc > self.max_discount:
                disc = self.max_discount
        else:
            disc = Decimal(self.discount_value or 0)
        # Never discount more than the order is worth
        return max(Decimal('0.00'), min(disc, subtotal)), None

    def claim(self):
        """Count one use, atomically, only if the usage limit still allows it. Returns True on success."""
        qs = Coupon.objects.filter(pk=self.pk, is_active=True)
        if self.usage_limit is not None:
            qs = qs.filter(times_used__lt=F('usage_limit'))
        return qs.update(times_used=F('times_used') + 1) == 1

    def __str__(self):
        unit = '%' if self.discount_type == 'PERCENT' else '₹'
        return f"{self.code} ({self.discount_value}{unit} off)"


class Order(models.Model):
    # New orders use RAZORPAY. Older payment choices stay in the list so historical orders still display cleanly.
    PAYMENT_CHOICES = (
        ('RAZORPAY', 'Razorpay'),
        ('PAYTM', 'Paytm QR (old orders)'),
        ('COD', 'Cash on Delivery (old orders)'),
        ('PHONEPE', 'PhonePe UPI (old orders)'),
    )

    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('CONFIRMED', 'Confirmed'),
        ('ACCEPTED', 'Being packed'),
        ('RTD', 'Ready to dispatch'),
        ('SHIPPED', 'Shipped'),
        ('DELIVERED', 'Delivered'),
        ('CANCELLED', 'Cancelled'),
    )

    PAYMENT_STATE_CHOICES = (
        ('AWAITING', 'Awaiting Payment'),
        ('VERIFYING', 'Verifying'),
        ('CONFIRMED', 'Confirmed'),
        ('REJECTED', 'Rejected'),
    )

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    full_name = models.CharField(max_length=250)
    email = models.EmailField(max_length=250)
    mobile_number = models.CharField(max_length=20, default="")

    shipping_address = models.TextField()
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    state = models.CharField(max_length=60, blank=True, default='')
    country = models.CharField(max_length=60, blank=True, default='India')
    gift_message = models.CharField(max_length=200, blank=True, default='', help_text="Optional gift note typed by the customer at checkout. Print or write it on a card in the parcel.")
    country_code = models.CharField(max_length=2, blank=True, default='IN')
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    # Offer details saved at purchase time, so history stays correct even if the offer changes later
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    shipping_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)       # international shipping charged (already inside amount_paid)
    est_import_duty = models.DecimalField(max_digits=10, decimal_places=2, default=0)    # ESTIMATE of customs duty + VAT the customer pays on delivery; never charged by us
    coupon_code = models.CharField(max_length=40, blank=True, default='')
    coupon_discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    offers_applied = models.JSONField(default=list, blank=True,
                                      help_text="BOGO offers used on this order: offer, main product, free gifts chosen, discount.")

    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default='RAZORPAY')
    payment_state = models.CharField(
        max_length=20,
        choices=PAYMENT_STATE_CHOICES,
        default='AWAITING',
        help_text="Payment workflow: Awaiting Payment -> Verifying -> Confirmed / Rejected."
    )
    payment_rejection_reason = models.CharField(max_length=255, blank=True, default='')
    is_paid = models.BooleanField(default=False,
                                  help_text="Automatically set when Razorpay payment signature is verified (or manually by admin).")
    payment_screenshot = models.ImageField(upload_to='payments/', blank=True, null=True,
                                           help_text="Uploaded by the customer after paying on Paytm.")
    payment_submitted_at = models.DateTimeField(null=True, blank=True)
    # Razorpay references, saved when a payment succeeds (used to find and refund a payment)
    razorpay_order_id = models.CharField(max_length=64, blank=True, default='')
    razorpay_payment_id = models.CharField(max_length=64, blank=True, default='')
    # Set when the shop owner has paid a refund back (hides the order from the "Refund needed" list)
    refunded_at = models.DateTimeField(null=True, blank=True)
    refund_id = models.CharField(max_length=64, blank=True, default='')       # Razorpay refund reference (rfnd_...)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    tracking_number = models.CharField(max_length=100, blank=True)
    courier = models.CharField(max_length=60, blank=True, default='')
    reject_requested = models.BooleanField(default=False)       # a helper asked the owner to reject this order
    reject_reason = models.CharField(max_length=200, blank=True, default='')

    date_ordered = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', '-date_ordered'], name='order_user_date_idx'),
            models.Index(fields=['payment_state', 'status'], name='order_pay_status_idx'),
        ]

    def save(self, *args, **kwargs):
        if self.is_paid:
            self.payment_state = 'CONFIRMED'
            if self.status == 'PENDING':
                self.status = 'CONFIRMED'
        elif self.payment_state == 'CONFIRMED':
            self.is_paid = True
            if self.status == 'PENDING':
                self.status = 'CONFIRMED'
        elif self.payment_state == 'REJECTED':
            self.is_paid = False
        elif self.payment_screenshot and self.payment_state == 'AWAITING':
            self.payment_state = 'VERIFYING'
        super().save(*args, **kwargs)

    # The ONE place that sets how long a customer may cancel after placing an order.
    CANCEL_WINDOW_HOURS = 1

    @property
    def cancel_deadline(self):
        """Deadline (CANCEL_WINDOW_HOURS after placement) until which the customer can cancel."""
        if self.status not in ('PENDING', 'CONFIRMED') or not self.date_ordered:
            return None
        return self.date_ordered + timezone.timedelta(hours=self.CANCEL_WINDOW_HOURS)

    @property
    def can_customer_cancel(self):
        """Customers can cancel PENDING/CONFIRMED orders only within CANCEL_WINDOW_HOURS of placing them."""
        deadline = self.cancel_deadline
        if not deadline:
            return False
        return timezone.now() <= deadline

    @property
    def payment_status(self):
        if self.status == 'CANCELLED':
            return 'CANCELLED'
        if self.is_paid or self.payment_state == 'CONFIRMED':
            return 'CONFIRMED'
        if self.payment_state == 'REJECTED':
            return 'REJECTED'
        if self.payment_state == 'VERIFYING' or self.payment_screenshot:
            return 'VERIFYING'
        return 'AWAITING PAYMENT'

    # ---- refund tracking (what the customer and the owner see for a cancelled, paid order) ----
    REFUND_WORKING_DAYS = 7      # a refund usually reaches the bank in 5 to 7 working days after it is issued

    @property
    def refund_applicable(self):
        """True for a cancelled order where money was received, so a refund is owed."""
        return self.status == 'CANCELLED' and bool(self.is_paid or self.razorpay_payment_id)

    @property
    def refund_expected_by(self):
        """Date by which the money should be back in the customer's account (7 working days after the refund was issued)."""
        if not self.refunded_at:
            return None
        from datetime import timedelta
        day = timezone.localtime(self.refunded_at).date()
        counted = 0
        while counted < self.REFUND_WORKING_DAYS:
            day += timedelta(days=1)
            if day.weekday() < 5:
                counted += 1
        return day

    @property
    def refund_steps(self):
        """The refund timeline: four steps, each done / active / todo. Empty when no refund is owed."""
        if not self.refund_applicable:
            return []
        issued = bool(self.refunded_at)
        when = timezone.localtime(self.refunded_at).strftime('%d %b %Y, %I:%M %p') if issued else ''
        steps = [
            {'title': 'Payment received', 'detail': f"Rs {self.amount_paid}", 'state': 'done'},
            {'title': 'Order cancelled', 'detail': '', 'state': 'done'},
        ]
        if issued:
            ref = f" (ref {self.refund_id})" if self.refund_id else ''
            steps.append({'title': 'Refund issued', 'detail': f"Rs {self.amount_paid} sent back to your original payment method on {when}{ref}", 'state': 'done'})
            by = self.refund_expected_by
            if timezone.localdate() > by:
                steps.append({'title': 'Money back in your account', 'detail': 'It should have reached you by now. If it has not, please check with your bank or message us on WhatsApp.', 'state': 'active'})
            else:
                steps.append({'title': 'Money back in your account', 'detail': f"Expected by {by.strftime('%d %b %Y')} (usually 5 to 7 working days)", 'state': 'active'})
        else:
            steps.append({'title': 'Refund being issued', 'detail': 'We are sending your refund to your original payment method.', 'state': 'active'})
            steps.append({'title': 'Money back in your account', 'detail': 'Usually 5 to 7 working days after we issue it', 'state': 'todo'})
        return steps

    def restore_stock(self):
        """Put every item in this order back into stock (colour AND product totals)."""
        from store.inventory import give_back
        for item in self.items.all():
            give_back(item.product_id, item.variant_id, item.quantity, color_name=item.color)

    def release_coupon(self):
        """Give the coupon use back so a cancelled order doesn't count against its limits."""
        if self.coupon_code:
            Coupon.objects.filter(code__iexact=self.coupon_code, times_used__gt=0).update(times_used=F('times_used') - 1)

    def release_reservations(self):
        """Everything an order holds while it is open: stock and its coupon use."""
        self.restore_stock()
        self.release_coupon()

    @classmethod
    def unpaid_open(cls):
        """Orders still waiting for the customer to pay (no screenshot uploaded yet)."""
        return cls.objects.filter(status='PENDING', payment_state='AWAITING', is_paid=False).filter(
            models.Q(payment_screenshot='') | models.Q(payment_screenshot__isnull=True))

    @classmethod
    def expire_unpaid(cls, now=None, limit=100):
        """Cancel orders left unpaid longer than settings.UNPAID_ORDER_EXPIRY_HOURS (default 48),
        so they stop holding stock and coupon uses. Returns how many were cancelled."""
        from datetime import timedelta
        from django.conf import settings
        hours = getattr(settings, 'UNPAID_ORDER_EXPIRY_HOURS', 48)
        if not hours:
            return 0
        cutoff = (now or timezone.now()) - timedelta(hours=hours)
        stale = list(cls.unpaid_open().filter(date_ordered__lt=cutoff).order_by('date_ordered')[:limit])
        return sum(1 for order in stale if order.cancel())

    def cancel(self):
        """Cancel once (safe against double clicks / concurrent admins). Returns True if it was cancelled now."""
        from django.db import transaction
        with transaction.atomic():
            locked = Order.objects.select_for_update().filter(pk=self.pk).first()
            if locked is None or locked.status == 'CANCELLED':
                return False
            locked.release_reservations()
            locked.status = 'CANCELLED'
            locked.reject_requested = False
            locked.save(update_fields=['status', 'reject_requested'])   # save() so the "order cancelled" email still goes out
        self.status = 'CANCELLED'
        return True

    @property
    def city_line(self):
        """'City, State - Postal code' (plus the country when it is not India). Older orders already have the state inside city."""
        city = (self.city or '').strip()
        state = (self.state or '').strip()
        if state and state.lower() not in city.lower():
            city = f"{city}, {state}"
        line = f"{city} - {self.postal_code}" if self.postal_code else city
        if (self.country_code or 'IN') != 'IN' and self.country:
            line = f"{line}, {self.country}"
        return line

    _CODE_ALPHA = 'ABCDEFGHJKLMNPQRSTUVWXYZ'  # unambiguous uppercase letters (no I, O)

    @property
    def order_code(self):
        """Unique deterministic alphanumeric order code (e.g. MC-J0059L)."""
        if not self.pk:
            return ''
        l1 = self._CODE_ALPHA[(self.pk * 7 + 3) % len(self._CODE_ALPHA)]
        l2 = self._CODE_ALPHA[(self.pk * 13 + 11) % len(self._CODE_ALPHA)]
        return f"MC-{l1}{self.pk:04d}{l2}"

    @classmethod
    def extract_id_from_code(cls, text):
        """Extract numeric pk from a code like 'MC-J0059L' if valid, else None."""
        cleaned = (text or '').strip().upper()
        m = re.fullmatch(r'(?:MC-?)?[A-Z](\d+)[A-Z]', cleaned)
        if not m:
            return None
        pk_val = int(m.group(1))
        expected = f"{cls._CODE_ALPHA[(pk_val * 7 + 3) % len(cls._CODE_ALPHA)]}{pk_val:04d}{cls._CODE_ALPHA[(pk_val * 13 + 11) % len(cls._CODE_ALPHA)]}"
        return pk_val if cleaned.endswith(expected) else None

    def __str__(self):
        return f'Order {self.order_code or f"#{self.id}"} - {self.full_name}'


class OrderEvidence(models.Model):
    """A photo, video or file kept as proof for an order (damaged parcel, packing video, courier receipt ...).
    The file itself lives on Cloudinary; the browser uploads it there directly (Vercel cannot take big uploads)."""
    order = models.ForeignKey('Order', on_delete=models.CASCADE, related_name='evidence')
    url = models.CharField(max_length=500)
    public_id = models.CharField(max_length=200, blank=True, default='')
    kind = models.CharField(max_length=10, default='file')          # image / video / file
    file_name = models.CharField(max_length=200, blank=True, default='')
    note = models.CharField(max_length=200, blank=True, default='')
    uploaded_by = models.CharField(max_length=150, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        verbose_name_plural = 'order evidence'

    def __str__(self):
        return f'{self.kind}: {self.file_name or self.url}'


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    # PROTECT: a product that appears in past orders can't be deleted by accident
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    variant = models.ForeignKey('ProductColor', on_delete=models.SET_NULL, null=True, blank=True, related_name='order_items')
    sku = models.CharField(max_length=64, blank=True, default="", help_text="SKU of purchased product or variant")
    color = models.CharField(max_length=60, blank=True, default="", help_text="Selected colour variant")
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.IntegerField(default=1, validators=[MinValueValidator(1)])
    # Free gifts are saved as their own line: price = 0, flagged, and linked to the offer that gave them
    is_free_gift = models.BooleanField(default=False)
    bogo_offer = models.ForeignKey(BogoOffer, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='order_items')

    def __str__(self):
        color_str = f" [{self.color}]" if self.color else ""
        sku_str = f" ({self.sku})" if self.sku else ""
        order_str = f"Order {self.order.order_code}: " if self.order_id else ""
        return f'{order_str}{self.quantity} x {self.product.title}{color_str}{sku_str}'


class ContactInquiry(models.Model):
    name = models.CharField(max_length=255)
    email = models.EmailField()
    phone = models.CharField(max_length=25, blank=True, default='', verbose_name='Mobile Number')
    subject = models.CharField(max_length=255)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Inquiry from {self.name} ({self.phone or self.email}) - {self.subject}"
    
class Wishlist(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='wishlist')
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    added_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Prevents a user from liking the same product multiple times
        unique_together = ('user', 'product')

    def __str__(self):
        return f"{self.user.username} liked {self.product.title}"

# Orders are sent to this WhatsApp number unless a different one is saved in Admin > Payment settings
DEFAULT_VENDOR_WHATSAPP = '919953235557'
DEFAULT_UPI_ID = 'maps536969@sbi'


class PaymentSettings(models.Model):
    """The shop's Paytm details. Only ONE row; edit it in the admin under 'Payment settings'."""
    paytm_qr = models.ImageField(upload_to='payment/', blank=True, null=True, verbose_name='Paytm QR code image',
                                 help_text="Upload the QR code image from your Paytm for Business app.")
    payee_name = models.CharField(max_length=120, blank=True, default='MAPSCART', help_text="Name shown on the Paytm QR, e.g. MAPSCART.")
    upi_id = models.CharField(max_length=120, blank=True, default=DEFAULT_UPI_ID, verbose_name='UPI ID',
                              help_text="Shown under the QR code and used for one-click UPI payments, e.g. maps536969@sbi.")
    vendor_whatsapp = models.CharField(
        max_length=20, blank=True, verbose_name='Vendor WhatsApp number',
        help_text="With country code, digits only. Example for India: 919876543210. "
                  "Customers send their order details and payment screenshot link to this number.")
    extra_instructions = models.TextField(blank=True, help_text="Optional extra line shown on the payment page.")

    class Meta:
        verbose_name = 'Payment settings'
        verbose_name_plural = 'Payment settings'

    @classmethod
    def get(cls):
        return cls.objects.first()

    def get_upi_id(self):
        return (self.upi_id or '').strip() or DEFAULT_UPI_ID

    @classmethod
    def shop_upi_id(cls):
        shop = cls.get()
        return shop.get_upi_id() if shop else DEFAULT_UPI_ID

    def whatsapp_number(self):
        digits = ''.join(ch for ch in self.vendor_whatsapp if ch.isdigit())
        return digits or DEFAULT_VENDOR_WHATSAPP

    @classmethod
    def vendor_number(cls):
        """The WhatsApp number that receives orders: the admin's number, otherwise the default."""
        shop = cls.get()
        return shop.whatsapp_number() if shop else DEFAULT_VENDOR_WHATSAPP

    def __str__(self):
        return 'Payment settings'


class Notification(models.Model):
    TYPE_CHOICES = [
        ('restock', 'Restock Alert'),
        ('collection', 'New Collection'),
        ('sale', 'Special Offer / Sale'),
        ('info', 'Announcement / Update'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
        help_text="Leave empty for all visitors, or select a user for a private notification."
    )
    title = models.CharField(
        max_length=150,
        help_text="Headline (e.g. 'Emerald Studs Restocked!', 'New Noor Bridal Collection Live!')"
    )
    message = models.TextField(
        help_text="Detailed notification content for visitors and customers."
    )
    notification_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default='restock',
        verbose_name="Type"
    )
    badge_text = models.CharField(
        max_length=40,
        blank=True,
        help_text="Optional custom badge text (e.g. 'RESTOCKED', 'NEW DROP', 'LIMITED'). Defaults based on type if empty."
    )

    # Optional destination targets
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Optional: link directly to a specific product."
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Optional: link directly to a collection."
    )
    link_url = models.CharField(
        max_length=255,
        blank=True,
        help_text="Optional custom URL (e.g. /sale/ or external URL). Overrides product/category."
    )
    link_text = models.CharField(
        max_length=50,
        blank=True,
        default="View Now",
        help_text="Button text (e.g. 'Shop Restock', 'Explore Collection', 'Shop Sale')."
    )

    is_active = models.BooleanField(
        default=True,
        help_text="Turn ON to publish immediately to customers on the website."
    )
    show_in_announcement_bar = models.BooleanField(
        default=False,
        help_text="Also feature this notification in the scrolling announcement bar at the top."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Notification'
        verbose_name_plural = 'Notifications'

    def __str__(self):
        return f"[{self.get_notification_type_display()}] {self.title}"

    @property
    def display_badge(self):
        if self.badge_text:
            return self.badge_text
        defaults = {
            'restock': 'RESTOCKED',
            'collection': 'NEW COLLECTION',
            'sale': 'SPECIAL OFFER',
            'info': 'ANNOUNCEMENT',
        }
        return defaults.get(self.notification_type, 'UPDATE')

    def get_target_url(self):
        if self.link_url:
            return self.link_url
        if self.product:
            from django.urls import reverse
            return reverse('store:product_detail', args=[self.product.pk])
        if self.category:
            from django.urls import reverse
            return reverse('store:collection_detail', args=[self.category.slug])
        return ""


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    phone_number = models.CharField(
        max_length=20,
        blank=True,
        default='',
        verbose_name='Mobile Number',
        help_text="Customer 10-digit mobile number"
    )
    address = models.TextField(blank=True, default='', verbose_name='Saved Delivery Address')
    city = models.CharField(max_length=100, blank=True, default='')
    pincode = models.CharField(max_length=12, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Customer Profile'
        verbose_name_plural = 'Customer Profiles'

    def __str__(self):
        return f"{self.user.username} ({self.phone_number})"


class ProductReview(models.Model):
    OUTFIT_TAG_CHOICES = [
        ('Saree / Traditional', 'Saree / Traditional'),
        ('Bridal / Sangeet Lehenga', 'Bridal / Sangeet Lehenga'),
        ('Suit & Daily Kurti', 'Suit & Daily Kurti'),
        ('Western & Cocktail Dress', 'Western & Cocktail Dress'),
        ('Indo-Western Fusion', 'Indo-Western Fusion'),
        ('Office / Formal Wear', 'Office / Formal Wear'),
        ('Party & Festive Wear', 'Party & Festive Wear'),
    ]

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reviews')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviews')
    name = models.CharField(max_length=120, verbose_name='Customer Name')
    email = models.EmailField(blank=True, verbose_name='Email (Private)')
    rating = models.PositiveSmallIntegerField(
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Rating from 1 to 5 stars"
    )
    headline = models.CharField(max_length=200, blank=True, verbose_name='Review Title / Headline')
    review_text = models.TextField(verbose_name='Review Content')
    outfit_tag = models.CharField(
        max_length=120,
        blank=True,
        default='',
        verbose_name='Outfit Styled With',
        help_text="e.g. Silk Saree, Bridal Lehenga, Kurti, Western Dress"
    )
    image = models.ImageField(upload_to='reviews/', blank=True, null=True, verbose_name='Customer UGC Photo')
    image_url = models.URLField(max_length=500, blank=True, default='', verbose_name='Direct Photo URL (Optional)')
    is_verified = models.BooleanField(default=True, verbose_name='Verified Buyer')
    is_approved = models.BooleanField(default=True, verbose_name='Approved for Display')
    helpful_count = models.PositiveIntegerField(default=0, verbose_name='Helpful Votes')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Customer Review & UGC'
        verbose_name_plural = 'Customer Reviews & UGC'

    def __str__(self):
        return f"{self.rating}★ by {self.name} for {self.product.title}"

    @property
    def display_image_url(self):
        if self.image:
            try:
                return self.image.url
            except Exception:
                pass
        if self.image_url:
            return self.image_url
        return ""

    @property
    def star_range(self):
        return range(self.rating)

    @property
    def empty_star_range(self):
        return range(max(0, 5 - self.rating))


class FilterOption(models.Model):
    """
    Admin-configurable storefront filter options (Occasions & Metal / Finish).
    New options added here appear automatically as checkboxes on Product Add/Edit
    and as filter pills on Collections pages.
    """
    FILTER_TYPE_CHOICES = [
        ('occasion', 'Occasion Filter'),
        ('metal', 'Metal / Finish Filter'),
    ]
    filter_type = models.CharField(
        max_length=20,
        choices=FILTER_TYPE_CHOICES,
        default='occasion',
        help_text="Choose which filter group this option belongs to."
    )
    name = models.CharField(max_length=80, help_text="Display name (e.g. 'Festive Wear' or 'Kundan & Pearl').")
    slug = models.SlugField(
        max_length=90,
        blank=True,
        help_text="Auto-generated from name if left blank."
    )
    icon = models.CharField(
        max_length=50,
        blank=True,
        default='fa-tag',
        help_text="Optional FontAwesome icon class for Occasion filters (e.g. 'fa-crown', 'fa-sun', 'fa-gem')."
    )
    color_or_swatch = models.CharField(
        max_length=160,
        blank=True,
        default='#1F3A66',
        verbose_name='Color / Swatch',
        help_text="Hex color (e.g. '#DC2626') or CSS gradient for Metal/Finish swatch dot."
    )
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first.")
    is_active = models.BooleanField(default=True, help_text="Uncheck to hide this filter option.")

    class Meta:
        ordering = ['filter_type', 'order', 'id']
        unique_together = [('filter_type', 'slug')]
        verbose_name = 'Product Filter'
        verbose_name_plural = 'Product Filters'

    def save(self, *args, **kwargs):
        if not self.slug and self.name:
            self.slug = slugify(self.name)
        else:
            self.slug = (self.slug or '').strip().lower()
        super().save(*args, **kwargs)
        self.clear_cache()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        self.clear_cache()
        return result

    @staticmethod
    def clear_cache():
        from django.core.cache import cache
        cache.delete_many(['store_filter_options_occasion', 'store_filter_options_metal'])

    def __str__(self):
        return f"{self.get_filter_type_display()}: {self.name}"


class AdminLoginAttempt(models.Model):
    """Tracks failed /admin/login/ attempts per IP across serverless instances."""
    ip_address = models.GenericIPAddressField(unique=True, db_index=True)
    username = models.CharField(max_length=150, blank=True, default='')
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_attempt = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Admin Login Attempt'
        verbose_name_plural = 'Admin Login Attempts'

    def __str__(self):
        return f"{self.ip_address} ({self.failed_attempts} failed)"


class RestockAlert(models.Model):
    """Stores customer email requests to be notified when an out-of-stock product/variant is restocked."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='restock_alerts')
    color = models.ForeignKey(ProductColor, on_delete=models.CASCADE, null=True, blank=True, related_name='restock_alerts')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='restock_alerts')
    email = models.EmailField(db_index=True)
    is_notified = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Restock Alert'
        verbose_name_plural = 'Restock Alerts'

    def __str__(self):
        variant = f" ({self.color.name})" if self.color else ""
        return f"{self.email} -> {self.product.title}{variant}"







class ImportTaxRate(models.Model):
    """One row per destination country: the rates used for the 'estimated import duties & VAT' line at checkout.
    The customer sees it as an estimate only; we never collect it. Edit freely in the admin."""
    country_code = models.CharField('Country code', max_length=2, unique=True, help_text='Two letters, e.g. US, GB, AE, DE.')
    duty_percent = models.DecimalField('Customs duty %', max_digits=5, decimal_places=2, default=0)
    tax_percent = models.DecimalField('VAT / GST %', max_digits=5, decimal_places=2, default=0)
    flat_per_item_usd = models.DecimalField('Flat duty per item (USD)', max_digits=7, decimal_places=2, default=0,
                                            help_text='Used instead of the duty % when set (e.g. the EU per-item duty). 0 = not used.')
    flat_limit_usd = models.DecimalField('Flat duty applies up to order value (USD)', max_digits=9, decimal_places=2, null=True, blank=True,
                                         help_text='The flat duty applies only up to this order value; above it the duty % is used. Blank = always.')
    enabled = models.BooleanField('Show an estimate', default=True, help_text='Untick to show no estimate for this country.')
    note = models.CharField(max_length=200, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['country_code']
        verbose_name = 'Import duty & VAT estimate'
        verbose_name_plural = 'Import duty & VAT estimates'

    def save(self, *args, **kwargs):
        self.country_code = (self.country_code or '').strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.country_code}: duty {self.duty_percent}% + tax {self.tax_percent}%"
