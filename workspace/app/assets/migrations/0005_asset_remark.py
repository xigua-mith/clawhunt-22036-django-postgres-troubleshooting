from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assets", "0004_asset_location_not_null")]
    operations = [migrations.AddField("asset", "remark", models.TextField("备注", default="", db_default="", blank=True))]
