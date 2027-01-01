from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assets", "0006_merge_assets")]
    operations = [migrations.AddField("asset", "service_note", models.TextField("维护记录", default="", db_default="", blank=True))]
