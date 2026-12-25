from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0062_order_shipping_fee'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='est_import_duty',
            field=models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=10),
        ),
        migrations.CreateModel(
            name='ImportTaxRate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('country_code', models.CharField(help_text='Two letters, e.g. US, GB, AE, DE.', max_length=2, unique=True, verbose_name='Country code')),
                ('duty_percent', models.DecimalField(decimal_places=2, default=0, max_digits=5, verbose_name='Customs duty %')),
                ('tax_percent', models.DecimalField(decimal_places=2, default=0, max_digits=5, verbose_name='VAT / GST %')),
                ('flat_per_item_usd', models.DecimalField(decimal_places=2, default=0, help_text='Used instead of the duty % when set (e.g. the EU per-item duty). 0 = not used.', max_digits=7, verbose_name='Flat duty per item (USD)')),
                ('flat_limit_usd', models.DecimalField(blank=True, decimal_places=2, help_text='The flat duty applies only up to this order value; above it the duty % is used. Blank = always.', max_digits=9, null=True, verbose_name='Flat duty applies up to order value (USD)')),
                ('enabled', models.BooleanField(default=True, help_text='Untick to show no estimate for this country.', verbose_name='Show an estimate')),
                ('note', models.CharField(blank=True, default='', max_length=200)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Import duty & VAT estimate',
                'verbose_name_plural': 'Import duty & VAT estimates',
                'ordering': ['country_code'],
            },
        ),
    ]
