from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0063_import_duty_estimate'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='gift_message',
            field=models.CharField(blank=True, default='', help_text='Optional gift note typed by the customer at checkout. Print or write it on a card in the parcel.', max_length=200),
        ),
    ]
