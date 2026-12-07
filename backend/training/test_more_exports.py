import io

from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import ModuleProgress, TestAttempt, TrainingModule


def sheet_rows(res):
    ws = load_workbook(io.BytesIO(res.content)).active
    return [r for r in ws.iter_rows(min_row=6, values_only=True)]


class MoreExportTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email="a@x.com", password="x", first_name="Admin")
        self.sup = User.objects.create_user(email="s@x.com", password="x", first_name="Sunita", role="SUPERVISOR")
        self.ravi = User.objects.create_user(email="ravi@x.com", password="x", first_name="Ravi", level="L1")
        self.meena = User.objects.create_user(email="meena@x.com", password="x", first_name="Meena")
        p = ModuleProgress.objects.create(user=self.ravi, module=TrainingModule.objects.get(code="L2"),
                                          status=ModuleProgress.Status.PENDING_REVIEW)
        TestAttempt.objects.create(progress=p, attempt_no=1, score=2, total=3, passed=False, level_before="L1")
        done = ModuleProgress.objects.create(user=self.meena, module=TrainingModule.objects.get(code="L1"))
        TestAttempt.objects.create(progress=done, attempt_no=1, score=3, total=3, passed=True, level_before="L0",
                                   review_status=TestAttempt.Review.PROMOTED, level_after="L1",
                                   reviewed_by=self.sup, reviewed_at=timezone.now())

    def test_pending_reviews_export(self):
        self.client.force_authenticate(self.sup)
        res = self.client.get("/api/supervisor/reviews/export/xlsx/?status=pending")
        self.assertEqual(res.status_code, 200)
        self.assertIn("pending-reviews-", res["Content-Disposition"])
        rows = sheet_rows(res)
        self.assertEqual([(r[0], r[1], r[6]) for r in rows], [(self.ravi.employee_id, "Ravi", "2/3")])
        pdf = self.client.get("/api/supervisor/reviews/export/pdf/?status=pending")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        # without status it is still the review history
        hist = self.client.get("/api/supervisor/reviews/export/xlsx/")
        self.assertIn("review-history-", hist["Content-Disposition"])
        self.assertEqual([r[1] for r in sheet_rows(hist)], ["Meena"])

    def test_supervisor_employee_export(self):
        self.client.force_authenticate(self.sup)
        res = self.client.get("/api/supervisor/employees/export/xlsx/?level=L1")
        self.assertEqual(res.status_code, 200)
        self.assertEqual([r[1] for r in sheet_rows(res)], ["Ravi"])
        self.assertTrue(self.client.get("/api/supervisor/employees/export/pdf/").content.startswith(b"%PDF"))
        self.client.force_authenticate(self.ravi)
        self.assertEqual(self.client.get("/api/supervisor/employees/export/xlsx/").status_code, 403)

    def test_supervisors_export(self):
        self.client.force_authenticate(self.admin)
        res = self.client.get("/api/admin/supervisors/export/xlsx/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("supervisors-", res["Content-Disposition"])
        self.assertEqual([(r[0], r[4]) for r in sheet_rows(res)], [("Sunita", 1)])
        self.assertTrue(self.client.get("/api/admin/supervisors/export/pdf/?status=active").content.startswith(b"%PDF"))
        self.client.force_authenticate(self.sup)
        self.assertEqual(self.client.get("/api/admin/supervisors/export/xlsx/").status_code, 403)
