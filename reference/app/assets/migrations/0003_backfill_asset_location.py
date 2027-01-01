"""数据迁移：分批回填 location。与结构迁移分开，且可重入、可回滚。"""
from django.db import migrations

BATCH = 1000


def forwards(apps, schema_editor):
    Asset = apps.get_model("assets", "Asset")
    while True:
        ids = list(Asset.objects.filter(location__isnull=True).order_by("id").values_list("id", flat=True)[:BATCH])
        if not ids:
            break
        Asset.objects.filter(id__in=ids).update(location="未登记")


def backwards(apps, schema_editor):
    # 列在 0002 回滚时整体删除，这里不需要还原数据。
    pass


class Migration(migrations.Migration):
    atomic = False  # 每批单独提交，避免一个长事务锁住全表
    dependencies = [("assets", "0002_asset_location_nullable")]
    operations = [migrations.RunPython(forwards, backwards)]
