from django import forms
from django.core.exceptions import ValidationError
from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from urllib.parse import quote
import json
import logging
import time
from decimal import Decimal
from django.http import JsonResponse
import cloudinary.utils

from .storages import video_storage
from .inventory import recalc_product_stock

logger = logging.getLogger(__name__)

from django.contrib.auth.models import User
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import (
    BogoOffer, Cart, CartGift, CartItem, Category, ContactInquiry, FilterOption, Notification, Order, OrderEvidence, OrderItem, PaymentSettings,
    Product, ProductColor, ProductGallery, ProductReview, Profile, QuantityOffer,
)


@admin.register(FilterOption)
class FilterOptionAdmin(admin.ModelAdmin):
    list_display = ['name', 'filter_type', 'slug', 'icon', 'order', 'is_active']
    list_filter = ['filter_type', 'is_active']
    list_editable = ['order', 'is_active']
    search_fields = ['name', 'slug']
    prepopulated_fields = {'slug': ('name',)}

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from django.core.cache import cache
        cache.delete('store_filter_options_occasion')
        cache.delete('store_filter_options_metal')

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        from django.core.cache import cache
        cache.delete('store_filter_options_occasion')
        cache.delete('store_filter_options_metal')


class ProductGalleryInlineForm(forms.ModelForm):
    direct_image_public_id = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    class Meta:
        model = ProductGallery
        fields = ['image', 'color', 'direct_image_public_id']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'image' in self.fields:
            self.fields['image'].required = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('DELETE'):
            return cleaned
        direct_pid = (cleaned.get('direct_image_public_id') or '').strip()[:255]
        img = cleaned.get('image')
        has_existing = bool(self.instance and self.instance.pk and self.instance.image)
        if not img and not direct_pid and not has_existing:
            self.add_error('image', 'This field is required.')
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        direct_pid = (self.cleaned_data.get('direct_image_public_id') or '').strip()[:255]
        if direct_pid:
            instance.image.name = direct_pid
        if commit:
            instance.save()
        return instance


# --- PRODUCT GALLERY & COLORS ---
class ProductGalleryInline(admin.TabularInline):
    model = ProductGallery
    form = ProductGalleryInlineForm
    extra = 2
    fields = ['image', 'color', 'direct_image_public_id']

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "color":
            product_id = None
            try:
                from django.urls import resolve
                resolved = resolve(request.path_info)
                product_id = resolved.kwargs.get('object_id')
            except Exception:
                product_id = None
            if product_id:
                kwargs["queryset"] = ProductColor.objects.filter(
                    product_id=product_id
                ).select_related('product')
            else:
                kwargs["queryset"] = ProductColor.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ProductColorInline(admin.TabularInline):
    model = ProductColor
    extra = 1
    fields = ['order', 'name', 'sku', 'price', 'mrp', 'stock', 'hex_code', 'image', 'video', 'is_available', 'show_preview_video']
    ordering = ['order', 'id']


class ColorGalleryInline(admin.TabularInline):
    model = ProductGallery
    extra = 2
    fields = ['image']
    verbose_name = 'Additional Picture for this Colour'
    verbose_name_plural = 'Additional Pictures for this Colour'


@admin.register(ProductColor)
class ProductColorAdmin(admin.ModelAdmin):
    list_display = ['product', 'order', 'name', 'color_preview', 'sku', 'price', 'mrp', 'stock', 'stock_status', 'video_preview', 'is_available', 'show_preview_video']
    list_editable = ['order', 'sku', 'price', 'mrp', 'stock', 'is_available', 'show_preview_video']
    list_filter = ['is_available', 'show_preview_video', 'product__category']
    search_fields = ['name', 'sku', 'product__title', 'product__sku']
    ordering = ['product', 'order', 'id']
    inlines = [ColorGalleryInline]
    fields = ['product', 'order', 'name', 'hex_code', 'sku', 'price', 'mrp', 'special_offer_price', 'stock', 'image', 'video', 'is_available', 'show_preview_video']

    class Media:
        js = ('store/js/admin_prevent_double_submit.js',)

    @admin.display(description='Colour')
    def color_preview(self, obj):
        hex_val = obj.display_hex or obj.hex_code or '#ccc'
        return format_html(
            '<span style="display:inline-block;width:18px;height:18px;border-radius:50%;background:{};border:1px solid rgba(0,0,0,0.25);vertical-align:middle;margin-right:8px;"></span><code>{}</code>',
            hex_val, hex_val
        )

    @admin.display(description='Video')
    def video_preview(self, obj):
        v_url = obj.video_url if obj else ''
        if v_url:
            return format_html(
                '<video src="{}" style="max-height: 40px; max-width: 70px; border-radius: 4px;" controls></video>',
                v_url
            )
        return '—'

    @admin.display(description='Stock Status', ordering='stock')
    def stock_status(self, obj):
        if not obj.is_available or obj.stock <= 0:
            return format_html('<b style="color:{};">{}</b>', '#c0392b', 'Out of stock')
        if obj.is_low_stock:
            return format_html('<b style="color:{};">Low ({})</b>', '#d68910', obj.stock)
        return format_html('<span style="color:{};">{} ({})</span>', '#1e8449', 'In stock', obj.stock)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in formset.deleted_objects:
            obj.delete()
        for instance in instances:
            if isinstance(instance, ProductGallery):
                instance.product = form.instance.product
                instance.color = form.instance
                if not instance.pk and ProductGallery.objects.filter(
                    product=instance.product, color=instance.color, image=instance.image
                ).exists():
                    continue
            instance.save()
        formset.save_m2m()

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        recalc_product_stock(obj.product_id)   # keep the product total equal to the sum of its colours

    def delete_model(self, request, obj):
        product_id = obj.product_id
        super().delete_model(request, obj)
        recalc_product_stock(product_id)

    def delete_queryset(self, request, queryset):
        product_ids = set()
        for obj in queryset:
            product_ids.add(obj.product_id)
            obj.delete()
        for product_id in product_ids:
            recalc_product_stock(product_id)


# --- CATEGORY ---
@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    change_list_template = "admin/store/category/change_list.html"
    list_display = ['name', 'parent', 'slug', 'keywords', 'order', 'product_count']
    list_filter = ['parent']
    list_editable = ['parent', 'order']
    search_fields = ['name', 'slug', 'keywords']
    # Automatically fills out the slug field based on the category name
    prepopulated_fields = {'slug': ('name',)}

    @admin.display(description='Active Products')
    def product_count(self, obj):
        direct = obj.products.filter(is_active=True).count()
        tagged = obj.tagged_products.filter(is_active=True).count()
        return direct + tagged

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        if 'parent' in request.GET:
            initial['parent'] = request.GET['parent']
        return initial

    def get_urls(self):
        from django.urls import path
        urls = super().get_urls()
        custom_urls = [
            path(
                'quick-add/',
                self.admin_site.admin_view(self.quick_add_view),
                name='store_category_quick_add',
            ),
        ]
        return custom_urls + urls

    def quick_add_view(self, request):
        from django.http import JsonResponse, HttpResponseRedirect
        from django.utils.text import slugify

        if request.method != 'POST':
            return HttpResponseRedirect(reverse('admin:store_category_changelist'))

        name = request.POST.get('name', '').strip()
        parent_id = request.POST.get('parent')
        raw_slug = request.POST.get('slug', '').strip()
        keywords = request.POST.get('keywords', '').strip()
        order_val = request.POST.get('order', '0').strip()

        is_ajax = (
            request.headers.get('x-requested-with') == 'XMLHttpRequest' or
            'application/json' in request.headers.get('accept', '')
        )

        if not name:
            if is_ajax:
                return JsonResponse({'success': False, 'error': 'Category name is required.'}, status=400)
            messages.error(request, 'Category name is required.')
            return HttpResponseRedirect(reverse('admin:store_category_changelist'))

        parent = None
        if parent_id:
            try:
                parent = Category.objects.get(pk=parent_id)
            except Category.DoesNotExist:
                if is_ajax:
                    return JsonResponse({'success': False, 'error': 'Selected parent category does not exist.'}, status=400)
                messages.error(request, 'Selected parent category does not exist.')
                return HttpResponseRedirect(reverse('admin:store_category_changelist'))

        # Generate unique slug
        base_slug = slugify(raw_slug) if raw_slug else slugify(name)
        if not base_slug:
            base_slug = 'category'
        unique_slug = base_slug
        counter = 1
        while Category.objects.filter(slug=unique_slug).exists():
            unique_slug = f"{base_slug}-{counter}"
            counter += 1

        try:
            order = int(order_val)
        except ValueError:
            order = 0

        new_cat = Category.objects.create(
            name=name,
            slug=unique_slug,
            parent=parent,
            keywords=keywords,
            order=order
        )

        if is_ajax:
            return JsonResponse({
                'success': True,
                'id': new_cat.id,
                'name': new_cat.name,
                'slug': new_cat.slug,
                'parent_id': parent.id if parent else None,
                'parent_name': parent.name if parent else None,
                'keywords': new_cat.keywords,
                'order': new_cat.order,
                'edit_url': reverse('admin:store_category_change', args=[new_cat.id]),
                'delete_url': reverse('admin:store_category_delete', args=[new_cat.id]),
            })

        parent_label = f" under {parent.name}" if parent else ""
        messages.success(request, f'Sub-category "{new_cat.name}"{parent_label} was created successfully!')
        return HttpResponseRedirect(reverse('admin:store_category_changelist'))

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}

        # Fetch all main categories (parent is null)
        main_categories = list(
            Category.objects.filter(parent__isnull=True)
            .prefetch_related('subcategories', 'products', 'tagged_products')
            .order_by('order', 'id')
        )

        icon_map = {
            'earring': '💎',
            'necklace': '📿',
            'ring': '💍',
            'bracelet': '✨',
        }

        color_theme_map = {
            'earring': {'border': '#6366f1', 'bg': '#eef2ff', 'badge': '#4338ca'},
            'necklace': {'border': '#059669', 'bg': '#ecfdf5', 'badge': '#047857'},
            'ring': {'border': '#d97706', 'bg': '#fffbeb', 'badge': '#b45309'},
            'bracelet': {'border': '#ec4899', 'bg': '#fdf2f8', 'badge': '#be185d'},
        }

        category_tree = []
        total_subcategories = 0
        total_products = 0

        for main in main_categories:
            direct_prods = main.products.filter(is_active=True).count()
            total_products += direct_prods
            subs = list(main.subcategories.all().order_by('order', 'name'))
            total_subcategories += len(subs)

            sub_items = []
            for s in subs:
                s_direct = s.products.filter(is_active=True).count()
                s_tagged = s.tagged_products.filter(is_active=True).count()
                prod_count = s_direct + s_tagged
                kw_list = [k.strip() for k in s.keywords.split(',') if k.strip()] if s.keywords else []

                sub_items.append({
                    'id': s.id,
                    'name': s.name,
                    'slug': s.slug,
                    'keywords': s.keywords,
                    'keyword_list': kw_list,
                    'order': s.order,
                    'product_count': prod_count,
                    'edit_url': reverse('admin:store_category_change', args=[s.id]),
                    'delete_url': reverse('admin:store_category_delete', args=[s.id]),
                })

            icon = '🏷️'
            theme = {'border': '#64748b', 'bg': '#f8fafc', 'badge': '#475569'}
            slug_lower = (main.slug or '').lower()
            name_lower = (main.name or '').lower()

            for key, ico in icon_map.items():
                if key in slug_lower or key in name_lower:
                    icon = ico
                    break

            for key, th in color_theme_map.items():
                if key in slug_lower or key in name_lower:
                    theme = th
                    break

            category_tree.append({
                'id': main.id,
                'name': main.name,
                'slug': main.slug,
                'icon': icon,
                'theme': theme,
                'order': main.order,
                'product_count': direct_prods,
                'subcategories': sub_items,
                'sub_count': len(sub_items),
                'edit_url': reverse('admin:store_category_change', args=[main.id]),
                'delete_url': reverse('admin:store_category_delete', args=[main.id]),
                'add_sub_url': f"{reverse('admin:store_category_add')}?parent={main.id}",
            })

        extra_context['category_tree'] = category_tree
        extra_context['total_main_categories'] = len(main_categories)
        extra_context['total_subcategories'] = total_subcategories
        extra_context['tree_total_products'] = total_products
        extra_context['all_main_categories'] = [{'id': m.id, 'name': m.name} for m in main_categories]

        return super().changelist_view(request, extra_context=extra_context)


# --- PRODUCT ---
class StockStatusFilter(admin.SimpleListFilter):
    """Sidebar filter: In stock / Low stock / Out of stock."""
    title = 'stock status'
    parameter_name = 'stock_status'

    def lookups(self, request, model_admin):
        return [
            ('in', 'In stock'),
            ('low', f'Low stock (1-{Product.LOW_STOCK_THRESHOLD})'),
            ('out', 'Out of stock'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'in':
            return queryset.filter(stock__gt=0)
        if self.value() == 'low':
            return queryset.filter(stock__gt=0, stock__lte=Product.LOW_STOCK_THRESHOLD)
        if self.value() == 'out':
            return queryset.filter(stock=0)
        return queryset


class MainCollectionFilter(admin.SimpleListFilter):
    """Sidebar filter: All Earrings, All Necklaces, All Rings, All Bracelets (includes sub-categories)."""
    title = 'collection (all)'
    parameter_name = 'collection'

    def lookups(self, request, model_admin):
        roots = Category.objects.filter(parent__isnull=True).exclude(slug__icontains='test').order_by('order', 'id')
        return [(c.slug, f'All {c.name}') for c in roots]

    def queryset(self, request, queryset):
        val = self.value()
        if not val:
            return queryset
        return queryset.filter(
            Q(category__slug=val)
            | Q(category__parent__slug=val)
            | Q(sub_categories__slug=val)
            | Q(sub_categories__parent__slug=val)
        ).distinct()


class ProductAdminForm(forms.ModelForm):
    occasions_list = forms.MultipleChoiceField(
        choices=Product.OCCASION_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Occasions (Faceted Filter)',
        help_text='Select one or more occasions. Leave blank for smart auto-matching.'
    )
    metal_finish_list = forms.MultipleChoiceField(
        choices=Product.METAL_FINISH_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Metal / Finish (Faceted Filter)',
        help_text='Select one or more metal/finish types. Leave blank for smart auto-matching.'
    )

    direct_image_public_id = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    direct_video_public_id = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    # Pick-from-a-list fields: no spelling mistakes. "+ Add new..." opens a small box; the spelling is tidied automatically.
    product_type = forms.ChoiceField(required=False, label='Product type',
                                     help_text='Pick the main type. Use "+ Add new..." only for a truly new kind of product.')
    product_type_new = forms.CharField(required=False, max_length=120, label='New product type')
    brand = forms.ChoiceField(required=False, label='Brand', disabled=True,
                              help_text='Fixed: all products are MAPSCART.')   # shown, but cannot be changed

    NEW_VALUE = '__new__'
    STANDARD_PRODUCT_TYPES = ['Necklace', 'Earrings', 'Bracelet', 'Ring', 'Jewellery Set']
    DEFAULT_BRAND = 'MAPSCART'

    class Meta:
        model = Product
        fields = [
            'category', 'sub_categories', 'title', 'brand', 'product_type', 'sku', 'description',
            'mrp', 'price', 'stock', 'image', 'direct_image_public_id', 'video', 'direct_video_public_id', 'is_active', 'is_trending', 'show_preview_video',
            'offer_type', 'offer_partner_product',
            'weight_grams', 'weight_hint', 'dimensions', 'dimensions_hint',
            'closure_type', 'closure_hint', 'finish_plating', 'finish_hint', 'pair_with',
            'occasions_list', 'metal_finish_list',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Dynamically load filter options created in Admin -> Product Filters
        try:
            occ_qs = list(FilterOption.objects.filter(filter_type='occasion', is_active=True).values_list('slug', 'name'))
            if occ_qs:
                self.fields['occasions_list'].choices = occ_qs
            met_qs = list(FilterOption.objects.filter(filter_type='metal', is_active=True).values_list('slug', 'name'))
            if met_qs:
                self.fields['metal_finish_list'].choices = met_qs
        except Exception:
            pass
        self._pick_values = {}
        values = self._pick_list('product_type', self.STANDARD_PRODUCT_TYPES)
        self._pick_values['product_type'] = values
        self.fields['product_type'].choices = [('', '--- Select ---')] + [(v, v) for v in values] + [(self.NEW_VALUE, '+ Add new...')]
        self.fields['brand'].choices = [(self.DEFAULT_BRAND, self.DEFAULT_BRAND)]
        self.initial['brand'] = self.DEFAULT_BRAND          # every product is MAPSCART; old spellings are fixed on save
        if 'description' in self.fields:
            self.fields['description'].widget.attrs.update({'rows': 5})   # was 10 lines tall
        if 'sub_categories' in self.fields:
            self.fields['sub_categories'].widget = forms.CheckboxSelectMultiple()
            self.fields['sub_categories'].queryset = Category.objects.filter(parent__isnull=False).select_related('parent').order_by('parent__order', 'order', 'name')
            self.fields['sub_categories'].help_text = 'Tick all sub-categories / styles this product belongs to.'
        if 'offer_partner_product' in self.fields and self.instance and self.instance.pk:
            self.fields['offer_partner_product'].queryset = Product.objects.exclude(pk=self.instance.pk)
        if 'video' in self.fields:
            self.fields['video'].help_text = (
                "Upload a product video clip (MP4). To delete/remove the current video, tick the <b>Clear</b> checkbox above and save, "
                "or click the red <b>Delete Video Clip</b> button below."
            )
        if self.instance and self.instance.pk:
            if self.instance.occasions:
                self.fields['occasions_list'].initial = [
                    x.strip() for x in self.instance.occasions.split(',') if x.strip()
                ]
            if self.instance.metal_finish:
                self.fields['metal_finish_list'].initial = [
                    x.strip() for x in self.instance.metal_finish.split(',') if x.strip()
                ]

    def _pick_list(self, name, standard):
        """Standard values first, then every value already used by a product (no duplicates, ignoring capitals).
        The value this product already has is always kept, so editing never wipes it."""
        try:
            used = [v for v in Product.objects.exclude(**{name: ''}).values_list(name, flat=True).distinct() if v]
        except Exception:
            used = []
        current = getattr(self.instance, name, '') if self.instance is not None else ''
        out, seen = [], set()
        for v in list(standard) + sorted(used, key=lambda x: x.lower()) + ([current] if current else []):
            if v.lower() not in seen:
                seen.add(v.lower())
                out.append(v)
        if current and current not in out:        # same word, different capitals: keep the saved spelling selectable
            out.append(current)
        return out

    def _resolve_pick(self, cleaned, name):
        value = cleaned.get(name) or ''
        if value == self.NEW_VALUE:
            new = ' '.join((cleaned.get(name + '_new') or '').split())
            if not new:
                self.add_error(name + '_new', 'Type the new name here, or pick one from the list.')
                return
            if name == 'product_type':
                new = new.title()
            same = next((v for v in self._pick_values.get(name, []) if v.lower() == new.lower()), None)
            value = same or new                    # an existing spelling always wins
        cleaned[name] = value

    def clean(self):
        cleaned = super().clean()
        self._resolve_pick(cleaned, 'product_type')
        cleaned['brand'] = self.DEFAULT_BRAND
        cat, subs = cleaned.get('category'), cleaned.get('sub_categories')
        if cat is not None and subs:
            root = cat.parent if cat.parent_id else cat
            wrong = [s.name for s in subs if (s.parent_id or s.pk) != root.pk]
            if wrong:
                self.add_error('sub_categories', f"These styles belong to a different main category than '{root.name}': {', '.join(wrong)}. Untick them (a piece can only be in one main category).")
        price, mrp = cleaned.get('price'), cleaned.get('mrp')
        if price is not None and price <= 0:
            self.add_error('price', 'Selling price must be more than 0.')
        elif price is not None and mrp not in (None, '') and mrp < price:
            self.add_error('mrp', 'MRP (the crossed-out price) cannot be lower than the selling price.')
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.occasions = ','.join(self.cleaned_data.get('occasions_list') or [])[:255]
        instance.metal_finish = ','.join(self.cleaned_data.get('metal_finish_list') or [])[:255]

        # Direct Cloudinary image upload (bypasses Vercel 4.5MB limit)
        direct_img_pid = (self.cleaned_data.get('direct_image_public_id') or '').strip()[:255]
        if direct_img_pid:
            if instance.image and str(instance.image) != direct_img_pid:
                try:
                    instance.image.delete(save=False)
                except Exception:
                    pass
            instance.image.name = direct_img_pid

        # Direct Cloudinary upload (bypasses Vercel 4.5MB limit)
        direct_public_id = (self.cleaned_data.get('direct_video_public_id') or '').strip()[:255]
        if direct_public_id:
            if instance.video and str(instance.video) != direct_public_id:
                try:
                    instance.video.delete(save=False)
                except Exception:
                    pass
            instance.video.name = direct_public_id
        # If user checked "Clear" for video
        elif self.cleaned_data.get('video') is False:
            if instance.video:
                try:
                    instance.video.delete(save=False)
                except Exception:
                    pass
            instance.video = None

        if commit:
            instance.save()
            self.save_m2m()
        return instance


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    change_form_template = 'admin/store/product/change_form.html'
    save_on_top = True
    list_display = ['title', 'sku', 'category', 'brand', 'product_type', 'mrp', 'price', 'stock', 'stock_status', 'is_active', 'is_trending', 'show_preview_video', 'bogo_offer_names', 'created']
    list_filter = [MainCollectionFilter, StockStatusFilter, 'is_trending', 'show_preview_video', 'category', 'offer_type', 'product_type', 'is_active']
    # Quick-edit prices and stock straight from the list page
    list_editable = ['mrp', 'price', 'stock', 'is_active', 'is_trending', 'show_preview_video']
    search_fields = ['title', 'sku', 'brand', 'product_type']
    filter_horizontal = ['pair_with']
    inlines = [ProductGalleryInline]
    actions = ['remove_video_action']

    class Media:
        # admin_product_tabs.js turns the long form into tabs (Basics, Price & stock, Photos, Colours ...)
        js = ('store/js/admin_prevent_double_submit.js', 'store/js/admin_product_tabs.js', 'store/js/admin_new_choice.js')

    fieldsets = (
        ('Basic Details', {
            'fields': ('title', 'description', ('category', 'brand'), ('product_type', 'product_type_new', 'sku'), 'sub_categories',
                       ('is_active', 'is_trending')),
        }),
        ('Price & Stock', {
            'fields': (('mrp', 'price', 'stock'),),
        }),
        ('Photos & Video', {
            'fields': ('image', 'direct_image_public_id', 'video', 'direct_video_public_id', 'video_player_preview', 'show_preview_video'),
        }),
        ('Product Offer (Select One Offer for This Product)', {
            'fields': (('offer_type', 'offer_partner_product'),),
            'description': (
                'Choose one offer for this product:<br>'
                '• <b>Offer 1 (Buy 1 Get 1 Free)</b>: Customer purchases 1, gets the 2nd item FREE (same product, or Partner Product Y if chosen).<br>'
                '• <b>Offer 2 (Buy 1 Get 10% Off on 2nd Item)</b>: 1st item full price, 2nd item 10% off.<br>'
                '• <b>Offer 3 (Buy 2 Get 10% Off)</b>: Buying 2+ quantities applies 10% off the total price of both.<br>'
                '• <b>Offer 4 (Cross-Product Purchase Offer)</b>: When both this product (X) and Partner Product (Y) are in cart, 10% off BOTH!'
            ),
        }),
        ('Occasion & Style Facets (Storefront Filters)', {
            'fields': ('occasions_list', 'metal_finish_list'),
            'description': (
                'Tick which filters this product belongs to (leave unticked for smart auto-matching). '
                '<a href="/admin/store/filteroption/add/" target="_blank" '
                'style="display:inline-block;margin-left:8px;padding:3px 10px;background:#2563EB;color:#fff;border-radius:6px;font-weight:600;text-decoration:none;">'
                '+ Add New Filter</a>'
            ),
        }),
        ('Jewellery Specifications & Cross-Sell', {
            'fields': (
                ('weight_grams', 'weight_hint'),
                ('dimensions', 'dimensions_hint'),
                ('closure_type', 'closure_hint'),
                ('finish_plating', 'finish_hint'),
                'pair_with',
            ),
            'description': 'Customize the Jewellery Specifications box shown on the product page. Leave blank to use smart category defaults.',
        }),
    )
    readonly_fields = ['video_player_preview']

    @admin.display(description='Video Preview & Management')
    def video_player_preview(self, obj):
        v_url = obj.video_url if obj else ''
        if obj and v_url:
            delete_url = reverse('admin:store_product_delete_video', args=[obj.pk])
            return format_html(
                '<div style="display:flex; flex-direction:column; gap:10px; max-width:340px;">'
                '<video src="{}" style="max-height: 220px; max-width: 320px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.15);" controls playsinline></video>'
                '<div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">'
                '<a href="{}" class="button" onclick="return confirm(\'Are you sure you want to delete this video clip from this product?\');" '
                'style="background:#dc2626 !important; color:#ffffff !important; font-weight:700; padding:8px 16px; border-radius:8px; text-decoration:none; display:inline-flex; align-items:center; gap:6px; font-size:13px; border:none; cursor:pointer; box-shadow:0 2px 6px rgba(220,38,38,0.3);">'
                '🗑️ Delete Video Clip</a>'
                '<span style="font-size:12px; color:#6b7280;">Click to remove this video from Cloudinary & product</span>'
                '</div>'
                '</div>',
                v_url,
                delete_url
            )
        variant_videos = obj.preview_video_urls if (obj and obj.pk) else []
        if variant_videos:
            return format_html(
                '<div style="display:flex; flex-direction:column; gap:8px; max-width:340px;">'
                '<video src="{}" style="max-height: 180px; max-width: 300px; border-radius: 10px; box-shadow: 0 3px 10px rgba(0,0,0,0.12);" controls playsinline></video>'
                '<span style="font-size:12px; color:#475569;">Active product card preview (from Colour Variant video). Upload above to set a main product video instead.</span>'
                '</div>',
                variant_videos[0],
            )
        return mark_safe(
            '<span style="color:#6b7280; font-size:13px;">No video uploaded yet. Choose an MP4 / video file above and save to add one.</span>'
        )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'cloudinary-video-signature/',
                self.admin_site.admin_view(self.get_cloudinary_video_signature),
                name='store_product_cloudinary_video_signature'
            ),
            path(
                'cloudinary-image-signature/',
                self.admin_site.admin_view(self.get_cloudinary_image_signature),
                name='store_product_cloudinary_image_signature'
            ),
            path(
                '<int:product_id>/save-video/',
                self.admin_site.admin_view(self.save_product_video),
                name='store_product_save_video'
            ),
            path(
                '<int:product_id>/delete-video/',
                self.admin_site.admin_view(self.delete_product_video),
                name='store_product_delete_video'
            ),
            path(
                'color/<int:color_id>/save-video/',
                self.admin_site.admin_view(self.save_color_video),
                name='store_color_save_video'
            ),
            path(
                'color/<int:color_id>/delete-video/',
                self.admin_site.admin_view(self.delete_color_video),
                name='store_color_delete_video'
            ),
        ]
        return custom_urls + urls

    def save_product_video(self, request, product_id):
        if request.method != 'POST':
            return JsonResponse({'error': 'POST required'}, status=405)
        product = get_object_or_404(Product, pk=product_id)
        public_id = ''
        if request.content_type == 'application/json':
            try:
                body = json.loads(request.body.decode('utf-8'))
                public_id = (body.get('public_id') or '').strip()
            except Exception:
                pass
        if not public_id:
            public_id = (request.POST.get('public_id') or '').strip()
        if not public_id:
            return JsonResponse({'error': 'No public_id provided'}, status=400)

        if product.video and str(product.video) != public_id:
            try:
                product.video.delete(save=False)
            except Exception:
                pass
        product.video.name = public_id
        product.save(update_fields=['video'])
        return JsonResponse({
            'success': True,
            'product_id': product.pk,
            'video_url': product.video.url,
            'public_id': public_id,
            'delete_url': reverse('admin:store_product_delete_video', args=[product.pk]),
            'message': f'Video clip successfully saved to "{product.title}".'
        })

    def save_color_video(self, request, color_id):
        if request.method != 'POST':
            return JsonResponse({'error': 'POST required'}, status=405)
        color = get_object_or_404(ProductColor, pk=color_id)
        public_id = ''
        if request.content_type == 'application/json':
            try:
                body = json.loads(request.body.decode('utf-8'))
                public_id = (body.get('public_id') or '').strip()
            except Exception:
                pass
        if not public_id:
            public_id = (request.POST.get('public_id') or '').strip()
        if not public_id:
            return JsonResponse({'error': 'No public_id provided'}, status=400)

        if color.video and str(color.video) != public_id:
            try:
                color.video.delete(save=False)
            except Exception:
                pass
        color.video.name = public_id
        color.save(update_fields=['video'])
        return JsonResponse({
            'success': True,
            'color_id': color.pk,
            'video_url': color.video.url,
            'public_id': public_id,
            'message': f'Video clip saved to color "{color.name}".'
        })

    def delete_color_video(self, request, color_id):
        if request.method != 'POST':
            return JsonResponse({'error': 'POST required'}, status=405)
        color = get_object_or_404(ProductColor, pk=color_id)
        if color.video:
            try:
                color.video.delete(save=False)
            except Exception as e:
                logger.warning("Error deleting color video: %s", e)
            color.video = None
            color.save(update_fields=['video'])
        return JsonResponse({
            'success': True,
            'color_id': color.pk,
            'message': f'Video clip removed from color "{color.name}".'
        })

    def get_cloudinary_video_signature(self, request):
        if not request.user.is_staff:
            return JsonResponse({'error': 'Unauthorized'}, status=403)
        creds = video_storage.get_credentials()
        cloud_name = creds.get('cloud_name')
        api_key = creds.get('api_key')
        api_secret = creds.get('api_secret')

        if not cloud_name or not api_key or not api_secret:
            return JsonResponse({'error': 'Cloudinary video credentials not configured'}, status=500)

        timestamp = int(time.time())
        params = {
            'folder': 'videos',
            'timestamp': timestamp,
        }
        signature = cloudinary.utils.api_sign_request(params, api_secret)
        return JsonResponse({
            'cloud_name': cloud_name,
            'api_key': api_key,
            'timestamp': timestamp,
            'folder': 'videos',
            'signature': signature,
        })

    def get_cloudinary_image_signature(self, request):
        if not request.user.is_staff:
            return JsonResponse({'error': 'Unauthorized'}, status=403)
        from django.conf import settings
        creds = getattr(settings, 'CLOUDINARY_STORAGE', {}) or {}
        cloud_name = creds.get('CLOUD_NAME')
        api_key = creds.get('API_KEY')
        api_secret = creds.get('API_SECRET')
        if not cloud_name or not api_key or not api_secret:
            return JsonResponse({'error': 'Cloudinary image credentials not configured'}, status=500)

        timestamp = int(time.time())
        target = (request.GET.get('target') or 'variant').strip().lower()
        folder_map = {
            'main': 'media/images',
            'gallery': 'media/images/gallery',
            'variant': 'media/products/variants',
        }
        folder = folder_map.get(target, 'media/products/variants')
        params = {
            'folder': folder,
            'timestamp': timestamp,
        }
        signature = cloudinary.utils.api_sign_request(params, api_secret)
        return JsonResponse({
            'cloud_name': cloud_name,
            'api_key': api_key,
            'timestamp': timestamp,
            'folder': folder,
            'signature': signature,
        })

    def delete_product_video(self, request, product_id):
        product = get_object_or_404(Product, pk=product_id)
        if product.video:
            try:
                product.video.delete(save=False)
            except Exception as e:
                logger.warning("Error deleting video from storage: %s", e)
            product.video = None
            product.save(update_fields=['video'])
            self.message_user(request, f'Video clip successfully deleted from "{product.title}".', messages.SUCCESS)
        else:
            self.message_user(request, f'"{product.title}" has no video clip to delete.', messages.INFO)
        return redirect('admin:store_product_change', product_id)

    @admin.action(description='🗑️ Remove video clip from selected products')
    def remove_video_action(self, request, queryset):
        count = 0
        for product in queryset.filter(video__isnull=False).exclude(video=''):
            try:
                product.video.delete(save=False)
            except Exception:
                pass
            product.video = None
            product.save(update_fields=['video'])
            count += 1
        self.message_user(request, f'Video clip successfully removed from {count} product(s).', messages.SUCCESS)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('bogo_offers')

    @admin.display(description='Free gift offer')
    def bogo_offer_names(self, obj):
        offers = list(obj.bogo_offers.all())
        if not offers:
            # One click: opens the offer form with this product already selected as the main product
            return format_html('<a href="{}?main_product={}">+ Set up free gift</a>',
                               reverse('admin:store_bogooffer_add'), obj.pk)
        return format_html_join(
            ', ', '<a href="{}">{} ({})</a>',
            ((reverse('admin:store_bogooffer_change', args=[o.pk]), o.name, o.status()) for o in offers))

    @admin.display(description='Status', ordering='stock')
    def stock_status(self, obj):
        if obj.stock <= 0:
            return format_html('<b style="color:{};">{}</b>', '#c0392b', 'Out of stock')
        if obj.is_low_stock:
            return format_html('<b style="color:{};">Low ({})</b>', '#d68910', obj.stock)
        return format_html('<span style="color:{};">{}</span>', '#1e8449', 'In stock')

    def get_inline_instances(self, request, obj=None):
        try:
            from django.db import connection
            tables = connection.introspection.table_names()
        except Exception:
            tables = []

        inline_instances = []
        for inline_class in self.inlines:
            inline = inline_class(self.model, self.admin_site)
            # If a model's table has not been created yet in the database, don't crash the change form
            if tables and inline.model._meta.db_table not in tables:
                continue
            inline_instances.append(inline)
        return inline_instances

    @staticmethod
    def _variants_from_posted_payload(payload_raw, existing_variants=None):
        """Preserve unsaved variant edits (including uploaded video_public_id & show_preview_video) on validation error."""
        try:
            posted = json.loads(payload_raw)
        except Exception:
            return existing_variants
        if not isinstance(posted, list):
            return existing_variants
        existing_by_id = {v.get('id'): v for v in (existing_variants or []) if v.get('id')}
        merged = []
        for item in posted:
            if not isinstance(item, dict) or item.get('delete'):
                continue
            vid = item.get('id')
            if not isinstance(vid, (int, str)):
                vid = None
            base = dict(existing_by_id.get(vid, {}))
            v_pid = str(item.get('video_public_id') or '').strip()
            v_del = bool(item.get('video_deleted', False))
            if v_del:
                v_url = ''
                v_pid = ''
            elif v_pid:
                if v_pid == base.get('video_public_id') and base.get('video_url'):
                    v_url = base['video_url']
                else:
                    try:
                        v_url = video_storage.url(v_pid)
                    except Exception:
                        v_url = ''
            else:
                v_url = base.get('video_url', '') if not v_del else ''
            merged.append({
                'id': vid,
                'name': item.get('name', ''),
                'hex_code': item.get('hex_code') or '#D4AF37',
                'sku': item.get('sku', ''),
                'price': item.get('price', ''),
                'mrp': item.get('mrp', ''),
                'special_offer_price': item.get('special_offer_price', ''),
                'stock': item.get('stock', 0),
                'is_available': bool(item.get('is_available', True)),
                'show_preview_video': bool(item.get('show_preview_video', False)),
                'video_url': v_url,
                'video_public_id': v_pid,
                'video_deleted': v_del,
                'gallery': base.get('gallery', []),
            })
        return merged

    def add_view(self, request, form_url='', extra_context=None):
        extra_context = extra_context or {}
        if request.method == 'POST' and request.POST.get('product_variants_payload'):
            merged = self._variants_from_posted_payload(request.POST.get('product_variants_payload'), [])
            extra_context['existing_variants_json'] = json.dumps(merged or [])
        else:
            extra_context['existing_variants_json'] = '[]'
        return super().add_view(request, form_url, extra_context)

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = extra_context or {}
        try:
            from django.db import connection
            tables = connection.introspection.table_names()
            if tables and ProductColor._meta.db_table not in tables:
                messages.warning(
                    request,
                    "Note: Product colour options table is pending migration. "
                    "Run 'python manage.py migrate' in your terminal to enable colour variants."
                )
        except Exception:
            pass

        try:
            obj = self.get_object(request, object_id)
            if obj:
                colors = obj.colors.all().order_by('order', 'id').prefetch_related('gallery_images')
                variants_data = []
                for c in colors:
                    gallery_items = []
                    galleries = list(c.gallery_images.all().order_by('order', 'id'))
                    has_primary = False
                    for g in galleries:
                        if g.image:
                            try:
                                url = g.image.url
                                is_p = bool(g.is_primary)
                                if is_p:
                                    has_primary = True
                                gallery_items.append({
                                    'id': g.id,
                                    'url': url,
                                    'is_primary': is_p,
                                })
                            except Exception:
                                pass
                    if c.image:
                        try:
                            c_url = c.image.url
                            found = any(g['url'] == c_url for g in gallery_items)
                            if not found:
                                pg, _ = ProductGallery.objects.get_or_create(
                                    product=obj,
                                    color=c,
                                    image=c.image,
                                    defaults={'is_primary': not has_primary, 'order': 0}
                                )
                                gallery_items.insert(0, {
                                    'id': pg.id,
                                    'url': c_url,
                                    'is_primary': not has_primary,
                                })
                                if not has_primary:
                                    has_primary = True
                        except Exception:
                            pass

                    if gallery_items and not has_primary:
                        gallery_items[0]['is_primary'] = True

                    variants_data.append({
                        'id': c.id,
                        'name': c.name,
                        'hex_code': c.hex_code or '#D4AF37',
                        'sku': c.sku or '',
                        'price': str(c.price) if c.price is not None else '',
                        'mrp': str(c.mrp) if c.mrp is not None else '',
                        'special_offer_price': str(c.special_offer_price) if c.special_offer_price is not None else '',
                        'stock': c.stock,
                        'is_available': c.is_available,
                        'show_preview_video': c.show_preview_video,
                        'video_url': c.video.url if c.video else '',
                        'video_public_id': str(c.video) if c.video else '',
                        'gallery': gallery_items,
                    })
                if request.method == 'POST' and request.POST.get('product_variants_payload'):
                    variants_data = self._variants_from_posted_payload(
                        request.POST.get('product_variants_payload'), variants_data
                    )
                extra_context['existing_variants_json'] = json.dumps(variants_data)
        except Exception as e:
            logger.exception("Error preparing variants for change_view: %s", e)
            extra_context['existing_variants_json'] = '[]'

        return super().change_view(request, object_id, form_url, extra_context)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        product = form.instance

        payload_raw = request.POST.get('product_variants_payload')
        if not payload_raw:
            return

        try:
            variants = json.loads(payload_raw)
        except Exception:
            return

        if not isinstance(variants, list):
            return

        created_or_updated_colors = []
        for idx, v_data in enumerate(variants):
            if not isinstance(v_data, dict):
                continue

            v_id = v_data.get('id')
            is_deleted = bool(v_data.get('delete', False))

            color_obj = None
            if v_id:
                try:
                    color_obj = ProductColor.objects.filter(pk=v_id, product=product).first()
                except Exception:
                    color_obj = None

            if is_deleted:
                if color_obj:
                    color_obj.delete()
                continue

            name = (v_data.get('name') or '').strip()[:60]
            if not name:
                continue

            if not color_obj:
                color_obj = ProductColor.objects.filter(product=product, name__iexact=name).first()
            elif ProductColor.objects.filter(product=product, name__iexact=name).exclude(pk=color_obj.pk).exists():
                messages.warning(
                    request,
                    f"Skipped renaming colour variant to '{name}' because another variant with that name already exists."
                )
                name = color_obj.name

            sku = str(v_data.get('sku') or '').strip()[:64]
            hex_code = (str(v_data.get('hex_code') or '').strip() or '#D4AF37')[:20]

            price_val = v_data.get('price')
            if price_val not in (None, '', 'None'):
                try:
                    price = Decimal(str(price_val))
                except Exception:
                    price = None
            else:
                price = None

            mrp_val = v_data.get('mrp')
            if mrp_val not in (None, '', 'None'):
                try:
                    mrp = Decimal(str(mrp_val))
                except Exception:
                    mrp = None
            else:
                mrp = None

            special_price_val = v_data.get('special_offer_price')
            if special_price_val not in (None, '', 'None'):
                try:
                    special_offer_price = Decimal(str(special_price_val))
                except Exception:
                    special_offer_price = None
            else:
                special_offer_price = None

            try:
                stock = int(v_data.get('stock') if v_data.get('stock') not in (None, '') else 0)
            except Exception:
                stock = 0
            if stock < 0:
                stock = 0

            is_available = bool(v_data.get('is_available', True))
            show_preview_video = bool(v_data.get('show_preview_video', False))
            try:
                order = int(v_data.get('order') if v_data.get('order') not in (None, '') else (idx + 1))
            except Exception:
                order = idx + 1

            if color_obj:
                color_obj.name = name
                if sku:
                    color_obj.sku = sku
                color_obj.hex_code = hex_code
                color_obj.price = price
                color_obj.mrp = mrp
                color_obj.special_offer_price = special_offer_price
                color_obj.stock = stock
                color_obj.is_available = is_available
                color_obj.show_preview_video = show_preview_video
                color_obj.order = order
                color_obj.save()
            else:
                color_obj = ProductColor.objects.create(
                    product=product,
                    name=name,
                    sku=sku or None,
                    hex_code=hex_code,
                    price=price,
                    mrp=mrp,
                    special_offer_price=special_offer_price,
                    stock=stock,
                    is_available=is_available,
                    show_preview_video=show_preview_video,
                    order=order,
                )

            # 0. Handle variant video
            v_video_pid = str(v_data.get('video_public_id') or '').strip()[:255]
            v_video_del = bool(v_data.get('video_deleted', False))
            if v_video_pid and str(color_obj.video) != v_video_pid:
                if color_obj.video:
                    try:
                        color_obj.video.delete(save=False)
                    except Exception:
                        pass
                color_obj.video.name = v_video_pid
                color_obj.save(update_fields=['video'])
            elif v_video_del and color_obj.video:
                try:
                    color_obj.video.delete(save=False)
                except Exception:
                    pass
                color_obj.video = None
                color_obj.save(update_fields=['video'])

            # 1. Delete removed gallery images
            deleted_ids = v_data.get('deleted_gallery_ids', [])
            if isinstance(deleted_ids, list) and deleted_ids:
                safe_del_ids = []
                for gid in deleted_ids:
                    try:
                        safe_del_ids.append(int(gid))
                    except (TypeError, ValueError):
                        pass
                if safe_del_ids:
                    ProductGallery.objects.filter(pk__in=safe_del_ids, color=color_obj).delete()

            # 1b. Update ordering of existing gallery images if drag-and-dropped
            gallery_order = v_data.get('gallery_order', [])
            if gallery_order and isinstance(gallery_order, list):
                for pos, g_id in enumerate(gallery_order):
                    try:
                        ProductGallery.objects.filter(pk=int(g_id), color=color_obj).update(order=pos)
                    except Exception:
                        pass

            # 2. Save newly uploaded gallery images (direct Cloudinary public_ids first, then fallback FILES)
            created_new_galleries = []
            uploaded_pids = v_data.get('uploaded_public_ids') or []
            for pid in uploaded_pids:
                pid_str = str(pid or '').strip()
                if not pid_str:
                    continue
                if pid_str.startswith('media/'):
                    pid_str = pid_str[6:]
                pg = ProductGallery(
                    product=product,
                    color=color_obj,
                    is_primary=False,
                    order=10 + len(created_new_galleries),
                )
                pg.image.name = pid_str
                pg.save()
                created_new_galleries.append(pg)

            new_files = request.FILES.getlist(f'variant_images_{idx}')
            for file_obj in new_files:
                pg = ProductGallery.objects.create(
                    product=product,
                    color=color_obj,
                    image=file_obj,
                    is_primary=False,
                    order=10 + len(created_new_galleries),
                )
                created_new_galleries.append(pg)

            # 3. Handle primary image assignment
            primary_choice = v_data.get('primary_image_choice')
            chosen_primary_gallery = None
            if primary_choice:
                if str(primary_choice).startswith('existing:'):
                    try:
                        g_id = int(primary_choice.split(':')[1])
                        chosen_primary_gallery = ProductGallery.objects.filter(pk=g_id, color=color_obj).first()
                    except Exception:
                        pass
                elif str(primary_choice).startswith('new:'):
                    try:
                        f_idx = int(primary_choice.split(':')[1])
                        if 0 <= f_idx < len(created_new_galleries):
                            chosen_primary_gallery = created_new_galleries[f_idx]
                    except Exception:
                        pass

            all_variant_galleries = list(ProductGallery.objects.filter(color=color_obj).order_by('order', 'id'))
            if not chosen_primary_gallery and all_variant_galleries:
                for g in all_variant_galleries:
                    if g.is_primary:
                        chosen_primary_gallery = g
                        break
                if not chosen_primary_gallery:
                    chosen_primary_gallery = all_variant_galleries[0]

            if chosen_primary_gallery:
                ProductGallery.objects.filter(color=color_obj).update(is_primary=False)
                chosen_primary_gallery.is_primary = True
                chosen_primary_gallery.save(update_fields=['is_primary'])
                img_name = str(getattr(chosen_primary_gallery.image, 'name', '') or '')
                if len(img_name) <= 255:
                    color_obj.image = chosen_primary_gallery.image
                    color_obj.save(update_fields=['image'])

            created_or_updated_colors.append(color_obj)

        # 4. Sync product overall stock and main image
        all_colors = product.colors.all()
        if all_colors.exists():
            total_variant_stock = sum(c.stock for c in all_colors if c.is_available)
            product.stock = total_variant_stock
            if (
                not product.image
                and created_or_updated_colors
                and created_or_updated_colors[0].image
                and len(str(getattr(created_or_updated_colors[0].image, 'name', '') or '')) <= 255
            ):
                product.image = created_or_updated_colors[0].image
                product.save(update_fields=['stock', 'image'])
            else:
                product.save(update_fields=['stock'])

    def delete_queryset(self, request, queryset):
        """Ensure each product's delete method and signals run so all Cloudinary images are purged."""
        for obj in queryset:
            obj.delete()


# --- BOGO OFFERS ---
class BogoOfferForm(forms.ModelForm):
    class Meta:
        model = BogoOffer
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        main = cleaned.get('main_product')
        free = cleaned.get('free_products')
        if free is not None and not free:
            self.add_error('free_products', 'Select at least one free product.')
        if main and free and main in free:
            self.add_error('free_products', 'The main product cannot also be its own free gift.')
        return cleaned


@admin.register(BogoOffer)
class BogoOfferAdmin(admin.ModelAdmin):
    """Pick the paid product and which products the customer gets free or at a discount (e.g. Buy Testing1, get ABC 10% off)."""
    form = BogoOfferForm
    list_display = ['name', 'main_product_price', 'gift_choices', 'discount_summary', 'offer_status', 'start_date', 'end_date',
                    'orders_using_offer', 'is_active']
    list_editable = ['is_active']
    list_filter = ['is_active']
    search_fields = ['name', 'main_product__title', 'main_product__sku', 'free_products__title']
    # Searchable boxes: type a product name to find it (much easier than the two-pane list)
    autocomplete_fields = ['main_product', 'free_products']
    readonly_fields = ['usage_report']
    actions = ['enable_offers', 'disable_offers']
    fieldsets = (
        (None, {
            'fields': ('main_product', 'free_products', 'discount_percentage', 'is_active'),
            'description': '<b>Step 1:</b> Choose the main product the customer BUYS.<br>'
                           '<b>Step 2:</b> Choose the second/bundle product(s) that get discounted or free.<br>'
                           '<b>Step 3:</b> Set discount % (100% = Free Gift, 10% = 10% off second product, etc.).',
        }),
        ('More options (optional)', {
            'fields': ('name', 'free_per_main', 'max_free_per_order', 'start_date', 'end_date'),
            'classes': ('collapse',),
        }),
        ('Orders using this offer', {'fields': ('usage_report',), 'classes': ('collapse',)}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('main_product').prefetch_related('free_products', 'order_items')

    @admin.display(description='Main product (price)')
    def main_product_price(self, obj):
        return f"{obj.main_product.title} - \u20b9{obj.main_product.price}"

    @admin.display(description='Second / Bundle product(s)')
    def gift_choices(self, obj):
        return ', '.join(f"{p.title} (\u20b9{p.price})" for p in obj.free_products.all()) or '-'

    @admin.display(description='Discount on 2nd Item')
    def discount_summary(self, obj):
        pct = float(obj.discount_percentage or 100.0)
        if pct >= 100.0:
            return format_html('<span style="background:#dcfce7;color:#166534;padding:3px 8px;border-radius:6px;font-weight:700;">🎁 100% FREE</span>')
        return format_html('<span style="background:#dbeafe;color:#1e40af;padding:3px 8px;border-radius:6px;font-weight:700;">🔥 {}% OFF</span>', int(pct) if pct.is_integer() else pct)

    @admin.display(description='Status')
    def offer_status(self, obj):
        status = obj.status()
        colour = {'Live': '#1e8449', 'Scheduled': '#2874a6'}.get(status, '#c0392b')
        return format_html('<b style="color:{};">{}</b>', colour, status)

    @admin.display(description='Orders')
    def orders_using_offer(self, obj):
        return len({item.order_id for item in obj.order_items.all()})

    @admin.display(description='Recent orders and the free gift chosen')
    def usage_report(self, obj):
        if not obj.pk:
            return 'Save the offer first.'
        gifts = obj.order_items.select_related('product', 'order').order_by('-order_id')[:25]
        if not gifts:
            return 'No orders have used this offer yet.'
        rows = format_html_join(
            '', '<tr><td style="padding:2px 12px 2px 0;"><a href="{}">Order #{}</a></td>'
                '<td style="padding:2px 12px 2px 0;">{}</td><td>{} x {}</td></tr>',
            ((reverse('admin:store_order_change', args=[g.order_id]), g.order_id,
              g.order.full_name, g.quantity, g.product.title) for g in gifts))
        return format_html('<table><tr><th align="left">Order</th><th align="left">Customer</th>'
                           '<th align="left">Free gift chosen</th></tr>{}</table>', rows)

    @admin.action(description='Turn ON selected offers')
    def enable_offers(self, request, queryset):
        done = 0
        for offer in queryset:
            offer.is_active = True
            try:
                offer.clean()   # only one active offer per main product
            except ValidationError as exc:
                self.message_user(request, f'"{offer.name}": {"; ".join(exc.messages)}', messages.ERROR)
                continue
            offer.save()
            done += 1
        if done:
            self.message_user(request, f"{done} offer(s) turned on.", messages.SUCCESS)

    @admin.action(description='Turn OFF selected offers')
    def disable_offers(self, request, queryset):
        self.message_user(request, f"{queryset.update(is_active=False)} offer(s) turned off.", messages.SUCCESS)


# --- PROGRESSIVE QUANTITY / TIERED OFFERS ---
class QuantityOfferForm(forms.ModelForm):
    class Meta:
        model = QuantityOffer
        fields = '__all__'


@admin.register(QuantityOffer)
class QuantityOfferAdmin(admin.ModelAdmin):
    form = QuantityOfferForm
    list_display = [
        'name', 'discount_tiers_summary', 'scope_display', 'status_badge',
        'is_active', 'start_date', 'end_date'
    ]
    list_editable = ['is_active']
    list_filter = ['is_active', 'apply_to_all']
    search_fields = ['name', 'headline', 'badge_text']
    autocomplete_fields = ['products', 'categories']
    actions = ['enable_offers', 'disable_offers']
    fieldsets = (
        ('Offer Details & Messaging', {
            'fields': ('name', 'is_active', 'badge_text', 'headline'),
            'description': 'Configure the promotional name, badge, and headline shown to customers on the storefront.'
        }),
        ('Applicability & Scope', {
            'fields': ('apply_to_all', 'categories', 'products'),
            'description': 'Ticking <b>Apply to all products</b> applies this tiered discount across the entire store. Untick to restrict to selected categories or products.'
        }),
        ('Progressive Tier Discount Percentages', {
            'fields': (
                ('tier_1_discount', 'tier_2_discount'),
                ('tier_3_discount', 'tier_4_discount')
            ),
            'description': (
                '<b>Progressive Discount Rules (Customizable):</b><br>'
                '• <b>1st item:</b> Discount on the 1st unit (default: 0% / full price).<br>'
                '• <b>2nd item:</b> Discount on the 2nd unit (default: 10%).<br>'
                '• <b>3rd item:</b> Discount on the 3rd unit (default: 25%).<br>'
                '• <b>4th item & above:</b> Discount on the 4th unit and all extra units (default: 80%).'
            )
        }),
        ('Schedule (Optional)', {
            'fields': ('start_date', 'end_date'),
            'classes': ('collapse',),
            'description': 'Leave empty for an ongoing offer, or set start and end dates.'
        })
    )

    @admin.display(description='Progressive Tiers')
    def discount_tiers_summary(self, obj):
        return f"1st: {int(obj.tier_1_discount)}% | 2nd: {int(obj.tier_2_discount)}% | 3rd: {int(obj.tier_3_discount)}% | 4th+: {int(obj.tier_4_discount)}%"

    @admin.display(description='Applicability')
    def scope_display(self, obj):
        if obj.apply_to_all:
            return mark_safe('<span style="color:#059669; font-weight:600;"><i class="fas fa-globe"></i> All Products</span>')
        parts = []
        c_count = obj.categories.count()
        p_count = obj.products.count()
        if c_count:
            parts.append(f"{c_count} category(ies)")
        if p_count:
            parts.append(f"{p_count} product(s)")
        return ", ".join(parts) or "None selected"

    @admin.display(description='Status')
    def status_badge(self, obj):
        s = obj.status()
        colour = {'Live': '#1e8449', 'Scheduled': '#2874a6'}.get(s, '#c0392b')
        return format_html('<span style="color:{}; font-weight:700;">{}</span>', colour, s)

    @admin.action(description='Turn ON selected offers')
    def enable_offers(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, f"{count} offer(s) activated.", messages.SUCCESS)

    @admin.action(description='Turn OFF selected offers')
    def disable_offers(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(request, f"{count} offer(s) paused.", messages.SUCCESS)


# --- CART (Registered below with full abandoned cart tracking & WhatsApp follow-up) ---


# --- ORDERS & CHECKOUT ---
class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    # Shows the exact items bought including colour variant & SKU. Read-only so receipts cannot be accidentally altered.
    fields = ['product', 'color', 'sku', 'price', 'quantity', 'is_free_gift', 'bogo_offer']
    readonly_fields = ['product', 'color', 'sku', 'price', 'quantity', 'is_free_gift', 'bogo_offer']
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class OrderEvidenceInline(admin.TabularInline):
    """Proof files for the order (photos / videos / documents). They are added on the Order desk; here the owner can open or remove them."""
    model = OrderEvidence
    extra = 0
    fields = ['open_file', 'kind', 'file_name', 'note', 'uploaded_by', 'created_at']
    readonly_fields = ['open_file', 'kind', 'file_name', 'note', 'uploaded_by', 'created_at']

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='File')
    def open_file(self, obj):
        return format_html('<a href="{}" target="_blank" rel="noopener">Open</a>', obj.url) if obj.pk else '-'


class PaymentStatusFilter(admin.SimpleListFilter):
    """Sidebar filter to find unpaid vs paid orders."""
    title = 'payment'
    parameter_name = 'pay'

    def lookups(self, request, model_admin):
        return [
            ('await', 'Awaiting payment'),
            ('paid', 'Paid'),
        ]

    def queryset(self, request, queryset):
        open_orders = queryset.exclude(status='CANCELLED').filter(is_paid=False)
        if self.value() == 'await':
            return open_orders
        if self.value() == 'paid':
            return queryset.filter(is_paid=True)
        return queryset


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        """Orders are only created by customers at checkout (that is what reserves stock, applies offers and takes payment)."""
        return False

    ordering = ['-id']   # newest order first
    save_on_top = True
    list_per_page = 25
    list_display = [
        'order_id_badge', 'customer_card', 'items_card', 'address_card',
        'amount_card', 'payment_badge', 'payment_state', 'is_paid', 'status', 'tracking_number',
        'whatsapp_customer_action',
    ]
    list_display_links = ['order_id_badge']
    list_editable = ['payment_state', 'status', 'is_paid', 'tracking_number']
    date_hierarchy = 'date_ordered'
    list_filter = [PaymentStatusFilter, 'payment_state', 'status', 'is_paid', 'country', 'city']
    search_fields = ['full_name', 'email', 'mobile_number', 'shipping_address', 'city', 'postal_code', 'id', 'tracking_number']
    inlines = [OrderItemInline, OrderEvidenceInline]
    readonly_fields = ['refund_id', 'discount_amount', 'coupon_code', 'coupon_discount', 'offers_applied', 'screenshot_preview', 'payment_submitted_at', 'whatsapp_customer_action']

    @admin.action(description='Confirm selected payments (CONFIRMED)', permissions=['change'])
    def confirm_payments(self, request, queryset):
        count = 0
        for o in queryset:
            o.is_paid = True
            o.payment_state = 'CONFIRMED'
            o.save()
            count += 1
        self.message_user(request, f"{count} order payment(s) marked CONFIRMED.")

    @admin.action(description='Reject selected payments (REJECTED)', permissions=['change'])
    def reject_payments(self, request, queryset):
        count = 0
        for o in queryset:
            o.is_paid = False
            o.payment_state = 'REJECTED'
            o.save()
            count += 1
        self.message_user(request, f"{count} order payment(s) marked REJECTED.")

    # One list: a second `actions = [...]` assignment used to silently drop the two actions above
    actions = ['confirm_payments', 'reject_payments', 'mark_payment_verified', 'mark_confirmed',
               'mark_shipped', 'mark_delivered', 'print_packing_slips', 'cancel_and_restore_stock']

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('items__product')

    def get_search_results(self, request, queryset, search_term):
        qs, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        extracted_pk = Order.extract_id_from_code(search_term)
        if extracted_pk:
            qs = qs | self.model.objects.filter(pk=extracted_pk)
        return qs, may_have_duplicates

    @admin.display(description='Order ID', ordering='id')
    def order_id_badge(self, obj):
        dt = timezone.localtime(obj.date_ordered).strftime('%d %b, %I:%M %p') if obj.date_ordered else ''
        return format_html(
            '<div style="display:flex;flex-direction:column;gap:2px;white-space:nowrap;">'
            '<span style="background:#1E3A8A;color:#fff;padding:3px 9px;border-radius:999px;font-weight:700;font-size:12px;width:fit-content;letter-spacing:.3px;">{}</span>'
            '<span style="font-size:13px;font-weight:600;color:#3F4650;">{}</span>'
            '</div>',
            obj.order_code, dt
        )

    @admin.display(description='Customer', ordering='full_name')
    def customer_card(self, obj):
        return format_html(
            '<div style="min-width:140px;line-height:1.35;">'
            '<div style="font-weight:700;font-size:13px;">{}</div>'
            '<div style="font-size:13px;font-weight:600;color:#1D4ED8;">📞 {}</div>'
            '<div style="font-size:12.5px;color:#3F4650;word-break:break-all;">{}</div>'
            '</div>',
            obj.full_name, obj.mobile_number or '—', obj.email or ''
        )

    @admin.display(description='Items')
    def items_card(self, obj):
        items = list(obj.items.all())
        if not items:
            return mark_safe('<span style="color:#94a3b8;">0 items</span>')
        lines = []
        for it in items[:3]:
            col = format_html(' <span style="color:#38bdf8;">[{}]</span>', it.color) if it.color else ''
            gift = mark_safe(' <span style="background:#16a34a;color:#fff;padding:1px 5px;border-radius:4px;font-size:10px;">FREE</span>') if it.is_free_gift else ''
            lines.append(format_html('<div style="font-size:12px;line-height:1.35;"><b>{}&times;</b> {}{}{}</div>', it.quantity, it.product.title, col, gift))
        if len(items) > 3:
            lines.append(format_html('<div style="font-size:11px;color:#94a3b8;">+{} more item(s)</div>', len(items) - 3))
        return format_html('<div style="max-width:230px;">{}</div>', mark_safe(''.join(str(x) for x in lines)))

    @admin.display(description='Delivery Address', ordering='city')
    def address_card(self, obj):
        return format_html(
            '<div style="max-width:190px;font-size:12px;line-height:1.35;">'
            '<div>{}</div>'
            '<div style="color:#3F4650;font-size:12.5px;">{}</div>'
            '</div>',
            obj.shipping_address, obj.city_line
        )

    @admin.display(description='Total', ordering='amount_paid')
    def amount_card(self, obj):
        disc = ''
        if obj.discount_amount and obj.discount_amount > 0:
            disc = f'<div style="font-size:11px;color:#22c55e;font-weight:600;">Saved ₹{obj.discount_amount}</div>'
        return format_html(
            '<div style="white-space:nowrap;">'
            '<div style="font-weight:800;font-size:13.5px;">₹{}</div>'
            '{}'
            '</div>',
            obj.amount_paid, mark_safe(disc)
        )

    @admin.display(description='Payment')
    def payment_badge(self, obj):
        st = obj.payment_status
        if st == 'CANCELLED':
            badge = '<span style="background:#334155;color:#cbd5e1;padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700;">CANCELLED</span>'
        elif st == 'CONFIRMED':
            badge = '<span style="background:#166534;color:#dcfce7;padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700;">✅ CONFIRMED</span>'
        elif st == 'REJECTED':
            badge = '<span style="background:#991b1b;color:#fee2e2;padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700;">❌ REJECTED</span>'
        elif st == 'VERIFYING':
            badge = '<span style="background:#92400e;color:#fef3c7;padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700;">🔍 VERIFYING</span>'
        else:
            badge = '<span style="background:#7f1d1d;color:#fee2e2;padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700;">⏳ AWAITING PAYMENT</span>'
        shot = ''
        if obj.payment_screenshot:
            shot = format_html(
                '<div style="margin-top:4px;"><a href="{}" target="_blank" style="font-size:11px;color:#38bdf8;text-decoration:underline;">📷 View Receipt</a></div>',
                obj.payment_screenshot.url
            )
        return format_html('<div style="white-space:nowrap;">{}{}</div>', mark_safe(badge), mark_safe(shot))

    @admin.display(description='WhatsApp Customer')
    def whatsapp_customer_action(self, obj):
        if not obj or not obj.pk:
            return '-'
        digits = ''.join(ch for ch in (obj.mobile_number or '') if ch.isdigit())
        if not digits:
            return mark_safe('<span style="color:#94a3b8;">No mobile</span>')
        phone = '91' + digits if len(digits) == 10 else digits

        if obj.status == 'CANCELLED':      # nothing to tell the customer: show a greyed-out, unclickable label
            return mark_safe(
                '<span title="This order is cancelled" style="background:#E5E7EB;color:#6B7280;padding:5px 10px;border-radius:4px;'
                'font-weight:600;font-size:12px;display:inline-flex;white-space:nowrap;cursor:not-allowed;">&#128683; Cancelled</span>')

        if obj.status == 'SHIPPED':
            if obj.tracking_number:
                msg = (
                    f"Hi {obj.full_name}, great news! ✨\n"
                    f"Your MAPScart order {obj.order_code} has been shipped! 🚀\n\n"
                    f"📦 Tracking Details: {obj.tracking_number}\n\n"
                    f"Your jewellery is on its way. Thank you for shopping with MAPScart! 💎"
                )
                btn_text = "📦 Send Tracking"
                bg = "#059669"
            else:
                msg = (
                    f"Hi {obj.full_name}, your MAPScart order {obj.order_code} has been dispatched! 🚀\n"
                    f"We will share the tracking number shortly."
                )
                btn_text = "🚚 Send Shipped"
                bg = "#0284c7"
        elif obj.is_paid:
            msg = (
                f"Hi {obj.full_name}, thank you! 🎉\n"
                f"Your payment of Rs.{obj.amount_paid} for MAPScart order {obj.order_code} has been verified.\n\n"
                f"We are packing your jewellery with care. We will update you as soon as it ships! ✨"
            )
            btn_text = "✅ Send Paid Confirm"
            bg = "#16a34a"
        else:
            msg = (
                f"Hi {obj.full_name}, this is MAPScart regarding your order {obj.order_code} (Total: Rs.{obj.amount_paid}).\n"
                f"Please let us know if you need any assistance completing your Razorpay payment."
            )
            btn_text = "💬 WhatsApp"
            bg = "#25D366"

        link = f"https://wa.me/{phone}?text={quote(msg)}"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener" style="'
            'background:{};color:#fff;padding:5px 10px;border-radius:4px;font-weight:600;'
            'font-size:12px;text-decoration:none;display:inline-flex;align-items:center;gap:4px;white-space:nowrap;'
            'box-shadow:0 1px 3px rgba(0,0,0,0.12);">'
            '{}</a>',
            link, bg, btn_text
        )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('items__product')

    @admin.display(description='Payment')
    def payment_status(self, obj):
        colour = {
            'CONFIRMED': '#1e8449',
            'VERIFYING': '#d68910',
            'REJECTED': '#dc2626',
            'CANCELLED': '#7f8c8d',
        }.get(obj.payment_status, '#c0392b')
        return format_html('<b style="color:{};">{}</b>', colour, obj.payment_status)

    @admin.display(description='Screenshot')
    def screenshot_link(self, obj):
        if not obj.payment_screenshot:
            return '-'
        return format_html('<a href="{}" target="_blank">View</a>', obj.payment_screenshot.url)

    @admin.display(description='Payment screenshot')
    def screenshot_preview(self, obj):
        if not obj.payment_screenshot:
            return 'Customer has not uploaded a screenshot yet.'
        return format_html('<a href="{0}" target="_blank"><img src="{0}" style="max-height:360px;border-radius:8px;"></a>',
                           obj.payment_screenshot.url)

    @admin.display(description='Total Items')
    def get_total_items(self, obj):
        # Order.items is the related_name defined on OrderItem.order
        return sum(item.quantity for item in obj.items.all())

    @admin.display(description='Purchased Products (SKU)')
    def get_purchased_skus(self, obj):
        return ", ".join(
            f"{item.product.title} (SKU: {item.product.sku})" + (" [FREE GIFT]" if item.is_free_gift else "")
            for item in obj.items.all())

    # --- Stock (and the coupon use) is returned automatically whenever an order becomes Cancelled ---
    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            # Lock the row first so two admins (or a double click) can't both restore the stock
            old_status = (Order.objects.select_for_update().filter(pk=obj.pk)
                          .values_list('status', flat=True).first()) if change else None
            super().save_model(request, obj, form, change)
            if old_status and old_status != 'CANCELLED' and obj.status == 'CANCELLED':
                obj.release_reservations()
                self.message_user(request, f"Order #{obj.pk} cancelled; stock and coupon use restored.", messages.SUCCESS)
            elif old_status == 'CANCELLED' and obj.status != 'CANCELLED':
                self.message_user(
                    request,
                    f"Order #{obj.pk} was re-opened. Stock was NOT deducted again - adjust it manually if needed.",
                    messages.WARNING,
                )

    @admin.action(description='Payment verified: mark as Paid and Confirmed', permissions=['change'])
    def mark_payment_verified(self, request, queryset):
        # save() (not .update()) so payment_state stays in step with is_paid
        count = 0
        for order in queryset.exclude(status='CANCELLED'):
            order.is_paid = True
            order.payment_state = 'CONFIRMED'
            order.status = 'CONFIRMED' if order.status == 'PENDING' else order.status
            order.save()
            count += 1
        self.message_user(request, f"{count} order(s) marked as paid and confirmed.", messages.SUCCESS)

    def _set_status(self, request, queryset, status, label):
        # save() one by one (NOT queryset.update): the customer's e-mail/notification is sent by a save signal
        count = 0
        for order in queryset.exclude(status='CANCELLED').exclude(status=status):
            order.status = status
            order.save()
            count += 1
        self.message_user(request, f"{count} order(s) marked as {label}.", messages.SUCCESS)

    @admin.action(description='Mark selected orders as Confirmed', permissions=['change'])
    def mark_confirmed(self, request, queryset):
        self._set_status(request, queryset, 'CONFIRMED', 'Confirmed')

    @admin.action(description='Mark selected orders as Shipped (customer is e-mailed)', permissions=['change'])
    def mark_shipped(self, request, queryset):
        self._set_status(request, queryset, 'SHIPPED', 'Shipped')

    @admin.action(description='Mark selected orders as Delivered', permissions=['change'])
    def mark_delivered(self, request, queryset):
        self._set_status(request, queryset, 'DELIVERED', 'Delivered')

    @admin.action(description='Print packing slips for selected orders')
    def print_packing_slips(self, request, queryset):
        from django.http import HttpResponseRedirect
        ids = ','.join(str(pk) for pk in queryset.values_list('pk', flat=True)[:60])
        return HttpResponseRedirect(reverse('admin:store_slip') + '?ids=' + ids)

    @admin.action(description='Cancel selected orders and restore stock', permissions=['change'])
    def cancel_and_restore_stock(self, request, queryset):
        count = sum(1 for order in queryset.exclude(status='CANCELLED') if order.cancel())
        self.message_user(request, f"{count} order(s) cancelled; stock and coupon uses restored.", messages.SUCCESS)


# --- CONTACT INQUIRIES ---
@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    list_display = ['name', 'phone', 'email', 'subject', 'created_at']
    search_fields = ['name', 'phone', 'email', 'subject']

    # Read-only so you don't accidentally edit a customer's original message
    readonly_fields = ['name', 'phone', 'email', 'subject', 'message', 'created_at']

# --- PAYMENT SETTINGS (Paytm QR, WhatsApp number) ---
@admin.register(PaymentSettings)
class PaymentSettingsAdmin(admin.ModelAdmin):
    """One page only: upload your Paytm QR and set the WhatsApp number that receives orders."""
    fieldsets = (
        ('Paytm QR code', {'fields': ('paytm_qr', 'payee_name', 'upi_id')}),
        ('Where customers send their order + screenshot', {'fields': ('vendor_whatsapp',)}),
        ('Optional', {'fields': ('extra_instructions',)}),
    )

    def has_add_permission(self, request):
        return not PaymentSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

# --- CART & ABANDONED CART TRACKING ---

class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    fields = ['product_preview', 'product', 'quantity', 'unit_price', 'subtotal_display', 'is_active']
    readonly_fields = ['product_preview', 'unit_price', 'subtotal_display']

    @admin.display(description='Preview')
    def product_preview(self, obj):
        if obj.product and obj.product.image:
            return format_html(
                '<img src="{}" style="width:40px;height:40px;object-fit:cover;border-radius:6px;" />',
                obj.product.image.url
            )
        return "-"

    @admin.display(description='Unit Price')
    def unit_price(self, obj):
        return f"₹{obj.product.price}" if obj.product else "-"

    @admin.display(description='Subtotal')
    def subtotal_display(self, obj):
        return f"₹{obj.sub_total()}" if obj.product else "-"


class CartGiftInline(admin.TabularInline):
    model = CartGift
    extra = 0
    fields = ['product', 'offer', 'quantity']
    readonly_fields = ['product', 'offer', 'quantity']


class CartStatusFilter(admin.SimpleListFilter):
    title = 'Cart Status'
    parameter_name = 'cart_status'

    def lookups(self, request, model_admin):
        return [
            ('abandoned', '🔴 Abandoned (Unpurchased with items)'),
            ('abandoned_phone', '💬 Abandoned with Phone (WhatsApp ready)'),
            ('abandoned_email', '✉️ Abandoned with Email'),
            ('purchased', '🟢 Purchased (Converted to Order)'),
            ('empty', '⚪ Empty Cart'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val == 'abandoned':
            return queryset.filter(is_purchased=False, cartitem__isnull=False).distinct()
        if val == 'abandoned_phone':
            return queryset.filter(is_purchased=False, cartitem__isnull=False).exclude(customer_phone='').distinct()
        if val == 'abandoned_email':
            return queryset.filter(is_purchased=False, cartitem__isnull=False).exclude(customer_email='').distinct()
        if val == 'purchased':
            return queryset.filter(is_purchased=True)
        if val == 'empty':
            return queryset.filter(cartitem__isnull=True)
        return queryset


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = [
        'status_badge',
        'customer_display',
        'contact_display',
        'products_preview',
        'total_items_col',
        'total_value_col',
        'followup_actions',
        'updated_at',
    ]
    list_filter = [CartStatusFilter, 'is_purchased', 'updated_at', 'date_added']
    search_fields = [
        'customer_name', 'customer_phone', 'customer_email',
        'user__username', 'user__first_name', 'user__last_name', 'user__email',
        'cartitem__product__title', 'cart_id',
    ]
    readonly_fields = [
        'cart_id', 'date_added', 'updated_at', 'status_badge',
        'customer_display', 'whatsapp_followup_button', 'total_cart_value_display',
    ]
    inlines = [CartItemInline, CartGiftInline]
    date_hierarchy = 'updated_at'

    fieldsets = (
        ('Customer Details', {
            'fields': ('user', 'customer_name', 'customer_email', 'customer_phone', 'whatsapp_followup_button')
        }),
        ('Cart State & Value', {
            'fields': ('status_badge', 'is_purchased', 'order', 'total_cart_value_display')
        }),
        ('Technical Data', {
            'fields': ('cart_id', 'date_added', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'order').prefetch_related(
            'cartitem_set__product', 'gifts__product'
        )

    @admin.display(description='Status')
    def status_badge(self, obj):
        if obj.is_purchased:
            if obj.order_id:
                order_url = reverse('admin:store_order_change', args=[obj.order_id])
                return format_html(
                    '<a href="{}" style="background:#e6f4ea;color:#137333;padding:4px 8px;border-radius:999px;font-weight:600;text-decoration:none;font-size:11px;">'
                    '🟢 Order #{}</a>',
                    order_url, obj.order_id
                )
            return mark_safe(
                '<span style="background:#e6f4ea;color:#137333;padding:4px 8px;border-radius:999px;font-weight:600;font-size:11px;">'
                '🟢 Purchased</span>'
            )
        
        items_count = obj.total_items()
        if items_count > 0:
            return mark_safe(
                '<span style="background:#fce8e6;color:#c5221f;padding:4px 8px;border-radius:999px;font-weight:700;font-size:11px;">'
                '🔴 Abandoned Cart</span>'
            )
        return mark_safe(
            '<span style="background:#f1f3f4;color:#5f6368;padding:4px 8px;border-radius:999px;font-size:11px;">'
            '⚪ Empty</span>'
        )

    @admin.display(description='Customer')
    def customer_display(self, obj):
        name = obj.customer_name
        if obj.user:
            user_url = reverse('admin:auth_user_change', args=[obj.user_id])
            # format_html escapes the customer's own text, so a name like <script> can never run in the admin
            username_part = format_html('<a href="{}"><b>{}</b></a>', user_url, obj.user.username)
            if name and name.lower() != obj.user.username.lower():
                return format_html('{} <span style="color:#5f6368;">({})</span>', username_part, name)
            return username_part
        if name:
            return format_html('<b>{}</b> <span style="font-size:11px;color:#888;">(Guest)</span>', name)
        return format_html('<span style="color:#888;">Guest ({})</span>', obj.cart_id[:8] if obj.cart_id else "No ID")

    @admin.display(description='Contact')
    def contact_display(self, obj):
        parts = []
        if obj.customer_phone:
            parts.append(format_html('📞 <b>{}</b>', obj.customer_phone))
        if obj.customer_email:
            parts.append(format_html('✉️ <a href="mailto:{}">{}</a>', obj.customer_email, obj.customer_email))
        elif obj.user and obj.user.email:
            parts.append(format_html('✉️ <a href="mailto:{}">{}</a>', obj.user.email, obj.user.email))
        
        if not parts:
            return mark_safe('<span style="color:#999;font-style:italic;">No contact info</span>')
        return mark_safe(f'<div style="line-height:1.4;">{"<br>".join(parts)}</div>')

    @admin.display(description='Products in Cart')
    def products_preview(self, obj):
        items = list(obj.cartitem_set.select_related('product'))
        if not items:
            return mark_safe('<span style="color:#888;">No items</span>')
        
        preview_html = []
        for item in items[:3]:
            if item.product and item.product.image:
                img_tag = f'<img src="{item.product.image.url}" style="width:28px;height:28px;object-fit:cover;border-radius:4px;vertical-align:middle;margin-right:6px;" />'
            else:
                img_tag = '<span style="display:inline-block;width:28px;height:28px;background:#eee;border-radius:4px;vertical-align:middle;margin-right:6px;"></span>'
            preview_html.append(f'<div>{img_tag}<span>{item.quantity}x {item.product.title}</span></div>')
        
        if len(items) > 3:
            preview_html.append(f'<div style="color:#888;font-size:11px;">+{len(items) - 3} more</div>')
            
        return mark_safe(f'<div style="display:flex;flex-direction:column;gap:4px;">{"".join(preview_html)}</div>')

    @admin.display(description='Items')
    def total_items_col(self, obj):
        return obj.total_items()

    @admin.display(description='Cart Value')
    def total_value_col(self, obj):
        val = obj.total_value()
        return format_html('<b>₹{}</b>', val)

    @admin.display(description='Quick Follow-Up')
    def followup_actions(self, obj):
        buttons = []
        phone = (obj.customer_phone or '').strip()
        name = obj.customer_name or (obj.user.get_full_name() or obj.user.username if obj.user else 'there')
        summary = obj.product_summary()

        if phone:
            clean_phone = ''.join(ch for ch in phone if ch.isdigit())
            if len(clean_phone) == 10:
                clean_phone = '91' + clean_phone
            
            msg = (
                f"Hi {name}, we noticed you were looking at {summary} on MAPScart! "
                f"We wanted to check if you had any questions about the product, quality, or delivery? "
                f"We would be delighted to assist you!"
            )
            wa_url = f"https://wa.me/{clean_phone}?text={quote(msg)}"
            buttons.append(
                format_html(
                    '<a href="{}" target="_blank" style="background:#25D366;color:#ffffff;padding:5px 10px;'
                    'border-radius:6px;font-weight:700;font-size:11.5px;text-decoration:none;'
                    'display:inline-flex;align-items:center;gap:4px;white-space:nowrap;box-shadow:0 1px 3px rgba(0,0,0,0.15);">'
                    '💬 WhatsApp</a>',
                    wa_url
                )
            )

        email = obj.customer_email or (obj.user.email if obj.user else '')
        if email:
            email_body = (
                f"Hi {name},\n\n"
                f"We noticed you added {summary} to your shopping cart at MAPScart.\n\n"
                f"Please let us know if you need help completing your order or have questions about our products.\n\n"
                f"Best regards,\nMAPScart Team"
            )
            mail_url = f"mailto:{email}?subject={quote('Your MAPScart Shopping Bag')}&body={quote(email_body)}"
            buttons.append(
                format_html(
                    '<a href="{}" style="background:#1a73e8;color:#ffffff;padding:5px 10px;'
                    'border-radius:6px;font-weight:700;font-size:11.5px;text-decoration:none;'
                    'display:inline-flex;align-items:center;gap:4px;white-space:nowrap;">'
                    '✉️ Email</a>',
                    mail_url
                )
            )

        if not buttons:
            return mark_safe('<span style="color:#aaa;font-size:11px;">No contact</span>')
        return mark_safe(f'<div style="display:flex;gap:6px;align-items:center;">{"".join(buttons)}</div>')

    @admin.display(description='WhatsApp Follow-Up')
    def whatsapp_followup_button(self, obj):
        phone = (obj.customer_phone or '').strip()
        if not phone:
            return mark_safe('<span style="color:#888;">No phone number provided yet</span>')
        
        name = obj.customer_name or (obj.user.get_full_name() or obj.user.username if obj.user else 'Customer')
        summary = obj.product_summary()
        clean_phone = ''.join(ch for ch in phone if ch.isdigit())
        if len(clean_phone) == 10:
            clean_phone = '91' + clean_phone

        msg = (
            f"Hi {name}, we noticed you were looking at {summary} on MAPScart! "
            f"We wanted to check if you had any questions about the product, quality, or delivery? "
            f"We would be delighted to assist you!"
        )
        wa_url = f"https://wa.me/{clean_phone}?text={quote(msg)}"
        return format_html(
            '<a href="{}" target="_blank" style="background:#25D366;color:#ffffff;padding:8px 16px;'
            'border-radius:8px;font-weight:700;font-size:13px;text-decoration:none;'
            'display:inline-flex;align-items:center;gap:8px;box-shadow:0 2px 4px rgba(0,0,0,0.15);">'
            '💬 Open WhatsApp Chat with Customer ({})</a>',
            wa_url, phone
        )

    @admin.display(description='Total Cart Value')
    def total_cart_value_display(self, obj):
        return f"₹{obj.total_value()} ({obj.total_items()} items)"


# --- NOTIFICATIONS & ANNOUNCEMENTS ---
@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['title', 'type_badge', 'is_active', 'show_in_announcement_bar', 'destination_preview', 'created_at']
    list_filter = ['notification_type', 'is_active', 'show_in_announcement_bar', 'created_at']
    list_editable = ['is_active', 'show_in_announcement_bar']
    search_fields = ['title', 'message', 'badge_text']
    autocomplete_fields = ['product']
    fieldsets = (
        ('Notification Content', {
            'fields': ('title', 'message', 'notification_type', 'badge_text')
        }),
        ('Link Destination (Optional)', {
            'fields': ('product', 'category', 'link_url', 'link_text'),
            'description': 'Choose a product or collection to auto-generate the link, or specify a custom URL.'
        }),
        ('Visibility Settings', {
            'fields': ('is_active', 'show_in_announcement_bar'),
            'description': 'Active notifications appear in the header notification bell. Check "show in announcement bar" to also scroll in the top ticker.'
        }),
    )

    @admin.display(description='Type', ordering='notification_type')
    def type_badge(self, obj):
        styles = {
            'restock': ('#059669', '#d1fae5', '🔄 Restock'),
            'collection': ('#1d4ed8', '#dbeafe', '✨ New Collection'),
            'sale': ('#dc2626', '#fee2e2', '🔥 Sale / Offer'),
            'info': ('#4b5563', '#f3f4f6', '📢 Announcement'),
        }
        color, bg, label = styles.get(obj.notification_type, ('#1F3A66', '#e0f2fe', obj.notification_type))
        return format_html(
            '<span style="background:{}; color:{}; padding:4px 9px; border-radius:12px; font-weight:700; font-size:11.5px; display:inline-block;">{}</span>',
            bg, color, label
        )

    @admin.display(description='Target Link')
    def destination_preview(self, obj):
        url = obj.get_target_url()
        if not url:
            return mark_safe('<span style="color:#9ca3af; font-size:12px;">None</span>')
        return format_html('<a href="{}" target="_blank" style="font-weight:600; text-decoration:underline;">{} ↗</a>', url, obj.link_text or 'View')


# --- CUSTOMER USER ADMIN WITH PHONE NUMBER PROFILE ---
class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    verbose_name_plural = 'Customer Mobile & Profile'
    fields = ['phone_number']

try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass

@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [ProfileInline]
    list_display = ['username', 'email', 'get_phone', 'first_name', 'last_name', 'is_staff']
    search_fields = ['username', 'email', 'first_name', 'last_name', 'profile__phone_number']

    @admin.display(description='Mobile Number')
    def get_phone(self, obj):
        profile = getattr(obj, 'profile', None)
        return profile.phone_number if profile and profile.phone_number else '-'


@admin.register(ProductReview)
class ProductReviewAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'product', 'customer_info', 'rating_stars', 'headline_short',
        'outfit_styled', 'photo_thumbnail', 'is_verified', 'is_approved', 'created_at'
    ]
    list_filter = ['rating', 'is_approved', 'is_verified', 'outfit_tag', 'created_at']
    search_fields = ['name', 'email', 'headline', 'review_text', 'product__title', 'product__sku']
    list_editable = ['is_approved', 'is_verified']
    readonly_fields = ['created_at', 'updated_at', 'photo_large_preview']
    list_per_page = 25
    actions = ['approve_reviews', 'reject_reviews', 'mark_verified']

    fieldsets = (
        ('Review Summary', {
            'fields': ('product', 'user', 'name', 'email', 'rating', 'headline', 'review_text')
        }),
        ('Outfit Styling & UGC Photo', {
            'fields': ('outfit_tag', 'image', 'image_url', 'photo_large_preview')
        }),
        ('Verification & Moderation', {
            'fields': ('is_verified', 'is_approved', 'helpful_count', 'created_at', 'updated_at')
        }),
    )

    @admin.display(description='Customer')
    def customer_info(self, obj):
        return format_html(
            '<strong>{}</strong><br><span style="color:#64748b; font-size:11px;">{}</span>',
            obj.name, obj.email or 'No email'
        )

    @admin.display(description='Rating')
    def rating_stars(self, obj):
        stars = '★' * obj.rating + '☆' * (5 - obj.rating)
        color = '#f59e0b' if obj.rating >= 4 else ('#eab308' if obj.rating == 3 else '#ef4444')
        return format_html('<span style="color:{}; font-size:14px; font-weight:700;">{} ({})</span>', color, stars, obj.rating)

    @admin.display(description='Headline')
    def headline_short(self, obj):
        return obj.headline[:40] + ('...' if len(obj.headline) > 40 else '') if obj.headline else '-'

    @admin.display(description='Outfit Styled')
    def outfit_styled(self, obj):
        if not obj.outfit_tag:
            return mark_safe('<span style="color:#94a3b8; font-size:11px;">Not specified</span>')
        return format_html(
            '<span style="background:#f1f5f9; color:#334155; font-size:11px; padding:3px 8px; border-radius:12px; font-weight:600;">👗 {}</span>',
            obj.outfit_tag
        )

    @admin.display(description='Photo UGC')
    def photo_thumbnail(self, obj):
        url = obj.display_image_url
        if url:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" style="width:44px; height:44px; object-fit:cover; border-radius:6px; border:1px solid #e2e8f0;" /></a>',
                url, url
            )
        return mark_safe('<span style="color:#94a3b8; font-size:11px;">No photo</span>')

    @admin.display(description='Photo Preview')
    def photo_large_preview(self, obj):
        url = obj.display_image_url
        if url:
            return format_html(
                '<a href="{}" target="_blank"><img src="{}" style="max-width:240px; max-height:240px; object-fit:cover; border-radius:8px; border:1px solid #cbd5e1; box-shadow: 0 2px 6px rgba(0,0,0,0.08);" /></a>',
                url, url
            )
        return 'No image uploaded.'

    @admin.display(description='Verified')
    def verified_badge(self, obj):
        if obj.is_verified:
            return mark_safe('<span style="color:#059669; font-weight:700; font-size:12px;"><i class="fas fa-check-circle"></i> Verified</span>')
        return mark_safe('<span style="color:#94a3b8; font-size:12px;">Unverified</span>')

    @admin.display(description='Approved')
    def approved_badge(self, obj):
        if obj.is_approved:
            return mark_safe('<span style="color:#059669; font-weight:700; font-size:12px;">✓ Visible</span>')
        return mark_safe('<span style="color:#dc2626; font-weight:700; font-size:12px;">✕ Hidden</span>')

    def approve_reviews(self, request, queryset):
        updated = queryset.update(is_approved=True)
        self.message_user(request, f"{updated} review(s) successfully approved and visible on PDP.")
    approve_reviews.short_description = "Approve selected reviews for PDP"

    def reject_reviews(self, request, queryset):
        updated = queryset.update(is_approved=False)
        self.message_user(request, f"{updated} review(s) marked hidden.")
    reject_reviews.short_description = "Hide selected reviews from PDP"

    def mark_verified(self, request, queryset):
        updated = queryset.update(is_verified=True)
        self.message_user(request, f"{updated} review(s) marked as Verified Buyer.")
    mark_verified.short_description = "Mark selected reviews as Verified Buyer"


from .models import Coupon, ImportTaxRate, RestockAlert


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ['code', 'discount_type', 'discount_value', 'min_order_amount', 'times_used', 'usage_limit', 'per_user_limit', 'is_active', 'valid_until']
    list_filter = ['is_active', 'discount_type']
    search_fields = ['code']
    list_editable = ['is_active']


@admin.register(RestockAlert)
class RestockAlertAdmin(admin.ModelAdmin):
    list_display = ['product', 'color', 'email', 'is_notified', 'created_at', 'notified_at']
    list_filter = ['is_notified', 'created_at']
    search_fields = ['email', 'product__title', 'product__sku']
    readonly_fields = ['created_at', 'notified_at']





@admin.register(ImportTaxRate)
class ImportTaxRateAdmin(admin.ModelAdmin):
    """Rates behind the 'estimated import duties & VAT' line at checkout (estimate only, never charged)."""
    list_display = ('country_code', 'duty_percent', 'tax_percent', 'flat_per_item_usd', 'flat_limit_usd', 'enabled', 'note', 'updated_at')
    list_editable = ('duty_percent', 'tax_percent', 'flat_per_item_usd', 'flat_limit_usd', 'enabled')
    search_fields = ('country_code', 'note')
    list_filter = ('enabled',)


# Owner dashboard (home page), Inventory and Payments pages inside this admin
from . import admin_dashboard  # noqa: E402
admin_dashboard.install(admin.site)
