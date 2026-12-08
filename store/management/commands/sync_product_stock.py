from django.core.management.base import BaseCommand
from django.db.models import Sum

from store.models import Product


class Command(BaseCommand):
    help = ("Recalculate Product.stock for products with colours as the total of their available "
            "colours (fixes totals left stale by colour sales before the stock fix).")

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Only show what would change.")

    def handle(self, *args, dry_run=False, **options):
        changed = 0
        for product in Product.objects.filter(colors__isnull=False).distinct():
            total = product.colors.filter(is_available=True).aggregate(s=Sum('stock'))['s'] or 0
            if product.stock != total:
                changed += 1
                self.stdout.write(f"{product.pk} {product.title}: {product.stock} -> {total}")
                if not dry_run:
                    Product.objects.filter(pk=product.pk).update(stock=total)
        verb = "Would update" if dry_run else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} {changed} product(s)."))
