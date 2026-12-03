from django.db import migrations


def fix_spellings(apps, schema_editor):
    Category = apps.get_model('store', 'Category')
    Product = apps.get_model('store', 'Product')

    replacements = [
        ('Earings', 'Earrings'),
        ('earings', 'earrings'),
        ('Ethenic', 'Ethnic'),
        ('ethenic', 'ethnic'),
        ('Jhumke', 'Jhumka'),
        ('jhumke', 'jhumka'),
        ('Zironia', 'Zirconia'),
        ('zironia', 'zirconia'),
    ]

    for cat in Category.objects.all():
        new_name = cat.name
        for old, new in replacements:
            new_name = new_name.replace(old, new)
        if new_name != cat.name:
            cat.name = new_name
            cat.save(update_fields=['name'])

    for prod in Product.objects.all():
        new_title = prod.title
        for old, new in replacements:
            new_title = new_title.replace(old, new)
        # Collapse accidental double spaces
        new_title = ' '.join(new_title.split())
        if new_title != prod.title:
            prod.title = new_title
            prod.save(update_fields=['title'])


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0051_productcolor_show_preview_video'),
    ]

    operations = [
        migrations.RunPython(fix_spellings, migrations.RunPython.noop),
    ]
