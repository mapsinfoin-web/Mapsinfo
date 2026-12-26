from django.urls import path
from . import views

app_name = 'store'

urlpatterns = [
    path('', views.all_products, name='all_products'),
    path('item/<int:pk>/', views.product_detail, name='product_detail'),
    path('item/<int:pk>/restock-alert/', views.subscribe_restock_alert, name='subscribe_restock_alert'),
    path('item/<int:pk>/review/', views.add_product_review, name='add_product_review'),
    path('review/<int:review_id>/helpful/', views.vote_review_helpful, name='vote_review_helpful'),
    path('cart/', views.cart_detail, name='cart_detail'),
    path('cart/add/<int:product_id>/', views.add_cart, name='add_cart'),
    path('cart/add-combo/<int:product_id>/<int:pair_id>/', views.add_combo_cart, name='add_combo_cart'),
    path('cart/remove/<int:product_id>/', views.remove_cart, name='remove_cart'),
    path('cart/remove_item/<int:product_id>/', views.remove_cart_item, name='remove_cart_item'),
    path('cart/save-contact/', views.save_cart_contact, name='save_cart_contact'),
    path('register/', views.register_user, name='register_user'),
    path('login/', views.login_user, name='login_user'),
    path('logout/', views.logout_user, name='logout_user'),
    path('checkout/', views.checkout, name='checkout'),
    path('checkout/apply-coupon/', views.apply_coupon, name='apply_coupon'),
    path('checkout/success/', views.checkout_success, name='checkout_success'),
    # Customer Dashboard
    path('account/', views.account_profile, name='account_profile'),
    path('my-orders/', views.my_orders, name='my_orders'),
    path('my-orders/<int:order_id>/buy-again/', views.buy_again, name='buy_again'),
    path('my-orders/<int:order_id>/cancel/', views.cancel_order, name='cancel_order'),
    # Collections paths
    path('collections/', views.collections, name='collections'),
    path('collections/<slug:slug>/', views.collection_detail, name='collection_detail'),
    # Pages
    path('about/', views.about, name='about'),
    path('contact/', views.contact, name='contact'),
    path('faq/', views.faq, name='faq'),
    path('privacy-policy/', views.privacy_policy, name='privacy'),
    path('terms-and-conditions/', views.terms_conditions, name='terms'),
    path('shipping-policy/', views.shipping_policy, name='shipping_policy'),
    path('return-policy/', views.return_policy, name='return_policy'),
    path('buy/<int:pk>/', views.buy_now, name='buy_now'),
    path('search/', views.search_products, name='search'),
    path('sale/', views.sale_products, name='sale'),
    path('guides/', views.guides_index, name='guides'),
    path('guides/<slug:slug>/', views.guide_detail, name='guide_detail'),
    path('feeds/google-products.xml', views.google_products_feed, name='google_products_feed'),
    # Wishlist
    path('wishlist/', views.wishlist, name='wishlist'),
    path('wishlist/toggle/<int:product_id>/', views.toggle_wishlist, name='toggle_wishlist'),
    path('cart/gift/choose/', views.choose_gift, name='choose_gift'),
    path('cart/gift/remove/<int:gift_id>/', views.remove_gift, name='remove_gift'),
    path('order/<int:order_id>/pay/', views.order_payment, name='order_payment'),
    path('api/create-order', views.api_create_order, name='api_create_order'),
    path('api/create-order/', views.api_create_order, name='api_create_order_slash'),
    path('api/verify-payment', views.api_verify_payment, name='api_verify_payment'),
    path('api/verify-payment/', views.api_verify_payment, name='api_verify_payment_slash'),
    path('api/razorpay-webhook/', views.razorpay_webhook, name='razorpay_webhook'),
    path('404/', views.page_not_found, name='404'),
]
