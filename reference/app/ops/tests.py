import json
import logging
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import TestCase

from assets.models import Asset, Department
from config.logs import JsonFormatter


class HealthTests(TestCase):
    def test_healthz_ok_even_with_unknown_host(self):
        response = self.client.get("/healthz", headers={"host": "not-allowed.example"})
        self.assertEqual((response.status_code, response.json()["db"]), (200, "ok"))

    def test_healthz_returns_503_when_database_is_down(self):
        with mock.patch("ops.middleware.connection.cursor", side_effect=OperationalError("down")):
            self.assertEqual(self.client.get("/healthz").status_code, 503)
            self.assertEqual(self.client.get("/livez").status_code, 200)

    def test_operational_error_becomes_503(self):
        with mock.patch("assets.views.Asset.objects") as objects:
            objects.select_related.side_effect = OperationalError("too many clients")
            response = self.client.get("/api/assets/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["request_id"], response["X-Request-ID"])

    def test_request_id_is_reused_only_when_safe(self):
        self.assertEqual(self.client.get("/livez", headers={"x-request-id": "abcdef123456"})["X-Request-ID"], "abcdef123456")
        self.assertNotIn(" ", self.client.get("/livez", headers={"x-request-id": "bad id\t"})["X-Request-ID"])


class AssetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        department = Department.objects.create(code="T", name="测试部")
        cls.asset = Asset.objects.create(tag="T-1", name="设备", department=department)

    def test_pages_return_200(self):
        for path in ("/", "/api/assets/", f"/api/assets/{self.asset.pk}/", "/api/stats/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_media_requires_staff_login(self):
        self.assertEqual(self.client.get("/media/assets/a.txt").status_code, 302)
        self.client.force_login(get_user_model().objects.create_superuser("t", password=None))
        response = self.client.get("/media/assets/a.txt")
        self.assertEqual(response["X-Accel-Redirect"], "/protected-media/assets/a.txt")
        self.assertEqual(self.client.get("/media/assets/../../etc/passwd").status_code, 404)


class LogTests(TestCase):
    def test_output_is_one_line_json(self):
        record = logging.LogRecord("x", logging.INFO, __file__, 1, '带"引号"\n和换行', None, None)
        line = JsonFormatter().format(record)
        self.assertNotIn("\n", line)
        self.assertEqual(json.loads(line)["msg"], '带"引号"\n和换行')


class ApiContractTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        department = Department.objects.create(code="QA", name="质检")
        for i, status in enumerate(("spare", "in_use", "spare")):
            Asset.objects.create(tag=f"Q-{i}", name="测试设备", department=department,
                                 status=status, serial_number=f"S-{i}", remark="验收")

    def test_statistics_follow_changes(self):
        self.assertEqual(self.client.get("/api/stats/").json(), {"spare": 2, "in_use": 1})
        Asset.objects.filter(tag="Q-2").update(status="retired")
        self.assertEqual(self.client.get("/api/stats/").json(), {"spare": 1, "in_use": 1, "retired": 1})

    def test_filter_and_detail(self):
        rows = self.client.get("/api/assets/?status=spare").json()["results"]
        self.assertEqual([r["tag"] for r in rows], ["Q-2", "Q-0"])
        detail = self.client.get(f"/api/assets/{rows[0]['id']}/").json()
        self.assertEqual(detail, rows[0])
        self.assertEqual((detail["department"], detail["serial_number"], detail["remark"]), ("质检", "S-2", "验收"))
        self.assertEqual(self.client.get("/api/assets/9999999/").status_code, 404)
        self.assertEqual(self.client.post("/api/stats/").status_code, 405)
