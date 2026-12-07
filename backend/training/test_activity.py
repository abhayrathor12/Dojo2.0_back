import io
import shutil
import tempfile
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import MaterialCompletion, ModuleProgress, TestAttempt, TrainingModule
from training.test_employee_flow import fill_module

R = TestAttempt.Review

TEMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ActivityTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_superuser(email="a@x.com", password="x", first_name="Admin")
        self.sup = User.objects.create_user(email="s@x.com", password="x", first_name="Sunita", role="SUPERVISOR")
        self.ravi = User.objects.create_user(email="ravi@x.com", password="x", first_name="Ravi")
        self.meena = User.objects.create_user(email="meena@x.com", password="x", first_name="Meena")
        self.old = User.objects.create_user(email="old@x.com", password="x", first_name="Old")
        for code in ("L1", "QUALITY"):
            fill_module(TrainingModule.objects.get(code=code))
        self.make(self.ravi, "L1", 3, R.PROMOTED, ("L0", "L1"))
        self.make(self.meena, "QUALITY", 3, R.PENDING)
        self.make(self.meena, "L1", 1, None)            # started, no test yet
        p = self.make(self.old, "L1", 3, R.REJECTED)
        # Old's activity was 40 days ago: outside "last 7 days".
        long_ago = timezone.now() - timedelta(days=40)
        ModuleProgress.objects.filter(id=p.id).update(started_at=long_ago)
        p.completions.update(done_at=long_ago)
        TestAttempt.objects.filter(progress=p).update(submitted_at=long_ago, reviewed_at=long_ago)

    def make(self, emp, code, n_done, review, levels=("", "")):
        m = TrainingModule.objects.get(code=code)
        p = ModuleProgress.objects.create(user=emp, module=m)
        for mat in m.materials.all()[:n_done]:
            MaterialCompletion.objects.create(progress=p, material=mat)
        if review:
            TestAttempt.objects.create(
                progress=p, attempt_no=1, score=3, total=3, passed=True, review_status=review,
                reviewed_by=None if review == R.PENDING else self.sup,
                reviewed_at=None if review == R.PENDING else timezone.now(),
                level_before=levels[0], level_after=levels[1])
        return p

    def get(self, query):
        self.client.force_authenticate(self.admin)
        return self.client.get(f"/api/admin/activity/{query}")

    def test_permissions(self):
        self.client.force_authenticate(self.sup)
        self.assertEqual(self.client.get("/api/admin/activity/").status_code, 403)  # admin URLs stay admin-only
        res = self.client.get("/api/supervisor/activity/?period=7d&modules=L1")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(sorted(x["name"] for x in res.data["rows"]), ["Meena", "Ravi"])
        self.assertEqual(self.client.get("/api/supervisor/activity/export/pdf/?period=7d").status_code, 200)
        self.client.force_authenticate(self.ravi)
        self.assertEqual(self.client.get("/api/supervisor/activity/").status_code, 403)

    def test_last_7_days_all_trainings(self):
        r = self.get("?period=7d").data
        got = {(x["name"], x["module"], x["result_key"]) for x in r["rows"]}
        self.assertEqual(got, {("Ravi", "L1", "promoted"), ("Meena", "QUALITY", "pending"), ("Meena", "L1", "in_progress")})
        self.assertEqual(r["summary"]["employees"], 2)
        self.assertEqual(r["summary"]["tested"], 2)
        ravi = next(x for x in r["rows"] if x["name"] == "Ravi")
        self.assertEqual(ravi["result"], "Promoted L0 → L1")
        self.assertEqual(ravi["reviewed_by"], "Sunita")
        self.assertEqual(ravi["employee_id"], self.ravi.employee_id)
        meena_l1 = next(x for x in r["rows"] if x["module"] == "L1" and x["name"] == "Meena")
        self.assertEqual((meena_l1["materials"], meena_l1["attempts"]), ("1/3", 0))

    def test_training_multi_select(self):
        r = self.get("?period=7d&modules=QUALITY").data
        self.assertEqual([(x["name"], x["module"]) for x in r["rows"]], [("Meena", "QUALITY")])
        self.assertIn("Quality Training", r["filters_text"])

    def test_custom_range_includes_older_activity(self):
        today = timezone.localdate()
        q = f"?period=custom&from={today - timedelta(days=60)}&to={today - timedelta(days=30)}&modules=L1"
        r = self.get(q).data
        self.assertEqual([(x["name"], x["result_key"]) for x in r["rows"]], [("Old", "rejected")])

    def test_presets_dates(self):
        today = timezone.localdate()
        week = self.get("?period=last_week").data["period"]
        monday = today - timedelta(days=today.weekday())
        self.assertEqual((week["from"], week["to"]), (str(monday - timedelta(days=7)), str(monday - timedelta(days=1))))
        month = self.get("?period=last_month").data["period"]
        last = today.replace(day=1) - timedelta(days=1)
        self.assertEqual((month["from"], month["to"]), (str(last.replace(day=1)), str(last)))

    def test_bad_filters(self):
        self.assertEqual(self.get("?period=custom&from=2026-01-05").status_code, 400)
        self.assertEqual(self.get("?period=custom&from=2026-02-05&to=2026-01-05").status_code, 400)
        self.assertEqual(self.get("?period=7d&modules=L9").status_code, 400)
        self.assertEqual(self.get("?period=forever").status_code, 400)

    def test_exports(self):
        self.client.force_authenticate(self.admin)
        res = self.client.get("/api/admin/activity/export/xlsx/?period=7d&modules=L1")
        self.assertEqual(res.status_code, 200)
        self.assertIn("training-activity-", res["Content-Disposition"])
        ws = load_workbook(io.BytesIO(res.content)).active
        names = [ws.cell(row=i, column=2).value for i in range(6, ws.max_row + 1)]
        self.assertEqual(sorted(names), ["Meena", "Ravi"])
        pdf = self.client.get("/api/admin/activity/export/pdf/?period=7d")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_l0_not_started(self):
        idle = User.objects.create_user(email="idle@x.com", password="x", first_name="Idle")
        r = self.get("?period=7d&modules=L0").data
        self.assertEqual([(x["name"], x["result_key"]) for x in r["rows"]], [("Idle", "not_started")])
        self.assertEqual(r["summary"]["not_started"], 1)
        self.assertIn("L0 (not started)", r["filters_text"])
        both = self.get("?period=7d&modules=L0,QUALITY").data
        self.assertEqual([x["name"] for x in both["rows"]], ["Idle", "Meena"])
        self.assertNotIn(idle.id, [x["user_id"] for x in self.get("?period=7d&modules=L1").data["rows"]])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get("/api/admin/activity/export/pdf/?period=7d&modules=L0").status_code, 200)
