from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0059_order_state_country'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='courier',
            field=models.CharField(blank=True, default='', max_length=60),
        ),
        migrations.AddField(
            model_name='order',
            name='reject_requested',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='order',
            name='reject_reason',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AlterField(
            model_name='order',
            name='status',
            field=models.CharField(
                choices=[('PENDING', 'Pending'), ('CONFIRMED', 'Confirmed'), ('ACCEPTED', 'Being packed'),
                         ('RTD', 'Ready to dispatch'), ('SHIPPED', 'Shipped'), ('DELIVERED', 'Delivered'),
                         ('CANCELLED', 'Cancelled')],
                default='PENDING', max_length=20),
        ),
    ]
