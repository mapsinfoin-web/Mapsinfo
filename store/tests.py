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
    Product, ProductColor, ProductReview, QuantityOffer,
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
        self.assertEqual(order.payment_method, 'RAZORPAY')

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
        self.assertFalse(ProductReview.objects.get().is_approved)   # unverified reviews wait for approval

        # A second review within 30 seconds is slowed down
        r_fast = c.post(reverse('store:add_product_review', args=[self.prod.pk]), {
            'name': 'Anon', 'rating': '5', 'review_text': 'Again!',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r_fast.status_code, 429)
        sess = c.session
        sess['last_review_ts'] = 0
        sess.save()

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

    def test_explicit_subcategory_not_polluted_by_sibling_keywords(self):
        necklaces = Category.objects.create(name='Necklaces', slug='necklaces')
        drop_nk = Category.objects.create(
            name='Drop Necklace', slug='drop-necklace', parent=necklaces,
            keywords='Party, Necklace, Crystal, Silver, Wedding',
        )
        pendants = Category.objects.create(
            name='Pendants', slug='pendants', parent=necklaces, keywords='pendant',
        )
        p_drop = Product.objects.create(
            category=drop_nk, title='Verdant Lattice Drop Set', sku='DN-1', price=Decimal('799'), stock=2,
        )
        p_pend = Product.objects.create(
            category=pendants, title='Om Pendant Necklace', sku='PN-1', price=Decimal('599'), stock=2,
        )
        self.assertEqual(p_pend.style_tags, ['pendants'])
        self.assertNotIn('drop-necklace', p_pend.style_tags)
        self.assertIn('drop-necklace', p_drop.style_tags)

        # Sub-collection page renders matching product in main grid and other parent items in "See Other Products"
        resp = self.client.get(reverse('store:collection_detail', args=['drop-necklace']))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([p.title for p in resp.context['products']], ['Verdant Lattice Drop Set'])
        self.assertEqual([p.title for p in resp.context['other_collection_products']], ['Om Pendant Necklace'])
        self.assertContains(resp, 'See Other Products')
        self.assertContains(resp, 'data-other-products-section')

    def test_collections_and_detail_include_other_products_hook(self):
        for url in (reverse('store:collections'), reverse('store:collection_detail', args=['earrings'])):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'data-other-products-section')
            self.assertContains(resp, 'data-results-banner')


class StockAndCheckoutTests(TestCase):
    """Colour-aware stock, safe checkout, coupons and unpaid-order expiry."""

    def setUp(self):
        from store.models import ProductColor
        cache.clear()
        self.cat = Category.objects.create(name='Earrings', slug='earrings')
        self.prod = Product.objects.create(category=self.cat, title='Drop Earrings', sku='DE-1',
                                           price=Decimal('500.00'), stock=3)
        self.red = ProductColor.objects.create(product=self.prod, name='Red', stock=1, order=1)
        self.blue = ProductColor.objects.create(product=self.prod, name='Blue', stock=2, order=2)
        self.plain = Product.objects.create(category=self.cat, title='Plain Studs', sku='PS-1',
                                            price=Decimal('300.00'), stock=5)
        self.user = User.objects.create_user(username='buyer', email='buyer@example.com', password='BuyerPass!1')
        self.c = Client()
        self.c.force_login(self.user)

    def _payload(self, total, **over):
        data = {
            'full_name': 'Buyer One', 'email': 'buyer@example.com', 'mobile_number': '9876543210',
            'flat_no': '12', 'street_area': 'MG Road', 'landmark': '', 'city': 'Delhi', 'state': 'Delhi',
            'postal_code': '110001', 'expected_total': total,
        }
        data.update(over)
        return data

    def _refresh(self):
        for obj in (self.prod, self.red, self.blue, self.plain):
            obj.refresh_from_db()

    def test_card_add_without_colour_uses_default_colour(self):
        self.c.post(reverse('store:add_cart', args=[self.prod.pk]))
        item = CartItem.objects.get(product=self.prod)
        self.assertEqual(item.variant, self.red)   # first in-stock colour, as on the product page

    def test_buying_a_colour_lowers_colour_and_product_stock_and_cancel_restores(self):
        self.c.post(reverse('store:add_cart', args=[self.prod.pk]), {'variant_id': self.blue.pk, 'quantity': 2})
        resp = self.c.post(reverse('store:checkout'), self._payload('1000.00'))
        self.assertEqual(resp.status_code, 302)
        self._refresh()
        self.assertEqual((self.blue.stock, self.prod.stock), (0, 1))
        order = Order.objects.get()
        self.assertEqual(order.items.get().variant, self.blue)

        self.assertTrue(order.cancel())
        self.assertFalse(order.cancel())  # second cancel must not restore twice
        self._refresh()
        self.assertEqual((self.blue.stock, self.prod.stock), (2, 3))

    def test_sold_out_colours_cannot_be_bought_without_a_colour(self):
        from store.models import ProductColor
        ProductColor.objects.filter(product=self.prod).update(stock=0)   # Product.stock still says 3
        resp = self.c.post(reverse('store:add_cart', args=[self.prod.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(CartItem.objects.filter(product=self.prod).exists())
        # A legacy colour-less line can't slip through checkout either
        cart = Cart.objects.create(cart_id='legacy', user=self.user)
        CartItem.objects.create(cart=cart, product=self.prod, quantity=1)
        resp = self.c.post(reverse('store:checkout'), self._payload('500.00'))
        self.assertEqual(Order.objects.count(), 0)

    def test_combo_add_uses_default_colour_and_reports_honestly(self):
        from store.models import ProductColor
        ProductColor.objects.filter(product=self.prod).update(stock=0)
        resp = self.c.post(reverse('store:add_combo_cart', args=[self.prod.pk, self.plain.pk]), follow=True)
        msgs = [str(m) for m in resp.context['messages']]
        self.assertFalse(any('combo added' in m for m in msgs), msgs)
        self.assertEqual(list(CartItem.objects.values_list('product_id', flat=True)), [self.plain.pk])

    def test_double_submit_creates_one_order(self):
        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        self.c.post(reverse('store:checkout'), self._payload('300.00'))
        self.c.post(reverse('store:checkout'), self._payload('300.00'))
        self.assertEqual(Order.objects.count(), 1)
        self.plain.refresh_from_db()
        self.assertEqual(self.plain.stock, 4)

    def test_overlong_input_and_bad_email_do_not_crash(self):
        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        resp = self.c.post(reverse('store:checkout'), self._payload('300.00', city='x' * 500))
        self.assertEqual(resp.status_code, 200)
        resp = self.c.post(reverse('store:checkout'), self._payload('300.00', email='not-an-email'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        resp = self.c.post(reverse('store:save_cart_contact'), {'mobile_number': '9' * 200})
        self.assertEqual(resp.status_code, 200)

    def test_coupon_claim_respects_usage_limit(self):
        from store.models import Coupon
        coupon = Coupon.objects.create(code='ONCE', discount_type='FLAT', discount_value=Decimal('50'), usage_limit=1)
        self.assertTrue(coupon.claim())
        self.assertFalse(coupon.claim())
        coupon.refresh_from_db()
        self.assertEqual(coupon.times_used, 1)

    def test_coupon_per_user_limit_and_release_on_cancel(self):
        from store.models import Coupon
        coupon = Coupon.objects.create(code='WELCOME', discount_type='FLAT', discount_value=Decimal('50'),
                                       per_user_limit=1)
        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        self.c.post(reverse('store:apply_coupon'), {'code': 'welcome'})
        self.c.post(reverse('store:checkout'), self._payload('250.00'))
        order = Order.objects.get()
        self.assertEqual(order.coupon_code, 'WELCOME')

        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        resp = self.c.post(reverse('store:apply_coupon'), {'code': 'WELCOME'})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('already used', resp.json()['error'])

        order.cancel()
        coupon.refresh_from_db()
        self.assertEqual(coupon.times_used, 0)
        resp = self.c.post(reverse('store:apply_coupon'), {'code': 'WELCOME'})
        self.assertEqual(resp.status_code, 200)

    def test_percent_coupon_capped(self):
        from django.core.exceptions import ValidationError
        from store.models import Coupon
        coupon = Coupon(code='HUGE', discount_type='PERCENT', discount_value=Decimal('150'))
        with self.assertRaises(ValidationError):
            coupon.full_clean()
        disc, err = coupon.calculate_discount(Decimal('200'))
        self.assertIsNone(err)
        self.assertEqual(disc, Decimal('200.00'))

    def test_unpaid_orders_expire_and_are_capped(self):
        from datetime import timedelta
        from django.utils import timezone
        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        self.c.post(reverse('store:checkout'), self._payload('300.00'))
        order = Order.objects.get()
        Order.objects.filter(pk=order.pk).update(date_ordered=timezone.now() - timedelta(hours=49))
        fresh = Order.objects.create(user=self.user, full_name='x', email='x@example.com', shipping_address='a',
                                     city='c', postal_code='110001', amount_paid=Decimal('1'))
        self.assertEqual(Order.expire_unpaid(), 1)
        order.refresh_from_db(); fresh.refresh_from_db(); self.plain.refresh_from_db()
        self.assertEqual((order.status, fresh.status, self.plain.stock), ('CANCELLED', 'PENDING', 5))

        for _ in range(2):
            Order.objects.create(user=self.user, full_name='x', email='x@example.com', shipping_address='a',
                                 city='c', postal_code='110001', amount_paid=Decimal('1'))
        self.c.post(reverse('store:add_cart', args=[self.plain.pk]))
        resp = self.c.post(reverse('store:checkout'), self._payload('300.00'))
        self.assertRedirects(resp, reverse('store:my_orders'), fetch_redirect_response=False)
        self.assertEqual(Order.objects.exclude(status='CANCELLED').count(), 3)

    def test_sync_product_stock_command(self):
        from django.core.management import call_command
        Product.objects.filter(pk=self.prod.pk).update(stock=99)
        call_command('sync_product_stock', stdout=io.StringIO())
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, 3)


class OfferMathTests(TestCase):
    def setUp(self):
        from store.models import ProductColor
        self.cat = Category.objects.create(name='Sets', slug='sets')
        self.a = Product.objects.create(category=self.cat, title='A', sku='A', price=Decimal('100'), stock=10)
        self.b = Product.objects.create(category=self.cat, title='B', sku='B', price=Decimal('200'), stock=10)
        self.a_red = ProductColor.objects.create(product=self.a, name='Red', stock=5)
        self.a_blue = ProductColor.objects.create(product=self.a, name='Blue', stock=5)
        self.cart = Cart.objects.create(cart_id='offers')

    def test_mutual_combo_partners_discount_each_unit_once(self):
        Product.objects.filter(pk=self.a.pk).update(offer_type='CROSS_10_OFF', offer_partner_product=self.b)
        Product.objects.filter(pk=self.b.pk).update(offer_type='CROSS_10_OFF', offer_partner_product=self.a)
        items = [CartItem.objects.create(cart=self.cart, product=Product.objects.get(pk=self.a.pk), variant=self.a_red, quantity=1),
                 CartItem.objects.create(cart=self.cart, product=Product.objects.get(pk=self.b.pk), quantity=1)]
        res = calculate(items, offers=[], quantity_offers=[])
        self.assertEqual(res['discount'], Decimal('30.00'))   # 10% of 100 + 10% of 200, once

    def test_bundle_discount_not_multiplied_by_colour_lines(self):
        offer = BogoOffer.objects.create(name='Bundle', main_product=self.a, is_active=True,
                                         discount_percentage=Decimal('10'), free_per_main=1)
        offer.free_products.add(self.b)
        items = [CartItem.objects.create(cart=self.cart, product=self.a, variant=self.a_red, quantity=1),
                 CartItem.objects.create(cart=self.cart, product=self.a, variant=self.a_blue, quantity=1),
                 CartItem.objects.create(cart=self.cart, product=self.b, quantity=1)]
        res = calculate(items, offers=[offer], quantity_offers=[])
        self.assertEqual(res['discount'], Decimal('20.00'))   # one B unit, 10% off, once

    def test_gift_entitlement_counts_all_colour_lines(self):
        gift = Product.objects.create(category=self.cat, title='Pouch', sku='G', price=Decimal('50'), stock=10)
        offer = BogoOffer.objects.create(name='Gift', main_product=self.a, is_active=True, free_per_main=1)
        offer.free_products.add(gift)
        CartItem.objects.create(cart=self.cart, product=self.a, variant=self.a_red, quantity=1)
        CartItem.objects.create(cart=self.cart, product=self.a, variant=self.a_blue, quantity=1)
        from store.offers import gift_slots_left
        self.assertEqual(gift_slots_left(self.cart, offer), 2)


class PrivateNotificationsAndRestockTests(TestCase):
    def setUp(self):
        from store.models import Notification
        self.Notification = Notification
        self.user_a = User.objects.create_user(username='notif_a', password='pw', email='a@example.com')
        self.user_b = User.objects.create_user(username='notif_b', password='pw', email='b@example.com')
        self.cat = Category.objects.create(name='Earrings', slug='earrings')
        self.prod = Product.objects.create(category=self.cat, title='Halo Stud', sku='HS-1', price=Decimal('1000'), stock=2)
        self.oos_prod = Product.objects.create(category=self.cat, title='OOS Drop', sku='OD-1', price=Decimal('700'), stock=0)

    def test_order_placed_and_cancelled_create_private_notifications_only_for_buyer(self):
        from unittest.mock import patch
        c = Client()
        c.force_login(self.user_a)
        c.post(reverse('store:add_cart', args=[self.prod.pk]), {'quantity': 1})

        with patch('store.emails.send_resend_email', return_value=True) as mock_mail:
            resp = c.post(reverse('store:checkout'), {
                'full_name': 'Alice',
                'email': 'a@example.com',
                'mobile_number': '9876543210',
                'flat_no': '101',
                'street_area': 'MG Road',
                'landmark': 'Near Metro',
                'city': 'Mumbai',
                'state': 'Maharashtra',
                'postal_code': '400001',
                'payment_method': 'COD',
                'expected_total': '1000.00',
            })
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.get(user=self.user_a)

        # Confirmation email includes exact phrase
        self.assertTrue(any('You have successfully placed an order' in call.args[2] for call in mock_mail.call_args_list))

        # Private notification created only for user_a
        placed_notif = self.Notification.objects.filter(user=self.user_a, badge_text='ORDER PLACED').first()
        self.assertIsNotNone(placed_notif)
        self.assertIn('You have successfully placed an order', placed_notif.message)
        self.assertFalse(placed_notif.show_in_announcement_bar)

        # user_b cannot see user_a's notification
        c_b = Client()
        c_b.force_login(self.user_b)
        r_b = c_b.get(reverse('store:all_products'))
        self.assertNotIn(placed_notif, r_b.context['store_notifications'])

        # Cancelling order notifies user_a by email and private bell notification
        with patch('store.emails.send_resend_email', return_value=True) as mock_cancel_mail:
            r_cancel = c.post(reverse('store:cancel_order', args=[order.pk]))
        self.assertEqual(r_cancel.status_code, 302)
        self.assertTrue(any('Cancelled' in call.args[1] for call in mock_cancel_mail.call_args_list))
        cancel_notif = self.Notification.objects.filter(user=self.user_a, badge_text='CANCELLED').first()
        self.assertIsNotNone(cancel_notif)
        r_b2 = c_b.get(reverse('store:all_products'))
        self.assertNotIn(cancel_notif, r_b2.context['store_notifications'])

    def test_restock_notifies_only_subscribed_user_not_everyone(self):
        from unittest.mock import patch
        from store.models import RestockAlert
        c_a = Client()
        c_a.force_login(self.user_a)

        # Subscribing does NOT immediately trigger any restock email or notification
        with patch('store.emails.send_resend_email', return_value=True) as mock_sub_mail:
            resp = c_a.post(reverse('store:subscribe_restock_alert', args=[self.oos_prod.pk]), {'email': 'a@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(mock_sub_mail.call_count, 0)
        self.assertEqual(self.Notification.objects.filter(notification_type='restock').count(), 0)
        self.assertEqual(RestockAlert.objects.filter(product=self.oos_prod, user=self.user_a).count(), 1)

        # When restocked, ONLY user_a receives email and private bell notification
        with patch('store.emails.send_resend_email', return_value=True) as mock_restock_mail:
            self.oos_prod.stock = 5
            self.oos_prod.save()

        self.assertEqual(mock_restock_mail.call_count, 1)
        self.assertEqual(mock_restock_mail.call_args[0][0], 'a@example.com')

        restock_notif = self.Notification.objects.filter(user=self.user_a, notification_type='restock').first()
        self.assertIsNotNone(restock_notif)
        self.assertFalse(restock_notif.show_in_announcement_bar)

        c_b = Client()
        c_b.force_login(self.user_b)
        r_b = c_b.get(reverse('store:all_products'))
        self.assertNotIn(restock_notif, r_b.context['store_notifications'])


class RazorpayCheckoutIntegrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name='Bracelets', slug='bracelets')
        self.prod = Product.objects.create(
            category=self.cat, title='Tennis Bracelet', sku='TB-01',
            price=Decimal('1500.00'), stock=3, is_active=True,
            image=_make_test_image('bracelet.png'),
        )
        self.user_a = User.objects.create_user(username='rzp_a', email='rzpa@example.com', password='PassUserA!1')
        self.user_b = User.objects.create_user(username='rzp_b', email='rzpb@example.com', password='PassUserB!1')

    def _checkout_payload(self, expected_total='1500.00'):
        return {
            'full_name': 'Riya Sharma',
            'email': 'rzpa@example.com',
            'mobile_number': '9876543210',
            'flat_no': '22B',
            'street_area': 'Connaught Place',
            'landmark': 'Near Gate 2',
            'city': 'New Delhi',
            'state': 'Delhi',
            'postal_code': '110001',
            'expected_total': expected_total,
        }

    def _make_order(self, user, amount='500.00'):
        return Order.objects.create(
            user=user, full_name='Riya Sharma', email=user.email, mobile_number='9876543210',
            shipping_address='22B Connaught Place', city='New Delhi, Delhi', postal_code='110001',
            amount_paid=Decimal(amount), payment_method='RAZORPAY', payment_state='AWAITING',
        )

    @override_settings(RAZORPAY_KEY_ID='rzp_test_key', RAZORPAY_KEY_SECRET='rzp_test_secret')
    def test_create_order_requires_login_and_own_order_and_handles_errors(self):
        from unittest.mock import patch
        from razorpay.errors import BadRequestError, ServerError

        order = self._make_order(self.user_a, '500.00')
        anon = Client()
        # Not signed in -> 401 (nobody can create orders on the shop's Razorpay account)
        r_anon = anon.post('/api/create-order', data={'django_order_id': order.pk}, content_type='application/json')
        self.assertEqual(r_anon.status_code, 401)

        c = Client()
        c.force_login(self.user_a)
        # No order id (the old "any amount" call) -> 400
        r_free = c.post('/api/create-order', data={'amount': 50000, 'currency': 'INR'}, content_type='application/json')
        self.assertEqual(r_free.status_code, 400)

        # Order below the minimum amount -> 400
        tiny = self._make_order(self.user_a, '0.50')
        r_low = c.post('/api/create-order', data={'django_order_id': tiny.pk}, content_type='application/json')
        self.assertEqual(r_low.status_code, 400)

        # Auth failure from Razorpay -> 401
        with patch('razorpay.resources.Order.create', side_effect=BadRequestError('Authentication failed')):
            r_auth = c.post('/api/create-order', data={'django_order_id': order.pk}, content_type='application/json')
        self.assertEqual(r_auth.status_code, 401)

        # Upstream Razorpay error -> 500
        with patch('razorpay.resources.Order.create', side_effect=ServerError('Upstream down')):
            r_err = c.post('/api/create-order', data={'django_order_id': order.pk}, content_type='application/json')
        self.assertEqual(r_err.status_code, 500)

        # Valid create-order -> 200, amount comes from the shop order
        with patch('razorpay.resources.Order.create', return_value={
            'id': 'order_Test123456', 'amount': 50000, 'currency': 'INR',
        }):
            r_ok = c.post('/api/create-order', data={'django_order_id': order.pk}, content_type='application/json')
        self.assertEqual(r_ok.status_code, 200)
        body = r_ok.json()
        self.assertEqual(body['order_id'], 'order_Test123456')
        self.assertEqual(body['amount'], 50000)
        self.assertEqual(body['currency'], 'INR')
        self.assertEqual(body['key_id'], 'rzp_test_key')
        self.assertNotIn('rzp_test_secret', r_ok.content.decode('utf-8'))

    @override_settings(RAZORPAY_KEY_ID='rzp_test_key', RAZORPAY_KEY_SECRET='rzp_test_secret',
                       RAZORPAY_WEBHOOK_SECRET='whsec_test')
    def test_webhook_marks_order_paid_and_rejects_bad_signature(self):
        import hashlib
        import hmac
        import json

        order = self._make_order(self.user_a, '500.00')
        body = json.dumps({
            'event': 'order.paid',
            'payload': {
                'order': {'entity': {'id': 'order_W1', 'receipt': f'order_{order.pk}', 'amount_paid': 50000, 'currency': 'INR'}},
                'payment': {'entity': {'id': 'pay_W1'}},
            },
        })
        good = hmac.new(b'whsec_test', body.encode(), hashlib.sha256).hexdigest()
        c = Client()

        r_bad = c.post('/api/razorpay-webhook/', data=body, content_type='application/json',
                       HTTP_X_RAZORPAY_SIGNATURE='nope')
        self.assertEqual(r_bad.status_code, 400)
        order.refresh_from_db()
        self.assertFalse(order.is_paid)

        r_ok = c.post('/api/razorpay-webhook/', data=body, content_type='application/json',
                      HTTP_X_RAZORPAY_SIGNATURE=good)
        self.assertEqual(r_ok.status_code, 200)
        order.refresh_from_db()
        self.assertTrue(order.is_paid)
        self.assertEqual(order.status, 'CONFIRMED')

        # Calling it twice is harmless
        r_again = c.post('/api/razorpay-webhook/', data=body, content_type='application/json',
                         HTTP_X_RAZORPAY_SIGNATURE=good)
        self.assertEqual(r_again.status_code, 200)

    @override_settings(RAZORPAY_WEBHOOK_SECRET='')
    def test_webhook_is_off_without_a_secret(self):
        r = Client().post('/api/razorpay-webhook/', data='{}', content_type='application/json')
        self.assertEqual(r.status_code, 503)

    def test_contact_name_accepts_letters_of_any_language(self):
        from store.views import _validate_contact_inquiry
        for name in ('José Müller', '李明', 'محمد علي', 'अनिल कुमार', "Anne-Marie O'Neil"):
            ok, err, _ = _validate_contact_inquiry(name, 'person@gmail.com', '9876501234', 'Hello there', 'A message long enough to pass.')
            self.assertTrue(ok, f"{name}: {err}")
        ok, _, _ = _validate_contact_inquiry('Jo3 ##', 'person@gmail.com', '9876501234', 'Hello there', 'A message long enough to pass.')
        self.assertFalse(ok)

    @override_settings(RAZORPAY_KEY_ID='rzp_test_key', RAZORPAY_KEY_SECRET='rzp_test_secret')
    def test_full_checkout_create_order_and_verify_signature_flow(self):
        import hashlib
        import hmac
        from unittest.mock import patch

        c = Client()
        c.force_login(self.user_a)
        c.post(reverse('store:add_cart', args=[self.prod.pk]), {'quantity': 1})

        # Checkout page includes Razorpay script and key_id, never key_secret
        r_page = c.get(reverse('store:checkout'))
        self.assertEqual(r_page.status_code, 200)
        html = r_page.content.decode('utf-8')
        self.assertIn('https://checkout.razorpay.com/v1/checkout.js', html)
        self.assertIn('rzp_test_key', html)
        self.assertNotIn('rzp_test_secret', html)

        # AJAX checkout creates unpaid Order and returns JSON
        with patch('store.emails.send_resend_email', return_value=True):
            r_chk = c.post(
                reverse('store:checkout'),
                self._checkout_payload('1500.00'),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        self.assertEqual(r_chk.status_code, 200)
        chk_data = r_chk.json()
        self.assertTrue(chk_data['ok'])
        self.assertEqual(chk_data['amount_paise'], 150000)
        order = Order.objects.get(pk=chk_data['order_id'])
        self.assertFalse(order.is_paid)
        self.assertEqual(order.payment_method, 'RAZORPAY')

        # Other user cannot create Razorpay order for user_a's order
        c_b = Client()
        c_b.force_login(self.user_b)
        r_idor = c_b.post(
            '/api/create-order',
            data={'django_order_id': order.pk},
            content_type='application/json',
        )
        self.assertEqual(r_idor.status_code, 404)

        # Create Razorpay order using server-authoritative amount
        with patch('razorpay.resources.Order.create', return_value={
            'id': 'order_RzpMap999',
            'amount': 150000,
            'currency': 'INR',
        }) as mock_create:
            r_create = c.post(
                '/api/create-order',
                data={'django_order_id': order.pk, 'amount': 100},
                content_type='application/json',
            )
        self.assertEqual(r_create.status_code, 200)
        self.assertEqual(mock_create.call_args.kwargs['data']['amount'], 150000)

        # Missing fields -> 400
        r_missing = c.post(
            '/api/verify-payment',
            data={'razorpay_order_id': 'order_RzpMap999'},
            content_type='application/json',
        )
        self.assertEqual(r_missing.status_code, 400)

        # Bad signature -> 400 and order stays unpaid
        r_bad = c.post(
            '/api/verify-payment',
            data={
                'razorpay_order_id': 'order_RzpMap999',
                'razorpay_payment_id': 'pay_Test999',
                'razorpay_signature': 'invalid_sig',
                'django_order_id': order.pk,
            },
            content_type='application/json',
        )
        self.assertEqual(r_bad.status_code, 400)
        order.refresh_from_db()
        self.assertFalse(order.is_paid)
        self.assertEqual(order.payment_state, 'AWAITING')

        # Valid HMAC-SHA256 signature -> 200 and order marked PAID & CONFIRMED
        valid_sig = hmac.new(
            b'rzp_test_secret',
            b'order_RzpMap999|pay_Test999',
            hashlib.sha256,
        ).hexdigest()
        with patch('store.emails.send_resend_email', return_value=True):
            r_good = c.post(
                '/api/verify-payment',
                data={
                    'razorpay_order_id': 'order_RzpMap999',
                    'razorpay_payment_id': 'pay_Test999',
                    'razorpay_signature': valid_sig,
                    'django_order_id': order.pk,
                },
                content_type='application/json',
            )
        self.assertEqual(r_good.status_code, 200)
        self.assertTrue(r_good.json()['success'])
        order.refresh_from_db()
        self.assertTrue(order.is_paid)
        self.assertEqual(order.payment_state, 'CONFIRMED')
        self.assertEqual(order.status, 'CONFIRMED')
        self.assertEqual(order.payment_method, 'RAZORPAY')


class ProductVideoAdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name='Earrings', slug='earrings')
        self.admin_user = User.objects.create_superuser('vid_admin', 'vidadm@example.com', 'PassAdmin!1')

    def test_preview_video_urls_fallback_and_selective_variant_mode(self):
        p = Product.objects.create(
            category=self.cat, title='Cascade Set', sku='CS-01',
            price=Decimal('1500.00'), stock=10, is_active=True, show_preview_video=True,
        )
        c1 = ProductColor.objects.create(product=p, name='Emerald', stock=5, order=1, show_preview_video=False)
        c1.video.name = 'videos/var_one'
        c1.save(update_fields=['video'])
        c2 = ProductColor.objects.create(product=p, name='Blue', stock=5, order=2, show_preview_video=False)
        c2.video.name = 'videos/var_two'
        c2.save(update_fields=['video'])

        # Product show_preview_video=True with no base video falls back to all variant videos in order
        urls = p.preview_video_urls
        self.assertEqual(len(urls), 2)
        self.assertIn('videos/var_one', urls[0])
        self.assertIn('videos/var_two', urls[1])

        # Explicitly ticking a single variant shows only that variant
        c2.show_preview_video = True
        c2.save(update_fields=['show_preview_video'])
        urls_sel = p.preview_video_urls
        self.assertEqual(len(urls_sel), 1)
        self.assertIn('videos/var_two', urls_sel[0])

    def test_admin_save_and_validation_error_preserve_videos(self):
        import json as _json
        import re as _re
        from store.admin import ProductAdminForm

        p = Product.objects.create(
            category=self.cat, title='Studs', sku='ST-01',
            price=Decimal('499.00'), mrp=Decimal('699.00'), stock=10,
            is_active=True, show_preview_video=True,
        )
        p.video.name = 'videos/base_clip'
        p.save(update_fields=['video'])
        c = ProductColor.objects.create(
            product=p, name='Gold', hex_code='#D4AF37', stock=5, is_available=True, show_preview_video=False,
        )
        c.video.name = 'videos/col_clip'
        c.save(update_fields=['video'])

        client = Client()
        client.force_login(self.admin_user)

        # Validation error re-render preserves posted variant video_public_id and show_preview_video
        bad_payload = [{
            'id': c.id, 'name': 'Gold', 'sku': c.sku, 'hex_code': '#D4AF37',
            'price': '499.00', 'mrp': '699.00', 'special_offer_price': '', 'stock': 5,
            'is_available': True, 'show_preview_video': True, 'order': 1,
            'primary_image_choice': None, 'gallery_order': [], 'deleted_gallery_ids': [],
            'uploaded_public_ids': [], 'video_public_id': 'videos/unsaved_new_col_clip',
            'video_deleted': False, 'delete': False,
        }]
        r_err = client.post(f'/admin/store/product/{p.pk}/change/', {
            'category': str(self.cat.pk),
            'title': '',  # Missing required title triggers validation error
            'sku': p.sku,
            'mrp': '699.00',
            'price': '499.00',
            'stock': '10',
            'offer_type': p.offer_type,
            'gallery_images-TOTAL_FORMS': '0',
            'gallery_images-INITIAL_FORMS': '0',
            'gallery_images-MIN_NUM_FORMS': '0',
            'gallery_images-MAX_NUM_FORMS': '1000',
            'product_variants_payload': _json.dumps(bad_payload),
        })
        self.assertEqual(r_err.status_code, 200)
        m = _re.search(r'var initialVariants = (.*?);\s*var variantsList', r_err.content.decode('utf-8'), _re.S)
        self.assertIsNotNone(m)
        rerendered = _json.loads(m.group(1))
        self.assertEqual(rerendered[0]['video_public_id'], 'videos/unsaved_new_col_clip')
        self.assertTrue(rerendered[0]['show_preview_video'])

        # Valid edit save preserves both product video and colour video
        form_obj = ProductAdminForm(instance=p)
        post_data = {}
        for k, f in form_obj.fields.items():
            if k in ('video', 'image', 'sub_categories', 'pair_with', 'occasions_list', 'metal_finish_list'):
                continue
            val = form_obj.initial.get(k)
            if isinstance(val, bool):
                if val:
                    post_data[k] = 'on'
            elif val is not None:
                post_data[k] = str(val)
        post_data.update({
            'title': 'Studs Updated',
            'gallery_images-TOTAL_FORMS': '0',
            'gallery_images-INITIAL_FORMS': '0',
            'gallery_images-MIN_NUM_FORMS': '0',
            'gallery_images-MAX_NUM_FORMS': '1000',
            'product_variants_payload': _json.dumps([{
                'id': c.id, 'name': 'Gold', 'sku': c.sku, 'hex_code': '#D4AF37',
                'price': '499.00', 'mrp': '699.00', 'special_offer_price': '', 'stock': 5,
                'is_available': True, 'show_preview_video': True, 'order': 1,
                'primary_image_choice': None, 'gallery_order': [], 'deleted_gallery_ids': [],
                'uploaded_public_ids': [], 'video_public_id': str(c.video),
                'video_deleted': False, 'delete': False,
            }]),
        })
        r_ok = client.post(f'/admin/store/product/{p.pk}/change/', post_data)
        self.assertEqual(r_ok.status_code, 302)
        p.refresh_from_db()
        c.refresh_from_db()
        self.assertEqual(p.video.name, 'videos/base_clip')
        self.assertEqual(c.video.name, 'videos/col_clip')
        self.assertTrue(c.show_preview_video)

    def test_admin_save_handles_duplicate_variant_names_and_null_order(self):
        import json as _json
        from store.admin import ProductAdminForm

        p = Product.objects.create(
            category=self.cat, title='Resilient Ring', sku='RR-01',
            price=Decimal('499.00'), mrp=Decimal('699.00'), stock=10, is_active=True,
        )
        ProductColor.objects.create(product=p, name='Gold', stock=3, is_available=True)

        client = Client()
        client.force_login(self.admin_user)

        form_obj = ProductAdminForm(instance=p)
        post_data = {}
        for k, f in form_obj.fields.items():
            if k in ('video', 'image', 'sub_categories', 'pair_with', 'occasions_list', 'metal_finish_list'):
                continue
            val = form_obj.initial.get(k)
            if isinstance(val, bool):
                if val:
                    post_data[k] = 'on'
            elif val is not None:
                post_data[k] = str(val)

        post_data.update({
            'gallery_images-TOTAL_FORMS': '0',
            'gallery_images-INITIAL_FORMS': '0',
            'gallery_images-MIN_NUM_FORMS': '0',
            'gallery_images-MAX_NUM_FORMS': '1000',
            'product_variants_payload': _json.dumps([
                {
                    'id': None, 'name': 'Gold', 'sku': 'RR-01-GLD', 'hex_code': '#D4AF37',
                    'price': '499.00', 'mrp': '699.00', 'special_offer_price': '', 'stock': None,
                    'is_available': True, 'show_preview_video': False, 'order': None,
                    'primary_image_choice': None, 'gallery_order': [], 'deleted_gallery_ids': ['bad'],
                    'uploaded_public_ids': [], 'video_public_id': '', 'video_deleted': False, 'delete': False,
                },
            ]),
        })
        r = client.post(f'/admin/store/product/{p.pk}/change/', post_data)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(p.colors.count(), 1)

    def test_gallery_inline_color_choices_scoped_to_product(self):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory
        from store.admin import ProductGalleryInline
        from store.models import ProductGallery

        p1 = Product.objects.create(
            category=self.cat, title='Ring One', sku='R1-01',
            price=Decimal('499.00'), mrp=Decimal('699.00'), stock=5, is_active=True,
        )
        p2 = Product.objects.create(
            category=self.cat, title='Ring Two', sku='R2-01',
            price=Decimal('499.00'), mrp=Decimal('699.00'), stock=5, is_active=True,
        )
        c1 = ProductColor.objects.create(product=p1, name='Gold', stock=5, is_available=True)
        ProductColor.objects.create(product=p2, name='Silver', stock=5, is_available=True)

        inline = ProductGalleryInline(Product, site)
        db_field = ProductGallery._meta.get_field('color')
        rf = RequestFactory()

        req_change = rf.get(f'/admin/store/product/{p1.pk}/change/')
        req_change.user = self.admin_user
        ff_change = inline.formfield_for_foreignkey(db_field, req_change)
        self.assertEqual(list(ff_change.queryset), [c1])

        req_add = rf.get('/admin/store/product/add/')
        req_add.user = self.admin_user
        ff_add = inline.formfield_for_foreignkey(db_field, req_add)
        self.assertEqual(list(ff_add.queryset), [])

    def test_direct_image_upload_signature_targets_and_admin_add_save(self):
        import json as _json
        from django.test import override_settings
        from store.models import ProductGallery

        client = Client()
        client.force_login(self.admin_user)

        with override_settings(CLOUDINARY_STORAGE={'CLOUD_NAME': 'demo', 'API_KEY': 'k', 'API_SECRET': 's'}):
            for target, expected_folder in (
                ('main', 'media/images'),
                ('gallery', 'media/images/gallery'),
                ('variant', 'media/products/variants'),
            ):
                r = client.get(f'/admin/store/product/cloudinary-image-signature/?target={target}')
                self.assertEqual(r.status_code, 200)
                data = _json.loads(r.content)
                self.assertEqual(data['folder'], expected_folder)
                self.assertTrue(data['signature'])

        r_add = client.post('/admin/store/product/add/', {
            'category': self.cat.pk,
            'title': 'Direct Upload Studs',
            'sku': 'DUS-001',
            'price': '499.00',
            'mrp': '699.00',
            'stock': '10',
            'direct_image_public_id': 'media/images/main_direct_test',
            'is_active': 'on',
            'offer_type': 'NONE',
            'gallery_images-TOTAL_FORMS': '4',
            'gallery_images-INITIAL_FORMS': '0',
            'gallery_images-MIN_NUM_FORMS': '0',
            'gallery_images-MAX_NUM_FORMS': '1000',
            'gallery_images-0-direct_image_public_id': 'media/images/gallery/g0',
            'gallery_images-1-direct_image_public_id': 'media/images/gallery/g1',
            'gallery_images-2-direct_image_public_id': 'media/images/gallery/g2',
            'gallery_images-3-direct_image_public_id': 'media/images/gallery/g3',
        })
        self.assertEqual(r_add.status_code, 302)
        prod = Product.objects.get(sku='DUS-001')
        self.assertEqual(prod.image.name, 'media/images/main_direct_test')
        self.assertEqual(
            list(ProductGallery.objects.filter(product=prod).order_by('id').values_list('image', flat=True)),
            [
                'media/images/gallery/g0',
                'media/images/gallery/g1',
                'media/images/gallery/g2',
                'media/images/gallery/g3',
            ],
        )





class OwnerDashboardTests(TestCase):
    """The dashboard, Inventory and Payments pages inside /admin/."""

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(username='boss', email='boss@example.com', password='BossPass!1')
        self.shopper = User.objects.create_user(username='shopper', email='shopper@example.com', password='ShopPass!1')
        self.cat = Category.objects.create(name='Rings', slug='rings')
        self.prod = Product.objects.create(category=self.cat, title='Halo Ring', sku='HR-1', price=Decimal('900.00'), stock=7)
        self.gold = ProductColor.objects.create(product=self.prod, name='Gold', stock=2, order=1)
        self.silver = ProductColor.objects.create(product=self.prod, name='Silver', stock=5, order=2)
        self.plain = Product.objects.create(category=self.cat, title='Plain Band', sku='PB-1', price=Decimal('400.00'), stock=1)
        self.c = Client()
        self.c.force_login(self.admin)

    def _order(self, **kw):
        data = dict(user=self.shopper, full_name='Asha Rao', email='shopper@example.com', mobile_number='9876543210',
                    shipping_address='1 Main Road', city='Delhi', postal_code='110001', amount_paid=Decimal('900.00'))
        data.update(kw)
        return Order.objects.create(**data)

    def test_dashboard_inventory_and_payments_pages_open(self):
        self._order(is_paid=True)
        for url in ('/admin/', '/admin/inventory/', '/admin/payments/', '/admin/payments/?tab=refund&range=all'):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 200, url)
        self.assertContains(self.c.get('/admin/'), 'Stock alerts')

    def test_regular_customers_cannot_open_them(self):
        c = Client()
        c.force_login(self.shopper)
        for url in ('/admin/inventory/', '/admin/payments/'):
            self.assertNotEqual(c.get(url).status_code, 200, url)

    def test_inventory_saves_stock_as_a_change_and_updates_product_total(self):
        url = '/admin/inventory/'
        # A sale happens (gold 2 -> 1) while the page still shows 2; the owner then sets gold to 4.
        ProductColor.objects.filter(pk=self.gold.pk).update(stock=1)
        r = self.c.post(url, {
            f's_c_{self.gold.pk}': '4', f'o_c_{self.gold.pk}': '2',
            f's_c_{self.silver.pk}': '5', f'o_c_{self.silver.pk}': '5',     # unchanged -> ignored
            f's_p_{self.plain.pk}': '9', f'o_p_{self.plain.pk}': '1',
        })
        self.assertEqual(r.status_code, 302)
        self.gold.refresh_from_db(); self.silver.refresh_from_db(); self.plain.refresh_from_db(); self.prod.refresh_from_db()
        self.assertEqual(self.gold.stock, 3)      # 1 (after the sale) + (4 - 2) = 3, the sale is not lost
        self.assertEqual(self.silver.stock, 5)
        self.assertEqual(self.plain.stock, 9)
        self.assertEqual(self.prod.stock, 8)      # product total = 3 + 5

    def test_inventory_rejects_bad_numbers(self):
        self.c.post('/admin/inventory/', {f's_c_{self.gold.pk}': '-3', f'o_c_{self.gold.pk}': '2'})
        self.c.post('/admin/inventory/', {f's_c_{self.gold.pk}': 'abc', f'o_c_{self.gold.pk}': '2'})
        self.gold.refresh_from_db()
        self.assertEqual(self.gold.stock, 2)

    def test_refund_list_and_mark_refunded(self):
        paid_then_cancelled = self._order(is_paid=True, status='CANCELLED')
        self.assertContains(self.c.get('/admin/payments/?tab=refund&range=all'), paid_then_cancelled.order_code)
        self.c.post('/admin/payments/', {'mark_refunded': paid_then_cancelled.pk})
        paid_then_cancelled.refresh_from_db()
        self.assertIsNotNone(paid_then_cancelled.refunded_at)
        self.assertNotContains(self.c.get('/admin/payments/?tab=refund&range=all'),
                               f'name="mark_refunded" value="{paid_then_cancelled.pk}"')

    def test_editing_a_colour_in_the_admin_list_updates_the_product_total(self):
        from store.inventory import recalc_product_stock
        ProductColor.objects.filter(pk=self.gold.pk).update(stock=10)
        recalc_product_stock(self.prod.pk)
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.stock, 15)


class CancelWindowTests(TestCase):
    """Customers may cancel only inside the 1-hour window; the My Orders page shows a countdown."""

    def setUp(self):
        self.user = User.objects.create_user('cw', 'cw@example.com', 'pass12345')
        self.c = Client()
        self.c.login(username='cw', password='pass12345')

    def _order(self, minutes_ago):
        from datetime import timedelta
        from django.utils import timezone
        o = Order.objects.create(
            user=self.user, full_name='Riya Sharma', email='cw@example.com', mobile_number='9876543210',
            shipping_address='22B Connaught Place', city='New Delhi, Delhi', postal_code='110001',
            amount_paid=Decimal('500.00'), payment_method='RAZORPAY', payment_state='AWAITING',
        )
        Order.objects.filter(pk=o.pk).update(date_ordered=timezone.now() - timedelta(minutes=minutes_ago))
        o.refresh_from_db()
        return o

    def test_window_is_one_hour(self):
        self.assertEqual(Order.CANCEL_WINDOW_HOURS, 1)
        self.assertTrue(self._order(59).can_customer_cancel)
        self.assertFalse(self._order(61).can_customer_cancel)

    def test_cannot_cancel_after_the_window(self):
        from unittest.mock import patch
        late = self._order(120)
        with patch('store.emails.send_resend_email', return_value=True):
            self.c.post(reverse('store:cancel_order', args=[late.pk]))
        late.refresh_from_db()
        self.assertNotEqual(late.status, 'CANCELLED')

    def test_can_cancel_inside_the_window(self):
        from unittest.mock import patch
        fresh = self._order(10)
        with patch('store.emails.send_resend_email', return_value=True):
            self.c.post(reverse('store:cancel_order', args=[fresh.pk]))
        fresh.refresh_from_db()
        self.assertEqual(fresh.status, 'CANCELLED')

    def test_my_orders_shows_countdown_or_closed_note(self):
        fresh = self._order(10)
        page = self.c.get(reverse('store:my_orders'))
        self.assertContains(page, 'data-deadline-ts="')
        self.assertContains(page, 'data-window-sec="3600"')
        fresh.delete()
        self._order(120)
        page = self.c.get(reverse('store:my_orders'))
        self.assertNotContains(page, 'data-deadline-ts="')
        self.assertContains(page, 'Cancellation window (1 hour) has closed')


class BuyAgainTests(TestCase):
    """The 'Buy again' button on My Orders puts the earlier items back in the cart."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('ba', 'ba@example.com', 'pass12345')
        self.c = Client()
        self.c.login(username='ba', password='pass12345')
        cat = Category.objects.create(name='Rings', slug='rings-ba')
        self.ring = Product.objects.create(category=cat, title='Halo Ring', sku='HR-BA', price=Decimal('900.00'), stock=5)
        self.gone = Product.objects.create(category=cat, title='Old Ring', sku='OR-BA', price=Decimal('300.00'), stock=0)
        self.order = Order.objects.create(user=self.user, full_name='Asha', email='ba@example.com', mobile_number='9876543210',
                                          shipping_address='1 Main Road', city='Delhi', postal_code='110001',
                                          amount_paid=Decimal('2100.00'), payment_method='RAZORPAY', status='CANCELLED')
        OrderItem.objects.create(order=self.order, product=self.ring, quantity=3, price=Decimal('900.00'))
        OrderItem.objects.create(order=self.order, product=self.gone, quantity=1, price=Decimal('300.00'))

    def test_button_is_shown_even_for_cancelled_orders(self):
        page = self.c.get(reverse('store:my_orders'))
        self.assertContains(page, reverse('store:buy_again', args=[self.order.pk]))

    def test_adds_available_items_and_reports_the_rest(self):
        r = self.c.post(reverse('store:buy_again', args=[self.order.pk]), follow=True)
        self.assertRedirects(r, reverse('store:cart_detail'))
        line = CartItem.objects.get(product=self.ring)
        self.assertEqual(line.quantity, 3)
        self.assertFalse(CartItem.objects.filter(product=self.gone).exists())
        self.assertContains(r, 'Old Ring')

    def test_twice_does_not_exceed_stock_and_other_users_cannot_use_it(self):
        self.c.post(reverse('store:buy_again', args=[self.order.pk]))
        self.c.post(reverse('store:buy_again', args=[self.order.pk]))
        self.assertEqual(CartItem.objects.get(product=self.ring).quantity, 5)      # stock is 5
        other = Client()
        User.objects.create_user('zz', 'zz@example.com', 'pass12345')
        other.login(username='zz', password='pass12345')
        self.assertEqual(other.post(reverse('store:buy_again', args=[self.order.pk])).status_code, 404)
        self.assertEqual(self.c.get(reverse('store:buy_again', args=[self.order.pk])).status_code, 405)


class AdminHomeLayoutTests(TestCase):
    """The admin home is split into tabs so the owner does not have to scroll."""

    def setUp(self):
        self.admin = User.objects.create_superuser(username='boss2', email='b2@example.com', password='BossPass!1')
        self.c = Client()
        self.c.force_login(self.admin)

    def test_home_has_tabs_and_grouped_sections(self):
        page = self.c.get('/admin/')
        self.assertEqual(page.status_code, 200)
        for text in ('mc-tabs', 'data-tab="sections"', 'data-tab="activity"', 'Orders &amp; customers',
                     'Products &amp; categories', 'Login &amp; security'):
            self.assertContains(page, text)
        self.assertContains(page, '/admin/store/order/')
        self.assertContains(page, '/admin/store/product/add/')


class ShippingPageAndProductFormTests(TestCase):
    """Orders-to-ship page, packing slips, e-mailing bulk actions, and the tabbed product form."""

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(username='boss3', email='b3@example.com', password='BossPass!1')
        self.shopper = User.objects.create_user(username='shop3', email='s3@example.com', password='ShopPass!1')
        self.cat = Category.objects.create(name='Rings', slug='rings3')
        self.prod = Product.objects.create(category=self.cat, title='Halo Ring', sku='HR-3', price=Decimal('900.00'), stock=7)
        self.c = Client()
        self.c.force_login(self.admin)

    def _order(self, **kw):
        data = dict(user=self.shopper, full_name='Asha Rao', email='s3@example.com', mobile_number='9876543210',
                    shipping_address='1 Main Road', city='Delhi', postal_code='110001', amount_paid=Decimal('900.00'),
                    payment_method='RAZORPAY')
        data.update(kw)
        o = Order.objects.create(**data)
        OrderItem.objects.create(order=o, product=self.prod, quantity=1, price=Decimal('900.00'))
        return o

    def test_ship_page_lists_paid_orders_only_and_is_staff_only(self):
        paid = self._order(is_paid=True)
        unpaid = self._order()
        page = self.c.get('/admin/ship/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, paid.order_code)
        self.assertNotContains(page, unpaid.order_code)
        self.assertContains(page, 'Accept')
        self.assertContains(page, 'To accept')
        self.assertContains(page, 'accept_selected')
        shopper = Client()
        shopper.force_login(self.shopper)
        self.assertEqual(shopper.get('/admin/ship/').status_code, 302)

    def test_one_click_ship_needs_accept_first_then_saves_courier_and_emails(self):
        from unittest.mock import patch
        o = self._order(is_paid=True)
        with patch('store.emails.send_order_status_email') as mail:
            self.c.post('/admin/ship/', {'ship': o.pk, f'courier_{o.pk}': 'DTDC', f'tracking_{o.pk}': 'DTDC12345'})
            o.refresh_from_db()
            self.assertNotEqual(o.status, 'SHIPPED')          # not accepted yet
            self.c.post('/admin/ship/', {'accept': o.pk})
            o.refresh_from_db()
            self.assertEqual(o.status, 'ACCEPTED')
            self.c.post('/admin/ship/', {'rtd': o.pk})
            o.refresh_from_db()
            self.assertEqual(o.status, 'RTD')
            self.c.post('/admin/ship/', {'ship': o.pk, f'courier_{o.pk}': 'DTDC', f'tracking_{o.pk}': 'DTDC12345'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')
        self.assertEqual(o.tracking_number, 'DTDC12345')
        self.assertEqual(o.courier, 'DTDC')
        self.assertEqual(mail.call_count, 2)          # one e-mail for "accepted", one for "shipped"

    def test_ship_straight_from_accepted_and_courier_must_be_valid(self):
        o = self._order(is_paid=True, status='ACCEPTED')
        self.c.post('/admin/ship/', {'ship': o.pk, f'courier_{o.pk}': 'Nonsense', f'tracking_{o.pk}': 'X1'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'ACCEPTED')
        self.c.post('/admin/ship/', {'ship': o.pk, f'courier_{o.pk}': 'delhivery', f'tracking_{o.pk}': 'X1'})
        o.refresh_from_db()
        self.assertEqual((o.status, o.courier), ('SHIPPED', 'Delhivery'))

    def test_unpaid_or_cancelled_order_cannot_be_accepted_or_shipped(self):
        unpaid = self._order()
        self.c.post('/admin/ship/', {'accept': unpaid.pk})
        unpaid.refresh_from_db()
        self.assertNotIn(unpaid.status, ('ACCEPTED', 'SHIPPED'))
        cancelled = self._order(is_paid=True, status='CANCELLED')
        self.c.post('/admin/ship/', {'ship': cancelled.pk, f'courier_{cancelled.pk}': 'DTDC', f'tracking_{cancelled.pk}': 'T'})
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, 'CANCELLED')

    def test_mark_delivered_owner_only_flow(self):
        o = self._order(is_paid=True, status='SHIPPED')
        self.c.post('/admin/ship/?tab=shipped', {'delivered': o.pk})
        o.refresh_from_db()
        self.assertEqual(o.status, 'DELIVERED')

    def test_owner_reject_cancels_restores_stock_and_lists_refund(self):
        o = self._order(is_paid=True)
        self.c.post('/admin/ship/', {'reject': o.pk, f'reason_{o.pk}': 'Out of stock'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'CANCELLED')
        self.assertIn('Out of stock', o.reject_reason)
        self.assertContains(self.c.get('/admin/payments/'), o.order_code)

    def test_reject_request_then_owner_approves_or_declines(self):
        a = self._order(is_paid=True)
        b = self._order(is_paid=True)
        for o in (a, b):
            self.c.post('/admin/ship/', {'request_reject': o.pk, f'reason_{o.pk}': 'Address incomplete or suspicious'})
            o.refresh_from_db()
            self.assertTrue(o.reject_requested)
            self.assertNotEqual(o.status, 'CANCELLED')
        self.c.post('/admin/ship/', {'accept': a.pk})          # cannot accept while a reject is pending
        a.refresh_from_db()
        self.assertNotEqual(a.status, 'ACCEPTED')
        self.c.post('/admin/ship/', {'approve_reject': a.pk})
        self.c.post('/admin/ship/', {'decline_reject': b.pk})
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual(a.status, 'CANCELLED')
        self.assertFalse(b.reject_requested)
        self.assertNotEqual(b.status, 'CANCELLED')

    def _helper(self):
        from django.contrib.auth.models import Group, Permission, User
        g, _ = Group.objects.get_or_create(name='Order handlers')
        g.permissions.add(Permission.objects.get(content_type__app_label='store', codename='view_order'))
        u = User.objects.create_user('packer', 'p@example.com', 'pw12345!x', is_staff=True)
        u.groups.add(g)
        c = Client()
        c.force_login(u)
        return c

    def test_helper_can_accept_rtd_request_reject_and_ship_but_nothing_else(self):
        c = self._helper()
        o = self._order(is_paid=True)
        self.assertEqual(c.get('/admin/ship/').status_code, 200)
        c.post('/admin/ship/', {'accept': o.pk})
        c.post('/admin/ship/', {'rtd': o.pk})
        o.refresh_from_db()
        self.assertEqual(o.status, 'RTD')
        c.post('/admin/ship/', {'ship': o.pk, f'courier_{o.pk}': 'Blue Dart', f'tracking_{o.pk}': 'BD1'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')
        # owner-only things are refused
        for data in ({'delivered': o.pk}, {'reject': o.pk}, {'approve_reject': o.pk}, {'decline_reject': o.pk}):
            self.assertEqual(c.post('/admin/ship/', data).status_code, 403)
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')
        self.assertEqual(c.get('/admin/payments/').status_code, 403)
        self.assertEqual(c.get(f'/admin/store/order/{o.pk}/change/').status_code, 200)          # view only
        r = c.post(f'/admin/store/order/{o.pk}/change/', {'status': 'DELIVERED'})
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')

    def test_helper_cannot_run_order_list_actions(self):
        c = self._helper()
        o = self._order(is_paid=True)
        c.post('/admin/store/order/', {'action': 'mark_shipped', '_selected_action': [o.pk]})
        o.refresh_from_db()
        self.assertNotEqual(o.status, 'SHIPPED')

    def test_shopper_without_group_cannot_use_desk(self):
        from django.contrib.auth.models import User
        u = User.objects.create_user('plain', 'x@example.com', 'pw12345!x', is_staff=True)
        c = Client()
        c.force_login(u)
        self.assertEqual(c.get('/admin/ship/').status_code, 403)

    def test_bulk_accept_and_rtd(self):
        a = self._order(is_paid=True)
        b = self._order(is_paid=True)
        self.c.post('/admin/ship/', {'accept_selected': 1, 'sel': [a.pk, b.pk]})
        self.c.post('/admin/ship/', {'rtd_selected': 1, 'sel': [a.pk]})
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((a.status, b.status), ('RTD', 'ACCEPTED'))

    def test_label_page_default_3x5_and_4x6(self):
        a = self._order(is_paid=True, status='ACCEPTED')
        b = self._order(is_paid=True, status='ACCEPTED', full_name='Meera Iyer')
        page = self.c.get(f'/admin/orders/label/?ids={a.pk},{b.pk}')
        self.assertContains(page, 'size:3in 5in')
        for t in (a.order_code, b.order_code, 'Asha Rao', 'Meera Iyer', '1 Main Road'):
            self.assertContains(page, t)
        self.assertContains(self.c.get(f'/admin/orders/label/?ids={a.pk}&size=4x6'), 'size:4in 6in')
        self.assertContains(self.c.get(f'/admin/orders/label/?ids={a.pk}&size=9x9'), 'size:3in 5in')

    def test_label_uses_shop_sender_settings(self):
        a = self._order(is_paid=True, status='ACCEPTED')
        with override_settings(SHOP_NAME='MAPScart Atelier', SHOP_RETURN_ADDRESS='42 Jewellery Lane, New Delhi 110001', SHOP_PHONE='+91-99532-35557'):
            page = self.c.get(f'/admin/orders/label/?ids={a.pk}')
            self.assertContains(page, 'MAPScart Atelier')
            self.assertContains(page, '42 Jewellery Lane, New Delhi 110001')
            self.assertContains(page, '+91-99532-35557')

    def _csv(self, rows):
        from django.core.files.uploadedfile import SimpleUploadedFile
        text = 'Order ID,Courier,Tracking Number\n' + '\n'.join(','.join(r) for r in rows)
        return SimpleUploadedFile('c.csv', text.encode('utf-8'), content_type='text/csv')

    def test_courier_upload_check_only_changes_nothing_then_apply_ships(self):
        from unittest.mock import patch
        ok = self._order(is_paid=True, status='ACCEPTED')
        new = self._order(is_paid=True)                                  # not accepted
        rows = [[ok.order_code, 'DTDC', 'T100'], [new.order_code, 'DTDC', 'T101'], ['MC-ZZZZZZ', 'DTDC', 'T102'],
                [ok.order_code, 'DTDC', 'T103']]
        r = self.c.post('/admin/orders/courier-upload/', {'sheet': self._csv(rows), 'preview': '1'})
        self.assertContains(r, 'nothing was changed')
        ok.refresh_from_db()
        self.assertEqual(ok.status, 'ACCEPTED')
        with patch('store.emails.send_order_status_email') as mail:
            r = self.c.post('/admin/orders/courier-upload/', {'sheet': self._csv(rows)})
        ok.refresh_from_db(); new.refresh_from_db()
        self.assertEqual((ok.status, ok.courier, ok.tracking_number), ('SHIPPED', 'DTDC', 'T100'))
        self.assertNotEqual(new.status, 'SHIPPED')
        self.assertContains(r, 'appears twice')
        self.assertContains(r, 'not found')
        self.assertEqual(mail.call_count, 1)

    def test_courier_upload_bad_files_and_helper_allowed(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.c.post('/admin/orders/courier-upload/', {'sheet': SimpleUploadedFile('a.txt', b'x')})
        self.assertContains(r, 'Please upload the Excel')
        r = self.c.post('/admin/orders/courier-upload/', {'sheet': SimpleUploadedFile('a.csv', b'A,B\n1,2')})
        self.assertContains(r, 'headings')
        o = self._order(is_paid=True, status='RTD')
        c = self._helper()
        c.post('/admin/orders/courier-upload/', {'sheet': self._csv([[o.order_code, 'Delhivery', 'D9']])})
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')

    def test_refund_now_calls_razorpay_once_and_marks_refunded(self):
        from unittest.mock import MagicMock, patch
        o = self._order(is_paid=True, status='CANCELLED', razorpay_payment_id='pay_TEST1')
        client = MagicMock()
        client.payment.fetch.return_value = {'amount': 90000, 'amount_refunded': 0, 'status': 'captured'}
        client.payment.refund.return_value = {'id': 'rfnd_TEST1'}
        with patch('store.razorpay_service.get_razorpay_client', return_value=client):
            self.c.post('/admin/payments/', {'refund_now': o.pk})
            self.c.post('/admin/payments/', {'refund_now': o.pk})          # double click: must not refund twice
        o.refresh_from_db()
        self.assertIsNotNone(o.refunded_at)
        self.assertEqual(o.refund_id, 'rfnd_TEST1')
        self.assertEqual(client.payment.refund.call_count, 1)
        args = client.payment.refund.call_args[0]
        self.assertEqual(args[0], 'pay_TEST1')
        self.assertEqual(args[1]['amount'], 90000)

    def test_refund_failure_leaves_order_in_refund_list(self):
        from unittest.mock import MagicMock, patch
        from razorpay.errors import BadRequestError
        o = self._order(is_paid=True, status='CANCELLED', razorpay_payment_id='pay_TEST2')
        client = MagicMock()
        client.payment.fetch.return_value = {'amount': 90000, 'amount_refunded': 0, 'status': 'captured'}
        client.payment.refund.side_effect = BadRequestError('Insufficient balance')
        with patch('store.razorpay_service.get_razorpay_client', return_value=client):
            self.c.post('/admin/payments/', {'refund_now': o.pk})
        o.refresh_from_db()
        self.assertIsNone(o.refunded_at)

    def test_already_refunded_at_razorpay_is_just_marked(self):
        from unittest.mock import MagicMock, patch
        o = self._order(is_paid=True, status='CANCELLED', razorpay_payment_id='pay_TEST3')
        client = MagicMock()
        client.payment.fetch.return_value = {'amount': 90000, 'amount_refunded': 90000, 'status': 'refunded'}
        with patch('store.razorpay_service.get_razorpay_client', return_value=client):
            self.c.post('/admin/payments/', {'refund_now': o.pk})
        o.refresh_from_db()
        self.assertIsNotNone(o.refunded_at)
        self.assertEqual(client.payment.refund.call_count, 0)

    def test_reject_with_refund_tick_refunds_in_one_go_but_helper_never_can(self):
        from unittest.mock import MagicMock, patch
        o = self._order(is_paid=True, razorpay_payment_id='pay_TEST4')
        client = MagicMock()
        client.payment.fetch.return_value = {'amount': 90000, 'amount_refunded': 0, 'status': 'captured'}
        client.payment.refund.return_value = {'id': 'rfnd_4'}
        with patch('store.razorpay_service.get_razorpay_client', return_value=client):
            self.c.post('/admin/ship/', {'reject': o.pk, f'reason_{o.pk}': 'Other', f'refund_{o.pk}': '1'})
        o.refresh_from_db()
        self.assertEqual((o.status, o.refund_id), ('CANCELLED', 'rfnd_4'))
        h = self._helper()
        self.assertEqual(h.post('/admin/payments/', {'refund_now': o.pk}).status_code, 403)

    def test_evidence_sign_save_and_show(self):
        from django.test import override_settings
        o = self._order(is_paid=True, status='ACCEPTED')
        cfg = {'CLOUD_NAME': 'democloud', 'API_KEY': '123', 'API_SECRET': 'sekret'}
        with override_settings(CLOUDINARY_STORAGE=cfg):
            r = self.c.post('/admin/orders/evidence-sign/')
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual((data['cloud'], data['folder']), ('democloud', 'order-evidence'))
            self.assertNotIn('sekret', r.content.decode())
            self.assertEqual(self.c.get('/admin/orders/evidence-sign/').status_code, 403)
            bad = self.c.post('/admin/orders/evidence-save/', {'order': o.pk, 'url': 'https://evil.example/x.jpg'})
            self.assertEqual(bad.status_code, 400)
            good = {'order': o.pk, 'url': 'https://res.cloudinary.com/democloud/video/upload/v1/order-evidence/a.mp4',
                    'resource_type': 'video', 'file_name': 'parcel.mp4', 'note': 'opened on arrival'}
            self.assertEqual(self.c.post('/admin/orders/evidence-save/', good).status_code, 200)
            h = self._helper()
            self.assertEqual(h.post('/admin/orders/evidence-sign/').status_code, 200)
            self.assertEqual(h.post('/admin/orders/evidence-save/', good).status_code, 200)
        self.assertEqual(o.evidence.count(), 2)
        self.assertEqual(o.evidence.first().kind, 'video')
        self.assertContains(self.c.get('/admin/ship/?tab=packing'), 'parcel.mp4')
        from django.contrib.auth.models import User
        plain = Client()
        plain.force_login(User.objects.create_user('np', 'n@example.com', 'pw12345!x', is_staff=True))
        self.assertEqual(plain.post('/admin/orders/evidence-sign/').status_code, 403)

    def test_courier_template_download_lists_ready_orders(self):
        o = self._order(is_paid=True, status='ACCEPTED')
        r = self.c.get('/admin/orders/courier-template/?fmt=csv')
        self.assertEqual(r.status_code, 200)
        text = r.content.decode('utf-8-sig')
        self.assertTrue(text.startswith('Order ID,Courier,Tracking Number'))
        self.assertIn(o.order_code, text)
        x = self.c.get('/admin/orders/courier-template/')
        self.assertEqual(x.status_code, 200)
        self.assertIn(x['Content-Type'].split(';')[0], ('text/csv', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))

    def test_packing_slip_shows_address_items_and_prints_several(self):
        a = self._order(is_paid=True)
        b = self._order(is_paid=True, full_name='Meera Iyer')
        page = self.c.get(f'/admin/orders/slip/?ids={a.pk},{b.pk}')
        self.assertEqual(page.status_code, 200)
        for text in (a.order_code, b.order_code, 'Asha Rao', 'Meera Iyer', '1 Main Road', 'Halo Ring'):
            self.assertContains(page, text)

    def test_bulk_mark_shipped_action_now_emails_the_customer(self):
        from unittest.mock import patch
        o = self._order(is_paid=True)
        with patch('store.emails.send_order_status_email') as mail:
            self.c.post('/admin/store/order/', {'action': 'mark_shipped', '_selected_action': [o.pk]})
        o.refresh_from_db()
        self.assertEqual(o.status, 'SHIPPED')
        self.assertEqual(mail.call_count, 1)

    def test_print_slips_action_redirects_to_slip_page(self):
        o = self._order(is_paid=True)
        r = self.c.post('/admin/store/order/', {'action': 'print_packing_slips', '_selected_action': [o.pk]})
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'/admin/orders/slip/?ids={o.pk}', r['Location'])

    def test_dashboard_links_to_ship_page(self):
        self._order(is_paid=True)
        home = self.c.get('/admin/')
        self.assertContains(home, '/admin/ship/')
        self.assertContains(home, 'Order desk')

    def test_product_form_is_split_into_named_groups_with_tabs_script(self):
        page = self.c.get('/admin/store/product/add/')
        self.assertEqual(page.status_code, 200)
        for text in ('Basic Details', 'Price &amp; Stock', 'Photos &amp; Video', 'admin_product_tabs.js'):
            self.assertContains(page, text)
        change = self.c.get(f'/admin/store/product/{self.prod.pk}/change/')
        self.assertEqual(change.status_code, 200)
        self.assertContains(change, 'id_price')
        self.assertContains(change, 'id_stock')


class ProductFormChecksTests(TestCase):
    """Safety checks on the Add/Edit product form."""

    def setUp(self):
        self.cat = Category.objects.create(name='Rings', slug='rings-fc')

    def _form(self, **over):
        from store.admin import ProductAdminForm
        data = {'category': self.cat.pk, 'title': 'Test Ring', 'price': '499.00', 'mrp': '699.00', 'stock': '5',
                'offer_type': 'NONE', 'brand': 'MAPSCART'}
        data.update(over)
        return ProductAdminForm(data=data)

    def test_normal_prices_are_accepted(self):
        f = self._form()
        self.assertTrue(f.is_valid(), f.errors.as_text())

    def test_mrp_lower_than_price_is_rejected(self):
        f = self._form(price='999.00', mrp='500.00')
        self.assertFalse(f.is_valid())
        self.assertIn('mrp', f.errors)

    def test_zero_price_is_rejected_and_blank_mrp_is_fine(self):
        self.assertIn('price', self._form(price='0').errors)
        self.assertTrue(self._form(mrp='').is_valid())

    def test_every_editable_product_field_is_on_the_form_exactly_once(self):
        from store.admin import ProductAdmin
        names = []
        for _title, opts in ProductAdmin.fieldsets:
            for item in opts['fields']:
                names.extend(item if isinstance(item, (tuple, list)) else [item])
        self.assertEqual(len(names), len(set(names)), 'a field appears twice in the product fieldsets')
        model_fields = {f.name for f in Product._meta.get_fields()
                        if getattr(f, 'editable', False) and not f.auto_created and not f.is_relation or
                        f.name in ('category', 'sub_categories', 'pair_with', 'offer_partner_product')}
        covered = set(names)
        for f in model_fields:
            if f in ('occasions', 'metal_finish'):           # edited through occasions_list / metal_finish_list
                continue
            self.assertIn(f, covered, f'{f} is missing from the product page')
        self.assertTrue({'occasions_list', 'metal_finish_list'} <= covered)


class AdminTopMenuTests(TestCase):
    """The menu bar that stays at the top of every admin page."""

    def setUp(self):
        self.admin = User.objects.create_superuser(username='boss4', email='b4@example.com', password='BossPass!1')
        self.c = Client()
        self.c.force_login(self.admin)

    def test_menu_is_on_home_list_form_and_custom_pages(self):
        for url in ('/admin/', '/admin/store/product/', '/admin/store/product/add/', '/admin/store/order/',
                    '/admin/inventory/', '/admin/payments/', '/admin/ship/'):
            page = self.c.get(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertContains(page, 'id="mc-nav"', msg_prefix=url)

    def test_menu_links_reach_every_main_area(self):
        page = self.c.get('/admin/')
        for href in ('/admin/ship/', '/admin/payments/', '/admin/inventory/', '/admin/store/order/',
                     '/admin/store/product/', '/admin/store/product/add/', '/admin/store/coupon/',
                     '/admin/auth/user/', '/admin/store/paymentsettings/'):
            self.assertContains(page, f'href="{href}"')

    def test_no_menu_for_anonymous_visitors_and_left_list_is_gone(self):
        anon = Client().get('/admin/login/')
        self.assertNotContains(anon, 'id="mc-nav"')
        self.assertNotContains(self.c.get('/admin/'), 'id="nav-sidebar"')

    def test_header_shows_the_shop_logo(self):
        self.assertContains(self.c.get('/admin/'), 'store/img/admin-logo.png')

    def test_product_page_loads_photo_preview_script_and_fixed_header_css(self):
        for url in ('/admin/', '/admin/store/product/add/'):
            self.assertContains(self.c.get(url), 'store/js/admin_gallery_preview.js')
        import os
        from django.conf import settings
        css = open(os.path.join(settings.BASE_DIR, 'store', 'static', 'store', 'css', 'admin_theme.css'), encoding='utf-8').read()
        self.assertIn('#header { position: fixed;', css)


class PickListFieldTests(TestCase):
    """Product type and Brand are pick-from-a-list fields, so spelling mistakes cannot get in."""

    def setUp(self):
        self.cat = Category.objects.create(name='Neck', slug='neck-pl')
        Product.objects.create(category=self.cat, title='Existing', price=Decimal('100'), mrp=Decimal('150'), stock=1,
                               brand='MAPSCART', product_type='Necklace')

    def _form(self, **over):
        from store.admin import ProductAdminForm
        data = {'category': self.cat.pk, 'title': 'New piece', 'price': '499.00', 'mrp': '699.00', 'stock': '5',
                'offer_type': 'NONE', 'brand': 'MAPSCART', 'product_type': 'Earrings'}
        data.update(over)
        return ProductAdminForm(data=data)

    def test_list_pick_is_saved_as_is(self):
        f = self._form()
        self.assertTrue(f.is_valid(), f.errors.as_text())
        self.assertEqual(f.cleaned_data['product_type'], 'Earrings')

    def test_value_that_is_not_in_the_list_is_rejected(self):
        f = self._form(product_type='Earing')
        self.assertFalse(f.is_valid())
        self.assertIn('product_type', f.errors)

    def test_add_new_with_blank_name_is_rejected(self):
        f = self._form(product_type='__new__', product_type_new='  ')
        self.assertFalse(f.is_valid())
        self.assertIn('product_type_new', f.errors)

    def test_add_new_reuses_the_existing_spelling(self):
        f = self._form(product_type='__new__', product_type_new='  necklace ')
        self.assertTrue(f.is_valid(), f.errors.as_text())
        self.assertEqual(f.cleaned_data['product_type'], 'Necklace')

    def test_add_new_creates_a_tidy_new_value(self):
        f = self._form(product_type='__new__', product_type_new='maang   tikka')
        self.assertTrue(f.is_valid(), f.errors.as_text())
        self.assertEqual(f.cleaned_data['product_type'], 'Maang Tikka')

    def test_brand_is_locked_to_mapscart(self):
        from store.admin import ProductAdminForm
        f = self._form(brand='Anything Else')          # a tampered or old value is ignored
        self.assertTrue(f.is_valid(), f.errors.as_text())
        self.assertEqual(f.cleaned_data['brand'], 'MAPSCART')
        self.assertTrue(f.fields['brand'].disabled)
        self.assertEqual([v for v, _ in f.fields['brand'].choices], ['MAPSCART'])
        self.assertNotIn('brand_new', f.fields)

    def test_old_brand_spelling_becomes_mapscart(self):
        from store.admin import ProductAdminForm
        old = Product.objects.create(category=self.cat, title='Old one', price=Decimal('100'), mrp=Decimal('150'), stock=1,
                                     brand='MAPSKART', product_type='Necklace')
        g = ProductAdminForm(instance=old)
        self.assertEqual(g.initial['brand'], 'MAPSCART')

    def test_add_page_loads_with_the_lists(self):
        admin = User.objects.create_superuser(username='boss5', email='b5@example.com', password='BossPass!1')
        c = Client(); c.force_login(admin)
        page = c.get('/admin/store/product/add/')
        self.assertContains(page, '+ Add new...')
        self.assertContains(page, 'store/js/admin_new_choice.js')


class PageTitleOnceTests(TestCase):
    def test_custom_admin_pages_show_their_title_once(self):
        admin = User.objects.create_superuser(username='boss6', email='b6@example.com', password='BossPass!1')
        c = Client(); c.force_login(admin)
        for url in ('/admin/ship/', '/admin/payments/', '/admin/inventory/'):
            page = c.get(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertEqual(page.content.decode().count('<h1'), 1, url + ' shows its title more than once')


class ShippingFeeTests(TestCase):
    """India is free; abroad costs $12 (Gulf / Asia) or $15 (rest of world) unless the goods are above $75."""

    def test_fee_rules(self):
        from store.address import shipping_fee
        self.assertEqual(shipping_fee('IN', Decimal('100')), Decimal('0.00'))
        self.assertEqual(shipping_fee('GB', Decimal('300')), Decimal('1275.00'))       # $15 x 85
        self.assertEqual(shipping_fee('AE', Decimal('300')), Decimal('1020.00'))       # $12 x 85
        self.assertEqual(shipping_fee('US', Decimal('6375')), Decimal('0.00'))         # exactly $75 = free
        self.assertEqual(shipping_fee('US', Decimal('6374')), Decimal('1275.00'))

    @override_settings(USD_TO_INR=90)
    def test_rate_can_be_changed(self):
        from store.address import shipping_fee
        self.assertEqual(shipping_fee('GB', Decimal('300')), Decimal('1350.00'))

    def test_checkout_adds_fee_and_wrong_total_is_refused(self):
        cat = Category.objects.create(name='Studs', slug='studs-fee')
        prod = Product.objects.create(category=cat, title='Fee Studs', sku='FS-1', price=Decimal('300.00'), stock=9)
        user = User.objects.create_user(username='feebuyer', email='fb@example.com', password='BuyerPass!1')
        c = Client(); c.force_login(user)
        c.post(reverse('store:add_cart', args=[prod.pk]))
        data = {'full_name': 'Buyer', 'email': 'fb@example.com', 'mobile_number': '07911123456', 'flat_no': '1',
                'street_area': 'High St', 'landmark': '', 'city': 'London', 'state': '', 'postal_code': 'SW1A 1AA',
                'country': 'GB', 'expected_total': '300.00'}
        bad = c.post(reverse('store:checkout'), data, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()['updated_total'], '1575.00')
        self.assertEqual(Order.objects.count(), 0)
        data['expected_total'] = '1575.00'
        self.assertEqual(c.post(reverse('store:checkout'), data).status_code, 302)
        o = Order.objects.get()
        self.assertEqual((o.shipping_fee, o.amount_paid), (Decimal('1275.00'), Decimal('1575.00')))


class CategoryIsolationTests(TestCase):
    """A stud must never show up under Bracelets, even if a wrong style was ticked on it."""

    def setUp(self):
        cache.clear()
        self.ear = Category.objects.create(name='Earrings', slug='earrings')
        self.brc = Category.objects.create(name='Bracelets', slug='bracelets')
        self.studs = Category.objects.create(name='Studs & Solitaires', slug='studs-solitaires', parent=self.ear)
        self.hath = Category.objects.create(name='Hathphool', slug='hathphool', parent=self.brc)
        self.stud = Product.objects.create(category=self.studs, title='Royal Trinity Stud', sku='RTS-1', price=Decimal('129'), stock=3)
        self.stud.sub_categories.add(self.hath)            # the mistake: a bracelet style ticked on a stud
        self.band = Product.objects.create(category=self.hath, title='Empress Hathphool', sku='EH-1', price=Decimal('2600'), stock=3)

    def test_filter_by_bracelets_excludes_the_stud(self):
        from store.catalog import product_matches
        stud = Product.objects.prefetch_related('sub_categories__parent').select_related('category__parent').get(pk=self.stud.pk)
        band = Product.objects.prefetch_related('sub_categories__parent').select_related('category__parent').get(pk=self.band.pk)
        self.assertFalse(product_matches(stud, {'cat': 'bracelets'}))
        self.assertTrue(product_matches(band, {'cat': 'bracelets'}))
        self.assertTrue(product_matches(stud, {'cat': 'earrings'}))

    def test_wrong_style_is_ignored_in_style_tags(self):
        self.assertNotIn('hathphool', Product.objects.get(pk=self.stud.pk).style_tags)

    def test_bracelet_collection_page_does_not_list_the_stud(self):
        page = self.client.get(reverse('store:collection_detail', args=['bracelets']))
        self.assertContains(page, 'Empress Hathphool')
        self.assertNotContains(page, 'Royal Trinity Stud')

    def test_server_filter_on_home_shop_all(self):
        page = self.client.get(reverse('store:all_products') + '?cat=bracelets')
        self.assertEqual(page.status_code, 200)
        shop_all_items = list(page.context['page_obj'].object_list)
        self.assertEqual([p.pk for p in shop_all_items], [self.band.pk])
        html = page.content.decode('utf-8')
        shop_all_section = html.split('id="all-products"', 1)[1].split('</section>', 1)[0]
        self.assertIn('Empress Hathphool', shop_all_section)
        self.assertNotIn('Royal Trinity Stud', shop_all_section)


class HomeSectionsDifferTests(TestCase):
    def setUp(self):
        cache.clear()
        from django.core.files.uploadedfile import SimpleUploadedFile
        gif = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')
        self.cats = [Category.objects.create(name=n, slug=n.lower()) for n in ('Earrings', 'Necklaces', 'Rings', 'Bracelets')]
        self.products = []
        for i in range(24):
            p = Product.objects.create(category=self.cats[i % 4], title=f'Piece {i}', sku=f'HS-{i}', price=Decimal('500'), stock=5,
                                       image=SimpleUploadedFile(f'p{i}.gif', gif, content_type='image/gif'))
            self.products.append(p)

    def test_featured_mix_gives_one_of_each_category_in_the_first_row(self):
        from store.catalog import featured_mix
        mixed = featured_mix(self.products)
        self.assertEqual(len({p.category_id for p in mixed[:4]}), 4)
        self.assertEqual(len(mixed), len(self.products))

    def test_home_sections_have_different_top_rows(self):
        resp = self.client.get(reverse('store:all_products'))
        self.assertEqual(resp.status_code, 200)
        ctx = resp.context
        best = [p.pk for p in ctx['trending_products'][:4]]
        trend = [p.pk for p in ctx['trending_items'][:4]]
        shop = [p.pk for p in ctx['page_obj'].object_list[:4]]
        self.assertFalse(set(best) & set(trend))
        self.assertFalse(set(shop) & set(trend))
        self.assertFalse(set(shop) & set(best))


class PolicyPagesTests(TestCase):
    def test_shipping_and_return_policy_pages_and_footer_links(self):
        for name, text in (('shipping_policy', 'DDU'), ('return_policy', 'no-return')):
            r = self.client.get(reverse('store:' + name))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, text)
            self.assertContains(r, 'support@mapscart.com')
        home = self.client.get(reverse('store:faq'))
        self.assertContains(home, reverse('store:shipping_policy'))
        self.assertContains(home, reverse('store:return_policy'))
        self.assertContains(home, 'support@mapscart.com')
        self.assertContains(home, 'Above $75')
        self.assertNotContains(home, 'Free delivery on all products')


class AddressRulesTests(TestCase):
    """Country-aware delivery address checks."""

    def test_india_needs_state_and_six_digit_pin(self):
        from store.address import clean_address
        ok, err = clean_address('IN', 'Delhi', '110 001', '+91 98765 43210')
        self.assertIsNone(err)
        self.assertEqual((ok['postal_code'], ok['mobile_number'], ok['country']), ('110001', '9876543210', 'India'))
        self.assertIsNotNone(clean_address('IN', '', '110001', '9876543210')[1])          # state missing
        self.assertIsNotNone(clean_address('IN', 'Delhi', '11001', '9876543210')[1])      # PIN too short
        self.assertIsNotNone(clean_address('IN', 'Nowhere Land', '110001', '9876543210')[1])
        self.assertIsNotNone(clean_address('IN', 'Delhi', '110001', '12345')[1])          # phone too short

    def test_only_rich_countries_are_open_by_default(self):
        from store.address import clean_address, shipping_countries
        open_ = shipping_countries()
        self.assertEqual(open_[0], 'IN')
        for code in ('US', 'GB', 'AE', 'SG', 'DE', 'JP'):
            self.assertIn(code, open_)
        for code in ('PK', 'LK', 'BD', 'NP', 'AF', 'NG'):
            self.assertNotIn(code, open_)
        err = clean_address('PK', '', '54000', '3001234567', 'PK')[1]
        self.assertIn("don't deliver", err)

    def test_every_country_can_be_opened_with_all(self):
        import os
        from unittest.mock import patch
        from store.address import clean_address, shipping_countries
        with patch.dict(os.environ, {'SHIP_TO_COUNTRIES': 'ALL'}):
            self.assertGreater(len(shipping_countries()), 150)
            ok, err = clean_address('BR', 'Sao Paulo', '01310-100', '11987654321', 'BR')
            self.assertIsNone(err)
            ok, err = clean_address('PE', '', '', '987654321', 'PE')        # a country with only the simple rules
            self.assertIsNone(err)
            self.assertEqual(ok['mobile_number'], '+51987654321')
        with patch.dict(os.environ, {'SHIP_TO_COUNTRIES': 'IN'}):
            self.assertEqual(shipping_countries(), ['IN'])
            self.assertIsNotNone(clean_address('US', 'Texas', '75001', '2145551234', 'US')[1])

    def test_missing_country_means_india(self):
        from store.address import clean_address
        ok, err = clean_address('', 'Delhi', '110001', '9876543210')
        self.assertIsNone(err)
        self.assertEqual(ok['country_code'], 'IN')

    @override_settings(SHIP_TO_COUNTRIES=['IN', 'GB', 'AE'])
    def test_other_countries_use_their_own_rules(self):
        from store.address import clean_address
        ok, err = clean_address('GB', '', 'sw1a1aa', '07911 123456')
        self.assertIsNone(err)
        self.assertEqual((ok['postal_code'], ok['mobile_number']), ('SW1A 1AA', '+447911123456'))
        self.assertIsNotNone(clean_address('GB', '', '12345', '7911123456')[1])
        ok, err = clean_address('AE', 'Dubai', '', '501234567')      # the UAE has no postal code
        self.assertIsNone(err)
        self.assertEqual(ok['mobile_number'], '+971501234567')

    def test_country_not_enabled_is_refused(self):
        from store.address import clean_address
        self.assertIsNotNone(clean_address('AF', '', '', '700123456', 'AF')[1])   # non-enabled country is refused by default
        with override_settings(SHIP_TO_COUNTRIES=['IN']):
            self.assertIsNotNone(clean_address('GB', '', 'SW1A 1AA', '7911123456')[1])


class CheckoutAddressTests(TestCase):
    def setUp(self):
        cache.clear()
        cat = Category.objects.create(name='Studs', slug='studs-addr')
        self.prod = Product.objects.create(category=cat, title='Plain Studs', sku='PS-A1', price=Decimal('300.00'), stock=9)
        self.user = User.objects.create_user(username='addrbuyer', email='ab@example.com', password='BuyerPass!1')
        self.c = Client(); self.c.force_login(self.user)
        self.c.post(reverse('store:add_cart', args=[self.prod.pk]))

    def _data(self, **over):
        d = {'full_name': 'Buyer', 'email': 'ab@example.com', 'mobile_number': '9876543210', 'flat_no': '12',
             'street_area': 'MG Road', 'landmark': '', 'city': 'Pune', 'state': 'Maharashtra',
             'postal_code': '411001', 'country': 'IN', 'expected_total': '300.00'}
        d.update(over)
        return d

    def test_page_has_country_and_state_boxes(self):
        page = self.c.get(reverse('store:checkout'))
        self.assertContains(page, 'name="country"')
        self.assertContains(page, 'id="state_text"')
        self.assertContains(page, 'Maharashtra')

    def test_order_saves_state_and_country_separately(self):
        resp = self.c.post(reverse('store:checkout'), self._data())
        self.assertEqual(resp.status_code, 302)
        o = Order.objects.get()
        self.assertEqual((o.city, o.state, o.country, o.country_code), ('Pune', 'Maharashtra', 'India', 'IN'))
        self.assertEqual(o.city_line, 'Pune, Maharashtra - 411001')

    def test_order_without_country_field_still_works_as_india(self):
        data = self._data(); data.pop('country')
        self.assertEqual(self.c.post(reverse('store:checkout'), data).status_code, 302)
        self.assertEqual(Order.objects.get().country_code, 'IN')

    def test_country_that_is_not_enabled_creates_no_order(self):
        resp = self.c.post(reverse('store:checkout'), self._data(country='PK', state='', postal_code='54000', mobile_number='3001234567'),
                           HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    @override_settings(SHIP_TO_COUNTRIES=['IN', 'GB'])
    def test_enabled_foreign_country_is_saved_with_its_own_format(self):
        resp = self.c.post(reverse('store:checkout'), self._data(country='GB', city='London', state='', postal_code='sw1a1aa',
                                                                 mobile_number='07911123456', expected_total='1575.00'))
        self.assertEqual(resp.status_code, 302)
        o = Order.objects.get()
        self.assertEqual((o.country_code, o.postal_code, o.mobile_number), ('GB', 'SW1A 1AA', '+447911123456'))
        self.assertEqual(o.city_line, 'London - SW1A 1AA, United Kingdom')

    def test_old_orders_still_show_their_address(self):
        o = Order.objects.create(full_name='Old', email='o@example.com', mobile_number='9876543210', shipping_address='1 Main',
                                 city='New Delhi, Delhi', postal_code='110001', amount_paid=Decimal('10'))
        self.assertEqual(o.city_line, 'New Delhi, Delhi - 110001')


class WhatsappButtonTests(TestCase):
    def test_button_is_inactive_for_cancelled_orders(self):
        from django.contrib.admin.sites import site
        from store.admin import OrderAdmin
        adm = OrderAdmin(Order, site)
        o = Order.objects.create(full_name='W', email='w@example.com', mobile_number='9876543210', shipping_address='1 Main',
                                 city='Delhi', postal_code='110001', amount_paid=Decimal('10'), is_paid=True, status='CONFIRMED')
        self.assertIn('wa.me', adm.whatsapp_customer_action(o))
        o.status = 'CANCELLED'
        html = adm.whatsapp_customer_action(o)
        self.assertNotIn('wa.me', html)
        self.assertNotIn('href', html)
        self.assertIn('Cancelled', html)


class PhoneCountryTests(TestCase):
    def test_indian_numbers_must_start_with_6_to_9(self):
        from store.address import clean_phone
        self.assertEqual(clean_phone('IN', '+91 98765 43210'), ('9876543210', None))
        self.assertIsNotNone(clean_phone('IN', '5876543210')[1])
        self.assertIsNotNone(clean_phone('IN', '98765')[1])

    def test_each_country_has_its_own_length_and_gets_its_dial_code(self):
        from store.address import clean_phone
        self.assertEqual(clean_phone('US', '(212) 555-0123'), ('+12125550123', None))
        self.assertEqual(clean_phone('GB', '07911 123456'), ('+447911123456', None))
        self.assertEqual(clean_phone('AE', '050 123 4567'), ('+971501234567', None))
        self.assertIsNotNone(clean_phone('US', '12345')[1])
        self.assertIsNotNone(clean_phone('ZZ', '12345')[1])           # unknown country code
        self.assertIsNotNone(clean_phone('SG', '11111111')[1])        # obviously fake

    def test_phone_country_can_differ_from_delivery_country(self):
        from store.address import clean_address
        ok, err = clean_address('IN', 'Delhi', '110001', '2125550123', 'US')      # lives abroad, ships to India
        self.assertIsNone(err)
        self.assertEqual((ok['country_code'], ok['mobile_number']), ('IN', '+12125550123'))

    def test_dial_list_starts_with_india_and_has_many_countries(self):
        from store.address import dial_options
        opts = dial_options()
        self.assertEqual(opts[0], ('IN', 'India (+91)'))
        self.assertGreater(len(opts), 40)

    def test_india_pin_warning(self):
        from store.address import india_pin_note
        self.assertIn('Maharashtra', india_pin_note('411001', 'Delhi'))
        self.assertEqual(india_pin_note('411001', 'Maharashtra'), '')
        self.assertEqual(india_pin_note('403001', 'Goa'), '')          # Goa is inside the 40xxxx range
        self.assertEqual(india_pin_note('110001', ''), '')

    def test_every_country_rule_is_well_formed(self):
        import re
        from store.address import COUNTRY_RULES
        for code, r in COUNTRY_RULES.items():
            lo, hi = r['phone_digits']
            self.assertTrue(0 < lo <= hi <= 15, code)
            if r['postal_re']:
                re.compile(r['postal_re'])
            if r['states']:
                self.assertEqual(len(set(r['states'])), len(r['states']), code)


class CheckoutPhoneBoxTests(TestCase):
    def test_checkout_page_has_the_country_code_drop_down(self):
        cat = Category.objects.create(name='Studs', slug='studs-ph')
        prod = Product.objects.create(category=cat, title='P', sku='PH-1', price=Decimal('100.00'), stock=3)
        u = User.objects.create_user(username='phbuyer', email='ph@example.com', password='BuyerPass!1')
        c = Client(); c.force_login(u)
        c.post(reverse('store:add_cart', args=[prod.pk]))
        page = c.get(reverse('store:checkout'))
        self.assertContains(page, 'name="phone_country"')
        self.assertContains(page, 'India (+91)')
        self.assertContains(page, 'United States (+1)')


class OrderAddRemovedTests(TestCase):
    def test_admin_cannot_create_orders_by_hand(self):
        admin = User.objects.create_superuser('boss2', 'boss2@example.com', 'BossPass!1')
        c = Client(); c.force_login(admin)
        self.assertEqual(c.get('/admin/store/order/add/').status_code, 403)
        self.assertNotContains(c.get('/admin/store/order/'), 'Add order')


class ImportDutyEstimateTests(TestCase):
    """The duty/VAT line is an estimate only: it is saved on the order but never added to what is charged."""

    def test_india_has_no_estimate(self):
        from store.duty import estimate_import_charges
        self.assertEqual(estimate_import_charges('IN', Decimal('1000'), 1), Decimal('0.00'))

    def test_uk_starting_vat(self):
        from store.duty import estimate_import_charges
        self.assertEqual(estimate_import_charges('GB', Decimal('1000'), 1), Decimal('200.00'))   # 20% VAT

    def test_admin_row_overrides_and_can_switch_off(self):
        from store.duty import estimate_import_charges
        from store.models import ImportTaxRate
        ImportTaxRate.objects.create(country_code='gb', duty_percent=Decimal('10'), tax_percent=Decimal('20'))
        self.assertEqual(estimate_import_charges('GB', Decimal('1000'), 1), Decimal('320.00'))   # duty 100 + 20% of 1100
        ImportTaxRate.objects.filter(country_code='GB').update(enabled=False)
        self.assertEqual(estimate_import_charges('GB', Decimal('1000'), 1), Decimal('0.00'))

    def test_flat_per_item_duty(self):
        from store.duty import estimate_import_charges
        from store.models import ImportTaxRate
        ImportTaxRate.objects.create(country_code='DE', flat_per_item_usd=Decimal('3.50'), flat_limit_usd=Decimal('175'),
                                     tax_percent=Decimal('0'))
        self.assertEqual(estimate_import_charges('DE', Decimal('1000'), 2), Decimal('595.00'))   # 2 x 3.5 x 85

    def test_checkout_saves_estimate_but_charges_only_goods_plus_shipping(self):
        cat = Category.objects.create(name='Studs', slug='studs-duty')
        prod = Product.objects.create(category=cat, title='Duty Studs', sku='DS-1', price=Decimal('300.00'), stock=9)
        user = User.objects.create_user(username='dutybuyer', email='db@example.com', password='BuyerPass!1')
        c = Client(); c.force_login(user)
        c.post(reverse('store:add_cart', args=[prod.pk]))
        data = {'full_name': 'Buyer', 'email': 'db@example.com', 'mobile_number': '07911123456', 'flat_no': '1',
                'street_area': 'High St', 'landmark': '', 'city': 'London', 'state': '', 'postal_code': 'SW1A 1AA',
                'country': 'GB', 'expected_total': '1575.00'}
        self.assertEqual(c.post(reverse('store:checkout'), data).status_code, 302)
        o = Order.objects.get()
        self.assertEqual(o.amount_paid, Decimal('1575.00'))          # unchanged: goods + shipping only
        self.assertEqual(o.est_import_duty, Decimal('60.00'))        # 20% of the 300 goods


class GuidesFeedAndSeoTests(TestCase):
    """Guides pages, the Google Shopping feed, the sitemap and robots.txt."""

    def test_guides_pages(self):
        c = Client()
        self.assertEqual(c.get(reverse('store:guides')).status_code, 200)
        from store.guides import GUIDES
        for g in GUIDES:
            r = c.get(reverse('store:guide_detail', args=[g['slug']]))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, g['title'])
        self.assertEqual(c.get('/guides/not-a-real-guide/').status_code, 404)

    def test_google_feed_is_xml(self):
        r = Client().get(reverse('store:google_products_feed'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('xml', r['Content-Type'])
        self.assertContains(r, '<rss version="2.0"')

    @override_settings(SITE_BASE_URL='https://www.mapscart.com')
    def test_sitemap_and_robots_use_the_one_public_address(self):
        c = Client()
        sm = c.get('/sitemap.xml')
        self.assertEqual(sm.status_code, 200)
        self.assertContains(sm, 'https://www.mapscart.com/guides/')
        rb = c.get('/robots.txt')
        self.assertContains(rb, 'Sitemap: https://www.mapscart.com/sitemap.xml')
        self.assertContains(rb, 'Disallow: /api/')


class SiteCheckTests(TestCase):
    def test_site_check_is_staff_only(self):
        c = Client()
        self.assertEqual(c.get('/admin/site-check/').status_code, 302)
        User.objects.create_user('boss', password='pw12345!x', is_staff=True)
        c.login(username='boss', password='pw12345!x')
        r = c.get('/admin/site-check/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Site check')
