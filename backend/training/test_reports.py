import io
import shutil
import tempfile
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import TestAttempt, TrainingModule
from training.test_employee_flow import done_all, fill_module

TEMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ReportTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_superuser(email="a@x.com", password="x", first_name="Admin")
        self.sup = User.objects.create_user(email="s@x.com", password="x", first_name="Sunita", role="SUPERVISOR")
        self.e1 = User.objects.create_user(email="e1@x.com", password="x", first_name="Ravi")
        self.e2 = User.objects.create_user(email="e2@x.com", password="x", first_name="Meena")
        for code in ("L1", "QUALITY"):
            fill_module(TrainingModule.objects.get(code=code))
        self.flow(self.e1, "L1", correct=False, decision="REJECT", remarks="again")
        self.flow(self.e1, "L1", correct=True, decision="PROMOTE")
        self.flow(self.e2, "L1", correct=True, decision="PROMOTE")
        self.flow(self.e2, "QUALITY", correct=True, decision=None)  # still pending

    def flow(self, emp, code, correct, decision, remarks=""):
        self.client.force_authenticate(emp)
        done_all(self.client, code)
        m = TrainingModule.objects.get(code=code)
        ans = {str(q.id): q.options.filter(is_correct=correct).first().id for q in m.questions.all()}
        aid = self.client.post(f"/api/training/modules/{code}/test/submit/", {"answers": ans}, format="json").data["id"]
        if decision:
            self.client.force_authenticate(self.sup)
            self.client.post(f"/api/supervisor/reviews/{aid}/decide/", {"decision": decision, "remarks": remarks}, format="json")

    def get(self, query=""):
        self.client.force_authenticate(self.admin)
        return self.client.get(f"/api/admin/reports/{query}")

    def test_admin_only(self):
        self.client.force_authenticate(self.sup)
        self.assertEqual(self.client.get("/api/admin/reports/").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/reports/export/pdf/").status_code, 403)

    def test_summary_and_modules(self):
        r = self.get().data
        s = r["summary"]
        self.assertEqual((s["employees"], s["submitted"], s["passed"]), (2, 4, 3))
        self.assertEqual((s["pass_rate"], s["promotions"], s["retakes"], s["pending_now"]), (75, 2, 1, 1))
        self.assertEqual(r["by_level"]["L1"], 2)
        l1 = next(m for m in r["modules"] if m["code"] == "L1")
        self.assertEqual((l1["started"], l1["completed"], l1["submitted"]), (2, 2, 3))
        self.assertEqual((l1["pass_rate"], l1["first_try_pass_rate"], l1["completion_rate"]), (67, 50, 100))
        self.assertEqual(r["promotions_total"], 2)
        self.assertEqual(r["promotions"][0]["to_level"], "L1")
        self.assertEqual(r["supervisors"][0], {"name": "Sunita", "reviews": 3, "promoted": 2, "approved": 0, "rejected": 1})
        self.assertEqual(sum(w["submitted"] for w in r["weekly"]), 4)

    def test_filters(self):
        r = self.get("?module=QUALITY").data
        self.assertEqual(r["summary"]["submitted"], 1)
        self.assertEqual([m["code"] for m in r["modules"]], ["QUALITY"])
        # date range in the past -> nothing submitted
        past = (timezone.localdate() - timedelta(days=30)).isoformat()
        older = (timezone.localdate() - timedelta(days=60)).isoformat()
        r = self.get(f"?from={older}&to={past}").data
        self.assertEqual((r["summary"]["submitted"], r["summary"]["promotions"]), (0, 0))
        self.assertEqual(self.get("?from=2026-13-01").status_code, 400)
        self.assertEqual(self.get(f"?from={past}&to={older}").status_code, 400)
        self.assertEqual(self.get("?module=NOPE").status_code, 400)

    def test_excel_export(self):
        self.client.force_authenticate(self.admin)
        res = self.client.get("/api/admin/reports/export/xlsx/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("attachment;", res["Content-Disposition"])
        wb = load_workbook(io.BytesIO(res.content))
        self.assertEqual(wb.sheetnames, ["Summary", "Trainings", "Promotions", "Test attempts", "Supervisors", "Employees"])
        self.assertEqual(wb["Test attempts"].max_row, 5)  # header + 4 attempts
        self.assertEqual(wb["Promotions"].max_row, 3)

    def test_pdf_export(self):
        self.client.force_authenticate(self.admin)
        res = self.client.get("/api/admin/reports/export/pdf/?module=L1")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/api/admin/reports/export/doc/").status_code, 404)

    def test_empty_database_report(self):
        TestAttempt.objects.all().delete()
        r = self.get().data
        self.assertIsNone(r["summary"]["pass_rate"])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get("/api/admin/reports/export/pdf/").status_code, 200)
