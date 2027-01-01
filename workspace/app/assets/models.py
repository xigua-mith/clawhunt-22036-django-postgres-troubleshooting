from django.db import models


class Department(models.Model):
    code = models.CharField("编码", max_length=32, unique=True)
    name = models.CharField("名称", max_length=100)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "部门"

    def __str__(self):
        return self.name


class Asset(models.Model):
    class Status(models.TextChoices):
        IN_USE = "in_use", "使用中"
        SPARE = "spare", "闲置"
        RETIRED = "retired", "报废"

    tag = models.CharField("资产编号", max_length=64, unique=True)
    name = models.CharField("名称", max_length=200)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="assets", verbose_name="部门")
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.IN_USE, db_index=True)
    location = models.CharField("存放位置", max_length=100, default="未登记", db_default="未登记")
    serial_number = models.CharField("序列号", max_length=64, default="", db_default="", blank=True)
    remark = models.TextField("备注", default="", db_default="", blank=True)
    attachment = models.FileField("附件", upload_to="assets/%Y/%m/", blank=True)
    created_at = models.DateTimeField("登记时间", auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = verbose_name_plural = "资产"

    def __str__(self):
        return f"{self.tag} {self.name}"
