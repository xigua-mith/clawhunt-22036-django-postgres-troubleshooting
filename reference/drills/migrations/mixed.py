"""反面写法：在同一个迁移（同一个事务）里先写数据、再改表结构。"""
from django.db import migrations, models


def add_rows(apps, schema_editor):
    Department = apps.get_model("assets", "Department")
    Asset = apps.get_model("assets", "Asset")
    department, _ = Department.objects.get_or_create(code="MIX", defaults={"name": "演练"})
    Asset.objects.create(tag="MIX-1", name="演练", department=department)


def remove_rows(apps, schema_editor):
    apps.get_model("assets", "Asset").objects.filter(tag="MIX-1").delete()


class Migration(migrations.Migration):
    dependencies = [("assets", "0006_merge_assets")]
    operations = [
        migrations.RunPython(add_rows, remove_rows),
        migrations.AlterField("asset", "name", models.CharField("名称", max_length=300)),
    ]
