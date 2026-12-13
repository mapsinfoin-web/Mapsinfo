from django import template

register = template.Library()


@register.filter
def cld_thumb(url, width=500):
    """Insert Cloudinary auto-format, auto-quality, and max-width transforms."""
    if not url or not isinstance(url, str):
        return url
    marker = '/image/upload/'
    if 'res.cloudinary.com/' in url and marker in url and '/f_auto,' not in url:
        return url.replace(marker, f'{marker}f_auto,q_auto,w_{width},c_limit/', 1)
    return url
