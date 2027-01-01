from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assets", "0004_asset_location_not_null")]
    operations = [migrations.AddField("asset", "serial_number", models.CharField("序列号", max_length=64, default="", db_default="", blank=True))]
