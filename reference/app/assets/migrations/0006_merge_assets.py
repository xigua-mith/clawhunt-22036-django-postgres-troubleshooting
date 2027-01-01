"""两个分支新增独立字段。保留既有迁移名及应用记录。"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("assets", "0005_asset_remark"),
        ("assets", "0005_asset_serial_number"),
    ]
    operations = []
