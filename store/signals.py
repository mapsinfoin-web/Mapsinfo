import logging
from django.db.models.signals import pre_delete, post_delete, pre_save, post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


def safe_delete_file(file_field, exclude_instance=None):
    """
    Safely delete a file from Cloudinary (or media storage).
    Verifies that no other model instance in the database is referencing the same file before destroying.
    """
    if not file_field or not getattr(file_field, 'name', None):
        return

    name = str(file_field.name).strip()
    if not name:
        return

    from store.models import Product, ProductColor, ProductGallery, ProductReview

    prod_qs = Product.objects.filter(image=name)
    prod_video_qs = Product.objects.filter(video=name)
    color_qs = ProductColor.objects.filter(image=name)
    gallery_qs = ProductGallery.objects.filter(image=name)
    review_qs = ProductReview.objects.filter(image=name)

    if exclude_instance and getattr(exclude_instance, 'pk', None):
        if isinstance(exclude_instance, Product):
            prod_qs = prod_qs.exclude(pk=exclude_instance.pk)
            prod_video_qs = prod_video_qs.exclude(pk=exclude_instance.pk)
            color_qs = color_qs.exclude(product_id=exclude_instance.pk)
            gallery_qs = gallery_qs.exclude(product_id=exclude_instance.pk)
        elif isinstance(exclude_instance, ProductColor):
            color_qs = color_qs.exclude(pk=exclude_instance.pk)
            gallery_qs = gallery_qs.exclude(color_id=exclude_instance.pk)
        elif isinstance(exclude_instance, ProductGallery):
            gallery_qs = gallery_qs.exclude(pk=exclude_instance.pk)
        elif isinstance(exclude_instance, ProductReview):
            review_qs = review_qs.exclude(pk=exclude_instance.pk)

    # If any other record still uses this file name, do not destroy it
    if prod_qs.exists() or color_qs.exists() or gallery_qs.exists() or review_qs.exists() or prod_video_qs.exists():
        logger.info("File %s is still in use by another database record; keeping in storage.", name)
        return

    try:
        storage = getattr(file_field, 'storage', None)
        if storage:
            storage.delete(name)
            logger.info("Successfully deleted file %s from Cloudinary storage.", name)
    except Exception as exc:
        logger.warning("Could not delete file %s from Cloudinary storage: %s", name, exc)


# ---------------------------------------------------------------------------
# PRODUCT SIGNALS
# ---------------------------------------------------------------------------
@receiver(pre_delete, sender='store.Product')
def cleanup_product_images_before_delete(sender, instance, **kwargs):
    """
    When a Product is deleted, delete:
    1. The product's main image from Cloudinary
    2. All related ProductGallery images from Cloudinary
    3. All related ProductColor images and their gallery images from Cloudinary
    """
    # 1. Product main image
    if instance.image:
        safe_delete_file(instance.image, exclude_instance=instance)

    # 2. Product gallery images
    try:
        for gallery_item in instance.gallery_images.all():
            if gallery_item.image:
                safe_delete_file(gallery_item.image, exclude_instance=instance)
    except Exception as exc:
        logger.warning("Error cleaning gallery images for product %s: %s", instance.pk, exc)

    # 3. Product color images & their gallery images
    try:
        for color_item in instance.colors.all():
            if color_item.image:
                safe_delete_file(color_item.image, exclude_instance=instance)
            for color_gallery in color_item.gallery_images.all():
                if color_gallery.image:
                    safe_delete_file(color_gallery.image, exclude_instance=instance)
    except Exception as exc:
        logger.warning("Error cleaning color images for product %s: %s", instance.pk, exc)

    # 4. Product video clip (stored in 2nd Cloudinary storage)
    if getattr(instance, 'video', None):
        safe_delete_file(instance.video, exclude_instance=instance)


@receiver(pre_save, sender='store.Product')
def cleanup_old_product_image_on_update(sender, instance, **kwargs):
    """When a product's main image or video is replaced with a new one, delete the old file from Cloudinary."""
    if not instance.pk:
        instance._prev_stock = 0
        return
    try:
        old_obj = sender.objects.get(pk=instance.pk)
    except sender.DoesNotExist:
        instance._prev_stock = 0
        return
    instance._prev_stock = old_obj.stock

    # Image replacement
    old_file = old_obj.image
    new_file = instance.image
    if old_file and old_file.name and (not new_file or old_file.name != getattr(new_file, 'name', None)):
        safe_delete_file(old_file, exclude_instance=instance)

    # Video replacement
    old_video = getattr(old_obj, 'video', None)
    new_video = getattr(instance, 'video', None)
    if old_video and old_video.name and (not new_video or old_video.name != getattr(new_video, 'name', None)):
        safe_delete_file(old_video, exclude_instance=instance)


# ---------------------------------------------------------------------------
# PRODUCT COLOR SIGNALS
# ---------------------------------------------------------------------------
@receiver(pre_delete, sender='store.ProductColor')
def cleanup_color_image_on_delete(sender, instance, **kwargs):
    """When a ProductColor is deleted, delete its image and associated gallery images from Cloudinary."""
    if instance.image:
        safe_delete_file(instance.image, exclude_instance=instance)
    try:
        for gallery_item in instance.gallery_images.all():
            if gallery_item.image:
                safe_delete_file(gallery_item.image, exclude_instance=instance)
    except Exception as exc:
        logger.warning("Error cleaning gallery for color %s: %s", instance.pk, exc)


@receiver(pre_save, sender='store.ProductColor')
def cleanup_old_color_image_on_update(sender, instance, **kwargs):
    """When a ProductColor image is replaced, delete the old file from Cloudinary."""
    if not instance.pk:
        instance._prev_stock = 0
        instance._prev_available = False
        return
    try:
        old_obj = sender.objects.get(pk=instance.pk)
    except sender.DoesNotExist:
        instance._prev_stock = 0
        instance._prev_available = False
        return
    instance._prev_stock = old_obj.stock
    instance._prev_available = old_obj.is_available
    old_file = old_obj.image
    new_file = instance.image
    if old_file and old_file.name and (not new_file or old_file.name != getattr(new_file, 'name', None)):
        safe_delete_file(old_file, exclude_instance=instance)


# ---------------------------------------------------------------------------
# PRODUCT GALLERY SIGNALS
# ---------------------------------------------------------------------------
@receiver(post_delete, sender='store.ProductGallery')
def cleanup_gallery_image_on_delete(sender, instance, **kwargs):
    """When an individual ProductGallery record is deleted, delete its file from Cloudinary."""
    if instance.image:
        safe_delete_file(instance.image, exclude_instance=instance)


@receiver(pre_save, sender='store.ProductGallery')
def cleanup_old_gallery_image_on_update(sender, instance, **kwargs):
    """When a gallery image is replaced, delete the old file from Cloudinary."""
    if not instance.pk:
        return
    try:
        old_obj = sender.objects.get(pk=instance.pk)
    except sender.DoesNotExist:
        return
    old_file = old_obj.image
    new_file = instance.image
    if old_file and old_file.name and (not new_file or old_file.name != getattr(new_file, 'name', None)):
        safe_delete_file(old_file, exclude_instance=instance)


# ---------------------------------------------------------------------------
# PRODUCT REVIEW SIGNALS
# ---------------------------------------------------------------------------
@receiver(post_delete, sender='store.ProductReview')
def cleanup_review_image_on_delete(sender, instance, **kwargs):
    """When a review with a customer photo is deleted, delete its file from Cloudinary."""
    if instance.image:
        safe_delete_file(instance.image, exclude_instance=instance)


# ---------------------------------------------------------------------------
# ORDER EMAIL NOTIFICATIONS (RESEND API)
# ---------------------------------------------------------------------------
@receiver(pre_save, sender='store.Order')
def capture_order_previous_state(sender, instance, **kwargs):
    """Remember previous is_paid and status before saving so post_save can trigger Resend emails."""
    if not instance.pk:
        instance._prev_is_paid = False
        instance._prev_status = None
        return
    try:
        prev = sender.objects.only('is_paid', 'status').get(pk=instance.pk)
        instance._prev_is_paid = prev.is_paid
        instance._prev_status = prev.status
    except sender.DoesNotExist:
        instance._prev_is_paid = False
        instance._prev_status = None


@receiver(post_save, sender='store.Order')
def send_order_update_emails(sender, instance, created, **kwargs):
    """Send Resend emails when admin verifies payment (Order Confirmed) or updates order status."""
    if created:
        return
    from store.emails import send_order_confirmed_email, send_order_status_email

    was_paid = getattr(instance, '_prev_is_paid', False)
    prev_status = getattr(instance, '_prev_status', None)

    if not was_paid and instance.is_paid:
        send_order_confirmed_email(instance)

    if prev_status and instance.status != prev_status and instance.status in ('PROCESSING', 'ACCEPTED', 'SHIPPED', 'DELIVERED', 'CANCELLED'):
        send_order_status_email(instance)
        if instance.status == 'CANCELLED' and instance.user_id:
            from store.models import Notification
            Notification.objects.create(
                user=instance.user,
                title=f"Order {instance.order_code} Cancelled",
                message=f"Your Order {instance.order_code} has been cancelled.",
                notification_type='info',
                badge_text='CANCELLED',
                link_url="/my-orders/",
                link_text="View My Orders",
                show_in_announcement_bar=False,
            )


# ---------------------------------------------------------------------------
# RESTOCK ALERT EMAIL NOTIFICATIONS (RESEND API)
# ---------------------------------------------------------------------------
def _notify_pending_restock_alerts(alerts_qs):
    from django.utils import timezone
    from store.emails import send_restock_alert_email
    from store.models import Notification

    now = timezone.now()
    for alert in alerts_qs:
        try:
            if send_restock_alert_email(alert):
                alert.is_notified = True
                alert.notified_at = now
                alert.save(update_fields=['is_notified', 'notified_at'])
                if alert.user_id:
                    variant_label = f" ({alert.color.name})" if alert.color else ""
                    Notification.objects.create(
                        user=alert.user,
                        title=f"{alert.product.title}{variant_label} is Back in Stock!",
                        message="Good news! The item you asked to be notified about is back in stock.",
                        notification_type='restock',
                        badge_text='RESTOCKED',
                        product=alert.product,
                        link_text="Shop Restock",
                        show_in_announcement_bar=False,
                    )
        except Exception as exc:
            logger.warning("Failed sending restock alert %s: %s", alert.pk, exc)


@receiver(post_save, sender='store.Product')
def trigger_product_restock_alerts(sender, instance, created, **kwargs):
    """Send restock emails when a product's stock goes from 0 (or less) to > 0."""
    if created or not instance.is_active:
        return
    prev_stock = getattr(instance, '_prev_stock', None)
    if prev_stock is not None and prev_stock <= 0 and instance.stock > 0:
        from store.models import RestockAlert
        pending = RestockAlert.objects.filter(
            product=instance, color__isnull=True, is_notified=False
        ).select_related('product', 'color')
        _notify_pending_restock_alerts(pending)


@receiver(post_save, sender='store.ProductColor')
def trigger_color_restock_alerts(sender, instance, created, **kwargs):
    """Send restock emails when a colour variant becomes available with stock > 0."""
    if created or not instance.product.is_active:
        return
    prev_stock = getattr(instance, '_prev_stock', None)
    prev_avail = getattr(instance, '_prev_available', None)
    was_out = (prev_stock is not None and prev_stock <= 0) or (prev_avail is False)
    if was_out and instance.is_available and instance.stock > 0:
        from store.models import RestockAlert
        pending = RestockAlert.objects.filter(
            color=instance, is_notified=False
        ).select_related('product', 'color')
        _notify_pending_restock_alerts(pending)


@receiver(post_save, sender='store.Notification')
@receiver(post_delete, sender='store.Notification')
def invalidate_global_notification_cache(sender, instance, **kwargs):
    if instance.user_id is None:
        from django.core.cache import cache
        cache.delete('store_global_notifications')
