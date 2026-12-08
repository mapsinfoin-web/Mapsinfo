import io
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from store.models import (
    BogoOffer, Cart, CartGift, CartItem, Category, Order, OrderItem,
    Product, ProductReview, QuantityOffer,
)
from store.offers import add_gift, calculate, sync_gifts


def _make_test_image(name='test.png'):
    buf = io.BytesIO()
    Image.new('RGB', (10, 10), color='gold').save(buf, format='PNG')
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type='image/png')


class ErrorPageTests(TestCase):
    @override_settings(DEBUG=False)
    def test_unknown_url_displays_custom_not_found_page(self):
        response = self.client.get('/this-page-does-not-exist/')

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page Not Found', status_code=404)

    def test_direct_404_url_displays_custom_not_found_page(self):
        response = self.client.get('/404/')

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page Not Found', status_code=404)


class Module1AuthTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.user = User.objects.create_user(
            username='existinguser',
            email='existing@example.com',
            password='StrongPassword123!',
        )

    def test_auth_01_register_valid(self):
        resp = self.client.post(reverse('store:register_user'), {
            'username': 'newcustomer',
            'email': 'newcustomer@example.com',
            'phone_number': '9876543210',
            'password1': 'ValidPass#2026',
            'password2': 'ValidPass#2026',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(User.objects.filter(username='newcustomer').exists())

    def test_auth_02_duplicate_email_case_insensitive_blocked(self):
        resp = self.client.post(reverse('store:register_user'), {
            'username': 'anotheruser',
            'email': 'EXISTING@EXAMPLE.COM',
            'phone_number': '9876543210',
            'password1': 'ValidPass#2026',
            'password2': 'ValidPass#2026',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='anotheruser').exists())

    def test_auth_03_invalid_email_rejected(self):
        resp = self.client.post(reverse('store:register_user'), {
            'username': 'badmail',
            'email': 'not-an-email',
            'phone_number': '9876543210',
            'password1': 'ValidPass#2026',
            'password2': 'ValidPass#2026',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='badmail').exists())

    def test_auth_04_weak_password_rejected(self):
        resp = self.client.post(reverse('store:register_user'), {
            'username': 'weakpassuser',
            'email': 'weak@example.com',
            'phone_number': '9876543210',
            'password1': '123',
            'password2': '123',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='weakpassuser').exists())

    def test_auth_06_07_10_11_login_logout_protected_pages(self):
        resp = self.client.post(reverse('store:login_user'), {
            'username': 'existinguser',
            'password': 'wrongpassword',
        })
        self.assertEqual(resp.status_code, 200)

        resp = self.client.post(reverse('store:login_user'), {
            'username': 'existinguser',
            'password': 'StrongPassword123!',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get(reverse('store:my_orders')).status_code, 200)

        self.client.get(reverse('store:logout_user'))
        for name in ('store:my_orders', 'store:account_profile', 'store:checkout', 'store:wishlist'):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302)
            self.assertIn('/login/', r['Location'])

    def test_auth_12_customer_login_rate_limited(self):
        for _ in range(5):
            r = self.client.post(reverse('store:login_user'), {
                'username': 'existinguser',
                'password': 'wrongpassword',
            })
        self.assertEqual(r.status_code, 429)


class Module2And3CatalogSearchTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.cat = Category.objects.create(name='Earrings', slug='earrings')
        self.in_stock = Product.objects.create(
            category=self.cat,
            title='Royal Kundan Jhumka',
            sku='SKU-JHM-001',
            price=Decimal('999.00'),
            mrp=Decimal('1499.00'),
            stock=5,
            is_active=True,
            image=_make_test_image('jhumka.png'),
        )
        self.out_of_stock = Product.objects.create(
            category=self.cat,
            title='Sold Out Studs',
            sku='SKU-STD-002',
            price=Decimal('499.00'),
            stock=0,
            is_active=True,
            image=_make_test_image('studs.png'),
        )

    def test_prod_01_02_listing_and_detail(self):
        self.assertEqual(self.client.get(reverse('store:all_products')).status_code, 200)
        self.assertEqual(self.client.get(reverse('store:product_detail', args=[self.in_stock.pk])).status_code, 200)

    def test_prod_08_out_of_stock_add_blocked(self):
        resp = self.client.post(
            reverse('store:add_cart', args=[self.out_of_stock.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(resp.status_code, 400)

    def test_search_by_name_and_sku(self):
        r_name = self.client.get(reverse('store:search'), {'q': 'Kundan'})
        self.assertEqual(r_name.status_code, 200)
        self.assertContains(r_name, 'Royal Kundan Jhumka')

        r_sku = self.client.get(reverse('store:search'), {'q': 'SKU-JHM-001'})
        self.assertEqual(r_sku.status_code, 200)
        found_pks = [p.pk for p in r_sku.context['page_obj']]
        self.assertIn(self.in_stock.pk, found_pks)


class Module4And5CartOffersPricingTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.cat = Category.objects.create(name='Necklaces', slug='necklaces')
        self.p1 = Product.objects.create(
            category=self.cat, title='Pearl Choker', sku='PC-01',
            price=Decimal('1000.00'), stock=10, is_active=True,
            image=_make_test_image('p1.png'),
        )
        self.p2 = Product.objects.create(
            category=self.cat, title='Gold Bracelet', sku='GB-01',
            price=Decimal('500.00'), stock=1, is_active=True,
            image=_make_test_image('p2.png'),
        )
        self.gift = Product.objects.create(
            category=self.cat, title='Free Pouch', sku='FP-01',
            price=Decimal('200.00'), stock=3, is_active=True,
            image=_make_test_image('gift.png'),
        )

    def test_tiered_quantity_offer_calculation(self):
        q_offer = QuantityOffer.objects.create(
            name='Progressive Tiered',
            is_active=True,
            apply_to_all=True,
            tier_1_discount=Decimal('0'),
            tier_2_discount=Decimal('10'),
            tier_3_discount=Decimal('25'),
            tier_4_discount=Decimal('80'),
        )
        cart = Cart.objects.create(cart_id='test-tiered')
        item = CartItem.objects.create(cart=cart, product=self.p1, quantity=4)
        res = calculate([item], quantity_offers=[q_offer])
        self.assertEqual(res['subtotal'], Decimal('4000.00'))
        self.assertEqual(res['discount'], Decimal('1150.00'))
        self.assertEqual(res['total'], Decimal('2850.00'))

    def test_bogo_gift_removed_when_main_removed(self):
        bogo = BogoOffer.objects.create(name='BOGO', main_product=self.p1, is_active=True)
        bogo.free_products.add(self.gift)
        cart = Cart.objects.create(cart_id='test-bogo')
        main_item = CartItem.objects.create(cart=cart, product=self.p1, quantity=1)
        ok, _ = add_gift(cart, bogo, self.gift.pk)
        self.assertTrue(ok)
        self.assertEqual(CartGift.objects.filter(cart=cart).count(), 1)

        main_item.delete()
        notes = sync_gifts(cart)
        self.assertEqual(CartGift.objects.filter(cart=cart).count(), 0)
        self.assertTrue(len(notes) >= 1)

    def test_add_combo_cart_respects_stock_limit(self):
        self.client.post(reverse('store:add_cart', args=[self.p2.pk]), {'quantity': 1})
        self.client.post(reverse('store:add_combo_cart', args=[self.p1.pk, self.p2.pk]))
        p2_item = CartItem.objects.filter(product=self.p2).first()
        self.assertLessEqual(p2_item.quantity, self.p2.stock)

    def test_cart_mutations_require_post(self):
        self.assertEqual(self.client.get(reverse('store:add_cart', args=[self.p1.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('store:add_combo_cart', args=[self.p1.pk, self.p2.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('store:remove_cart', args=[self.p1.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('store:remove_cart_item', args=[self.p1.pk])).status_code, 405)


class Module6And7CheckoutPaymentSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name='Rings', slug='rings')
        self.prod = Product.objects.create(
            category=self.cat, title='Solitaire Ring', sku='SR-01',
            price=Decimal('1000.00'), stock=1, is_active=True,
            image=_make_test_image('ring.png'),
        )
        self.user_a = User.objects.create_user(username='usera', email='a@example.com', password='PassUserA!1')
        self.user_b = User.objects.create_user(username='userb', email='b@example.com', password='PassUserB!1')
        self.staff_no_perm = User.objects.create_user(
            username='staff_limited', email='staff@example.com', password='StaffPass!1', is_staff=True
        )

    def _checkout_payload(self, expected_total='1000.00'):
        return {
            'full_name': 'Alice Tester',
            'email': 'a@example.com',
            'mobile_number': '9876543210',
            'flat_no': '101',
            'street_area': 'MG Road',
            'landmark': 'Near Metro',
            'city': 'Mumbai',
            'state': 'Maharashtra',
            'postal_code': '400001',
            'payment_method': 'COD',
            'expected_total': expected_total,
        }

    def test_checkout_tampered_total_rejected_and_server_total_enforced(self):
        c = Client()
        c.force_login(self.user_a)
        c.post(reverse('store:add_cart', args=[self.prod.pk]), {'quantity': 1})

        resp = c.post(reverse('store:checkout'), self._checkout_payload(expected_total='1.00'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

        resp2 = c.post(reverse('store:checkout'), self._checkout_payload(expected_total='1000.00'))
        self.assertEqual(resp2.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.amount_paid, Decimal('1000.00'))
        self.assertEqual(order.payment_method, 'PAYTM')
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, 0)

        order.restore_stock()
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, 1)

    def test_idor_order_payment_blocked(self):
        order = Order.objects.create(
            user=self.user_a, full_name='Alice', email='a@example.com',
            mobile_number='9876543210', shipping_address='101 MG Rd',
            city='Mumbai', postal_code='400001', amount_paid=Decimal('1000.00'),
        )
        c_b = Client()
        c_b.force_login(self.user_b)
        resp = c_b.get(reverse('store:order_payment', args=[order.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_last_item_race_prevents_oversell(self):
        c_a = Client()
        c_a.force_login(self.user_a)
        c_a.post(reverse('store:add_cart', args=[self.prod.pk]), {'quantity': 1})

        c_b = Client()
        c_b.force_login(self.user_b)
        c_b.post(reverse('store:add_cart', args=[self.prod.pk]), {'quantity': 1})

        r_a = c_a.post(reverse('store:checkout'), self._checkout_payload('1000.00'))
        self.assertEqual(r_a.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)

        r_b = c_b.post(reverse('store:checkout'), self._checkout_payload('1000.00'))
        self.assertEqual(r_b.status_code, 302)
        self.assertIn('/cart/', r_b['Location'])
        self.assertEqual(Order.objects.count(), 1)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, 0)

    def test_review_verification_and_invalid_image_rejected(self):
        c = Client()
        # Anonymous review -> is_verified must be False
        r1 = c.post(reverse('store:add_product_review', args=[self.prod.pk]), {
            'name': 'Anon', 'rating': '5', 'review_text': 'Nice!',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r1.status_code, 200)
        self.assertFalse(ProductReview.objects.get().is_verified)

        # Malicious non-image file rejected
        bad_file = SimpleUploadedFile('evil.exe', b'not-an-image', content_type='application/octet-stream')
        r2 = c.post(reverse('store:add_product_review', args=[self.prod.pk]), {
            'name': 'Attacker', 'rating': '5', 'review_text': 'Test', 'image': bad_file,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r2.status_code, 400)

    def test_admin_rbac_and_rate_limit_ignores_xff_spoof(self):
        c_cust = Client()
        c_cust.force_login(self.user_a)
        self.assertEqual(c_cust.get('/admin/store/order/').status_code, 302)

        c_staff = Client()
        c_staff.force_login(self.staff_no_perm)
        self.assertEqual(c_staff.get('/admin/store/order/').status_code, 403)

        c_anon = Client()
        for i in range(5):
            r = c_anon.post(
                '/admin/login/',
                {'username': 'admin', 'password': 'wrong'},
                HTTP_X_FORWARDED_FOR=f'10.0.0.{i}',
            )
        self.assertEqual(r.status_code, 429)


class CatalogFilterTests(TestCase):
    """Shared listing filters (store/catalog.py + catalog_filters.js)."""

    def setUp(self):
        from store.models import ProductColor
        cache.clear()
        self.earrings = Category.objects.create(name='Earrings', slug='earrings')
        self.studs = Category.objects.create(name='Studs', slug='studs', parent=self.earrings)
        self.chandelier = Category.objects.create(name='Chandelier', slug='Chandelier', parent=self.earrings)
        self.rings = Category.objects.create(name='Rings', slug='rings')
        self.green = Product.objects.create(
            category=self.studs, title='Verdant Studs', sku='F-1', price=Decimal('399'), stock=5,
        )
        ProductColor.objects.create(product=self.green, name='Emerald Green', stock=3)
        ProductColor.objects.create(product=self.green, name='Blue', stock=0)
        self.multi = Product.objects.create(
            category=self.chandelier, title='Festive Chandelier', sku='F-2', price=Decimal('1499'),
            mrp=Decimal('1999'), stock=2,
        )
        ProductColor.objects.create(product=self.multi, name='Multi Colour', stock=2)
        self.ring = Product.objects.create(
            category=self.rings, title='Plain Ring', sku='F-3', price=Decimal('2500'), stock=1,
        )
        # Enough filler products to push matches onto page 2 of the home "Shop All" grid
        for i in range(30):
            Product.objects.create(category=self.rings, title=f'Filler Ring {i}', sku=f'FILL-{i}',
                                   price=Decimal('2100'), stock=1)

    def test_color_slug_normalises_variants(self):
        from store.catalog import color_slug
        self.assertEqual(color_slug('Emerald Green'), 'emerald-green')
        for name in ('Multi Colour', 'Multi color', 'Multicolor', 'multicolour', 'Multi-Colour'):
            self.assertEqual(color_slug(name), 'multicolour', name)
        self.assertEqual(color_slug('Yello'), 'yellow')

    def test_color_tags_use_in_stock_variants_only(self):
        p = Product.objects.prefetch_related('colors').get(pk=self.green.pk)
        self.assertEqual(p.color_tags, ['emerald-green'])  # sold-out Blue excluded

    def test_multi_word_colour_filters_on_collections(self):
        resp = self.client.get(reverse('store:collections') + '?color=Emerald%20Green')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['filter_state']['color'], 'emerald-green')
        self.assertContains(resp, 'data-colors="emerald-green"')

    def test_home_filters_apply_before_pagination(self):
        # Without filters the green studs could sit on any page; with ?color= they must be on page 1
        resp = self.client.get('/?color=emerald-green')
        titles = [p.title for p in resp.context['page_obj']]
        self.assertEqual(titles, ['Verdant Studs'])

    def test_home_pagination_links_keep_filters(self):
        resp = self.client.get('/?cat=rings&sort=price-asc')
        self.assertTrue(resp.context['page_obj'].has_next())
        self.assertContains(resp, 'href="?cat=rings&amp;sort=price-asc&amp;page=2#all-products"')

    def test_category_tab_includes_subcategory_products(self):
        resp = self.client.get('/?cat=earrings')
        titles = {p.title for p in resp.context['page_obj']}
        self.assertEqual(titles, {'Verdant Studs', 'Festive Chandelier'})

    def test_url_values_are_validated_not_echoed(self):
        evil = '<img src=x onerror=alert(1)>'
        for url in ('/', reverse('store:collections'), reverse('store:collection_detail', args=['earrings'])):
            resp = self.client.get(url, {'style': evil, 'color': evil, 'price': evil, 'occasion': evil, 'finish': evil})
            self.assertEqual(resp.status_code, 200, url)
            self.assertNotContains(resp, 'onerror=alert', msg_prefix=url)
            state = resp.context['filter_state']
            self.assertEqual([state[k] for k in ('sub', 'color', 'price', 'occasion', 'finish')], ['all'] * 5)

    def test_legacy_style_param_and_mixed_case_sub(self):
        resp = self.client.get(reverse('store:collection_detail', args=['earrings']) + '?style=Chandelier')
        self.assertEqual(resp.context['filter_state']['sub'], 'chandelier')
        # sub is applied in the browser, so every product of the collection is still rendered
        self.assertEqual(len(resp.context['products']), 2)
        resp = self.client.get(reverse('store:collection_detail', args=['earrings']) + '?sub=xyz')
        self.assertEqual(resp.context['filter_state']['sub'], 'all')
        self.assertEqual(len(resp.context['products']), 2)

    def test_price_buckets_and_specials(self):
        resp = self.client.get('/?price=under-499')
        self.assertEqual([p.title for p in resp.context['page_obj']], ['Verdant Studs'])
        resp = self.client.get('/?special=sale,instock')
        self.assertEqual([p.title for p in resp.context['page_obj']], ['Festive Chandelier'])
        resp = self.client.get('/?price=above-1499&cat=earrings')
        self.assertEqual([p.title for p in resp.context['page_obj']], ['Festive Chandelier'])

    def test_search_nul_byte_and_filters(self):
        self.assertEqual(self.client.get(reverse('store:search'), {'q': 'a\x00b'}).status_code, 200)
        resp = self.client.get(reverse('store:search'), {'q': 'ring', 'sort': 'price-asc', 'page': '2'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'href="?q=ring&amp;sort=price-asc&amp;page=1"')

    def test_sale_page_parent_category_and_no_fallback(self):
        resp = self.client.get(reverse('store:sale') + '?category=earrings')
        self.assertEqual([p.title for p in resp.context['page_obj']], ['Festive Chandelier'])
        self.assertEqual([c.slug for c in resp.context['categories']], ['earrings'])
        Product.objects.filter(pk=self.multi.pk).update(mrp=None)
        resp = self.client.get(reverse('store:sale'))
        self.assertEqual(list(resp.context['page_obj']), [])

    def test_filter_option_slug_and_cache(self):
        from store.models import FilterOption
        cache.set('store_filter_options_occasion', ['stale'], 60)
        opt = FilterOption.objects.create(filter_type='occasion', name='Karva Chauth')
        self.assertEqual(opt.slug, 'karva-chauth')
        self.assertIsNone(cache.get('store_filter_options_occasion'))
