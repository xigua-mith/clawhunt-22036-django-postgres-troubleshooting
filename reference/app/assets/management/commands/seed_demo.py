from django.core.management.base import BaseCommand
from django.db import transaction

from assets.models import Asset, Department


class Command(BaseCommand):
    help = "写入虚构的演示数据（可重复执行）"

    @transaction.atomic
    def handle(self, *args, **options):
        departments = [
            Department.objects.get_or_create(code=code, defaults={"name": name})[0]
            for code, name in (("DEMO-IT", "演示-信息部"), ("DEMO-HR", "演示-人事部"))
        ]
        for number in range(1, 21):
            Asset.objects.get_or_create(
                tag=f"DEMO-{number:04d}",
                defaults={"name": f"演示笔记本 {number}", "department": departments[number % 2]},
            )
        self.stdout.write(f"资产总数: {Asset.objects.count()}")
