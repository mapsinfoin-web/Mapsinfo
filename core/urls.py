from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic.base import RedirectView
from django.templatetags.static import static as static_url
from django.http import HttpResponse
from allauth.socialaccount.providers.google.views import oauth2_callback as google_oauth2_callback
from store.admin_security import rate_limited_admin_login
from store.views import site_health_check


def _site_base():
    return getattr(settings, 'SITE_BASE_URL', 'https://www.mapscart.com').rstrip('/')


def robots_txt(request):
    lines = [
        "User-agent: *",
        "Allow: /",
        "Allow: /llms.txt",
        "Disallow: /admin/",
        "Disallow: /cart/",
        "Disallow: /checkout/",
        "Disallow: /order/",
        "Disallow: /accounts/",
        "Disallow: /api/",
        "Disallow: /login/",
        "Disallow: /register/",
        "Disallow: /account/",
        "Disallow: /my-orders/",
        "Disallow: /wishlist/",
        "Disallow: /search/",
        "Disallow: /buy/",
        "Sitemap: " + _site_base() + "/sitemap.xml",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")


def llms_txt(request):
    """Serves llms.txt standard file for LLMs, crawlers, and AI agents."""
    llms_path = settings.BASE_DIR / 'llms.txt'
    if llms_path.exists():
        content = llms_path.read_text(encoding='utf-8')
    else:
        content = "# MAPScart\n\n> Luxury Handcrafted Fashion Jewellery\n"
    return HttpResponse(content, content_type="text/markdown; charset=utf-8")


def sitemap_xml(request):
    """List of pages for Google. Uses the shop's one public address, never the address the visitor typed."""
    base_url = _site_base()

    def entry(path, freq, prio, lastmod=None):
        lm = f"<lastmod>{lastmod:%Y-%m-%d}</lastmod>" if lastmod else ""
        return f"<url><loc>{base_url}{path}</loc>{lm}<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"

    try:
        from store.models import Product, Category
        urls = [
            entry('/', 'daily', '1.0'),
            entry('/sale/', 'daily', '0.9'),
            entry('/collections/', 'weekly', '0.8'),
        ]
        # Occasion landing pages (these are real, separate pages with their own heading and text)
        for slug in ('wedding-bridal', 'daily-office', 'cocktail-party', 'haldi-mehendi'):
            urls.append(entry(f'/collections/?occasion={slug}', 'weekly', '0.8'))
        for path, prio in (('/about/', '0.5'), ('/faq/', '0.6'), ('/contact/', '0.5'),
                           ('/shipping-policy/', '0.4'), ('/return-policy/', '0.4'),
                           ('/privacy-policy/', '0.3'), ('/terms-and-conditions/', '0.3')):
            urls.append(entry(path, 'monthly', prio))
        from store.guides import GUIDES
        urls.append(entry('/guides/', 'weekly', '0.7'))
        for g in GUIDES:
            urls.append(entry(f"/guides/{g['slug']}/", 'monthly', '0.7'))
        for c in Category.objects.all():
            urls.append(entry(f"/collections/{c.slug}/", 'weekly', '0.8'))
        for p in Product.objects.filter(is_active=True).only('pk', 'updated'):
            urls.append(entry(f"/item/{p.pk}/", 'weekly', '0.9', p.updated))
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + '\n'.join(urls) + '\n</urlset>'
    except Exception:
        # Database not reachable: serve only the always-valid pages instead of an old list
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               + entry('/', 'daily', '1.0') + '\n' + entry('/collections/', 'weekly', '0.8') + '\n</urlset>')
    return HttpResponse(xml, content_type="application/xml")


def bing_site_auth(request):
    """Serves BingSiteAuth.xml for Bing Webmaster Tools verification."""
    auth_path = settings.BASE_DIR / 'BingSiteAuth.xml'
    if auth_path.exists():
        content = auth_path.read_text(encoding='utf-8')
    else:
        content = '<?xml version="1.0"?>\n<users>\n  <user>BING_WEBMASTER_VERIFICATION_CODE</user>\n</users>'
    return HttpResponse(content, content_type="application/xml")


urlpatterns = [
    path('admin/login/', rate_limited_admin_login, name='admin_login'),
    path('admin/site-check/', site_health_check, name='site_health_check'),
    path('admin/', admin.site.urls),
    path('', include('store.urls')),
    # The shop has its own login / sign-up pages (with sign-in throttling). Send the duplicate allauth forms there.
    path('accounts/login/', RedirectView.as_view(pattern_name='store:login_user', query_string=True)),
    path('accounts/signup/', RedirectView.as_view(pattern_name='store:register_user', query_string=True)),
    path('accounts/', include('allauth.urls')),
    path('auth/google/callback', google_oauth2_callback, name='google_callback'),
    path('favicon.ico', RedirectView.as_view(url=static_url('1.png'), permanent=True)),
    path('robots.txt', robots_txt, name='robots_txt'),
    path('sitemap.xml', sitemap_xml, name='sitemap_xml'),
    path('llms.txt', llms_txt, name='llms_txt'),
    path('BingSiteAuth.xml', bing_site_auth, name='bing_site_auth'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Custom error pages (these only take effect when DEBUG = False)
handler400 = 'store.views.bad_request'
handler403 = 'store.views.permission_denied'
handler404 = 'store.views.page_not_found'
handler500 = 'store.views.server_error'
