from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0058_order_razorpay_ids'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='state',
            field=models.CharField(blank=True, default='', max_length=60),
        ),
        migrations.AddField(
            model_name='order',
            name='country',
            field=models.CharField(blank=True, default='India', max_length=60),
        ),
        migrations.AddField(
            model_name='order',
            name='country_code',
            field=models.CharField(blank=True, default='IN', max_length=2),
        ),
    ]
