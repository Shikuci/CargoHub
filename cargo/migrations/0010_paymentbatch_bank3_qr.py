from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("cargo", "0009_backfill_shipment_payments")]

    operations = [
        migrations.AddField("paymentbatch", "qr_token", models.CharField(blank=True, max_length=255)),
        migrations.AddField("paymentbatch", "qr_image", models.TextField(blank=True)),
        migrations.AddField("paymentbatch", "qr_text", models.TextField(blank=True)),
    ]
