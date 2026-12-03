from datetime import timedelta
import math

from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape

from .models import AdminLoginAttempt

MAX_ADMIN_LOGIN_ATTEMPTS = 5
ADMIN_LOCKOUT_MINUTES = 15


def get_client_ip(request):
    """Return the client IP without trusting spoofable leftmost X-Forwarded-For values."""
    if getattr(settings, 'IS_VERCEL', False):
        real_ip = (
            request.META.get('HTTP_X_VERCEL_FORWARDED_FOR')
            or request.META.get('HTTP_X_REAL_IP')
            or ''
        ).strip()
        if real_ip:
            return real_ip.split(',')[-1].strip()
        xff = request.META.get('HTTP_X_FORWARDED_FOR', '').strip()
        if xff:
            return xff.split(',')[-1].strip()
    return (request.META.get('REMOTE_ADDR') or '0.0.0.0').strip()


# Backwards-compatible alias
_get_client_ip = get_client_ip


def _lockout_response(locked_until):
    remaining_secs = max(1, int((locked_until - timezone.now()).total_seconds()))
    remaining_mins = math.ceil(remaining_secs / 60)
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<title>Too Many Login Attempts</title>"
        "<style>body{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;"
        "display:grid;place-items:center;min-height:100vh;margin:0;padding:20px;}"
        ".box{max-width:440px;background:#1e293b;border:1px solid #334155;border-radius:14px;"
        "padding:28px;text-align:center;box-shadow:0 16px 40px rgba(0,0,0,.35);}"
        "h1{margin:0 0 10px;font-size:20px;color:#f87171;}p{margin:0;line-height:1.5;color:#cbd5e1;}</style>"
        "</head><body><div class='box'>"
        "<h1>Too Many Failed Admin Login Attempts</h1>"
        f"<p>For security, admin login from your IP is temporarily locked. Please try again in {escape(str(remaining_mins))} minute(s).</p>"
        "</div></body></html>"
    )
    resp = HttpResponse(html, status=429)
    resp['Retry-After'] = str(remaining_secs)
    return resp


def rate_limited_admin_login(request, *args, **kwargs):
    """Rate-limits /admin/login/ to 5 failed attempts per IP for 15 minutes."""
    ip = _get_client_ip(request)
    now = timezone.now()
    attempt, _ = AdminLoginAttempt.objects.get_or_create(ip_address=ip)

    if attempt.locked_until and attempt.locked_until > now:
        return _lockout_response(attempt.locked_until)

    if attempt.locked_until and attempt.locked_until <= now:
        attempt.failed_attempts = 0
        attempt.locked_until = None
        attempt.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt'])

    response = admin.site.login(request, *args, **kwargs)

    if request.method == 'POST':
        if request.user.is_authenticated and request.user.is_staff:
            if attempt.failed_attempts or attempt.locked_until:
                attempt.failed_attempts = 0
                attempt.locked_until = None
                attempt.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt'])
        else:
            attempt.username = (request.POST.get('username') or '')[:150]
            attempt.failed_attempts += 1
            if attempt.failed_attempts >= MAX_ADMIN_LOGIN_ATTEMPTS:
                attempt.locked_until = now + timedelta(minutes=ADMIN_LOCKOUT_MINUTES)
            attempt.save(update_fields=['username', 'failed_attempts', 'locked_until', 'last_attempt'])
            if attempt.locked_until:
                return _lockout_response(attempt.locked_until)

    return response
