from django.core.management.base import BaseCommand

from store.models import Order


class Command(BaseCommand):
    help = ("Cancel orders still awaiting payment (no screenshot) after UNPAID_ORDER_EXPIRY_HOURS "
            "(default 48) and return their stock and coupon uses.")

    def handle(self, *args, **options):
        total = 0
        while True:
            n = Order.expire_unpaid(limit=200)
            total += n
            if n < 200:
                break
        self.stdout.write(self.style.SUCCESS(f"Cancelled {total} unpaid order(s)."))
