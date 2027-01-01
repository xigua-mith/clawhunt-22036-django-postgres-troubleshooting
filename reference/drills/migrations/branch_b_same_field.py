from django.db import migrations, models


# 与 A 分支加了同名字段
class Migration(migrations.Migration):
    dependencies = [("assets", "0006_merge_assets")]
    operations = [migrations.AddField("asset", "audit_code", models.CharField("盘点码", max_length=64, default="", db_default="", blank=True))]
