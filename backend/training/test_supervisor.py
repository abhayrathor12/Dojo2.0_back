import io
import shutil
import tempfile

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import ModuleProgress, TestAttempt, TrainingModule
from training.test_employee_flow import done_all, fill_module

TEMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class SupervisorTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.emp = User.objects.create_user(email="e@x.com", password="x", first_name="Ravi", last_name="K")
        self.sup = User.objects.create_user(email="s@x.com", password="x", first_name="Sunita", role="SUPERVISOR")
        self.admin = User.objects.create_superuser(email="a@x.com", password="x", first_name="A")
        self.l1 = TrainingModule.objects.get(code="L1")
        self.l2 = TrainingModule.objects.get(code="L2")
        self.quality = TrainingModule.objects.get(code="QUALITY")
        for m in (self.l1, self.l2, self.quality):
            fill_module(m)

    def submit(self, code, correct=True):
        self.client.force_authenticate(self.emp)
        module = TrainingModule.objects.get(code=code)
        done_all(self.client, code)
        answers = {str(q.id): q.options.get(is_correct=correct).id for q in module.questions.all()}
        res = self.client.post(f"/api/training/modules/{code}/test/submit/", {"answers": answers}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return res.data["id"]

    def decide(self, attempt_id, decision, remarks="", user=None):
        self.client.force_authenticate(user or self.sup)
        return self.client.post(f"/api/supervisor/reviews/{attempt_id}/decide/",
                                {"decision": decision, "remarks": remarks}, format="json")

    def statuses(self):
        self.client.force_authenticate(self.emp)
        return {m["code"]: m["status"] for m in self.client.get("/api/training/modules/").data}

    def test_permissions(self):
        aid = self.submit("L1")
        self.client.force_authenticate(self.emp)
        self.assertEqual(self.client.get("/api/supervisor/reviews/").status_code, 403)
        self.assertEqual(self.decide(aid, "PROMOTE", user=self.emp).status_code, 403)
        # admin works from the supervisor view: can read and decide (recorded as the admin)
        self.client.force_authenticate(self.admin)
        detail = self.client.get(f"/api/supervisor/reviews/{aid}/").data
        self.assertEqual(detail["allowed_decisions"], ["PROMOTE", "REJECT"])
        self.assertEqual(self.decide(aid, "PROMOTE", user=self.admin).status_code, 200)
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L1")
        self.assertEqual(TestAttempt.objects.get(pk=aid).reviewed_by, self.admin)

    def test_admin_employee_preview(self):
        """Admins can open every employee page but nothing is recorded."""
        self.client.force_authenticate(self.admin)
        cards = {m["code"]: m["status"] for m in self.client.get("/api/training/modules/").data}
        self.assertEqual(cards["L1"], "not_started")
        self.assertEqual(cards["L2"], "not_started")  # nothing locked in preview
        detail = self.client.get("/api/training/modules/L2/").data
        self.assertTrue(detail["can_take_test"])
        mid = detail["materials"][0]["id"]
        self.assertEqual(self.client.post(f"/api/training/modules/L2/materials/{mid}/done/").status_code, 200)
        test = self.client.get("/api/training/modules/L2/test/").data
        self.assertEqual(len(test["questions"]), 3)
        res = self.client.post("/api/training/modules/L2/test/submit/", {"answers": {}}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Preview", str(res.data))
        self.assertFalse(ModuleProgress.objects.filter(user=self.admin).exists())
        self.assertFalse(TestAttempt.objects.filter(progress__user=self.admin).exists())
        # supervisors still cannot open employee pages
        self.client.force_authenticate(self.sup)
        self.assertEqual(self.client.get("/api/training/modules/L1/").status_code, 403)

    def test_pending_list_and_detail(self):
        aid = self.submit("L1", correct=False)
        self.client.force_authenticate(self.sup)
        lst = self.client.get("/api/supervisor/reviews/?status=pending").data
        self.assertEqual(lst["count"], 1)
        self.assertEqual(lst["results"][0]["employee"]["full_name"], "Ravi K")
        detail = self.client.get(f"/api/supervisor/reviews/{aid}/").data
        self.assertEqual(detail["score"], 0)
        self.assertEqual(len(detail["answers"]), 3)
        self.assertEqual(detail["answers"][0]["correct"], "right")
        self.assertEqual(detail["allowed_decisions"], ["PROMOTE", "REJECT"])
        self.assertTrue(all(m["done_at"] for m in detail["materials_done"]))

    def test_promote_unlocks_next_level(self):
        aid = self.submit("L1")
        res = self.decide(aid, "PROMOTE", "Well done!")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["review_status"], res.data["level_after"]), ("PROMOTED", "L1"))
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L1")
        st = self.statuses()
        self.assertEqual((st["L1"], st["L2"], st["L3"]), ("completed", "not_started", "locked"))
        detail = self.client.get("/api/training/modules/L1/").data
        self.assertEqual(detail["attempts"][0]["remarks"], "Well done!")
        # cannot decide twice
        self.assertEqual(self.decide(aid, "REJECT", "x").status_code, 400)

    def test_reject_requires_remarks_and_allows_retake(self):
        aid = self.submit("L1", correct=False)
        self.assertIn("remarks", self.decide(aid, "REJECT").data)
        res = self.decide(aid, "REJECT", "Read PDF 2 again.")
        self.assertEqual(res.data["review_status"], "REJECTED")
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L0")
        self.assertEqual(self.statuses()["L1"], "rejected")
        aid2 = self.submit("L1")
        self.assertNotEqual(aid, aid2)
        self.client.force_authenticate(self.sup)
        detail = self.client.get(f"/api/supervisor/reviews/{aid2}/").data
        self.assertEqual(detail["attempt_no"], 2)
        self.assertEqual(detail["other_attempts"][0]["remarks"], "Read PDF 2 again.")

    def test_general_module_approve_only(self):
        aid = self.submit("QUALITY")
        self.assertEqual(self.decide(aid, "PROMOTE").status_code, 400)
        res = self.decide(aid, "APPROVE")
        self.assertEqual(res.data["review_status"], "APPROVED")
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L0")
        self.assertEqual(self.statuses()["QUALITY"], "completed")

    def test_history_stats_and_employee_progress(self):
        a1 = self.submit("L1")
        a2 = self.submit("QUALITY")
        self.decide(a1, "PROMOTE")
        other_sup = User.objects.create_user(email="s2@x.com", password="x", first_name="O", role="SUPERVISOR")
        self.decide(a2, "APPROVE", user=other_sup)

        self.client.force_authenticate(self.sup)
        hist = self.client.get("/api/supervisor/reviews/?status=reviewed").data
        self.assertEqual(hist["count"], 2)
        mine = self.client.get("/api/supervisor/reviews/?status=reviewed&mine=1").data
        self.assertEqual(mine["count"], 1)
        promoted = self.client.get("/api/supervisor/reviews/?status=reviewed&decision=PROMOTED").data
        self.assertEqual(promoted["results"][0]["module"]["code"], "L1")

        stats = self.client.get("/api/supervisor/stats/").data
        self.assertEqual((stats["pending"], stats["promotions_month"], stats["my_reviews"]), (0, 1, 1))
        self.assertEqual(stats["by_level"]["L1"], 1)

        prog = self.client.get(f"/api/supervisor/employees/{self.emp.id}/").data
        self.assertEqual(prog["employee"]["id_number"], "")
        rows = {r["code"]: r for r in prog["modules"]}
        self.assertEqual(rows["L1"]["status"], "completed")
        self.assertEqual(rows["L1"]["latest_attempt"]["review_status"], "PROMOTED")
        self.assertEqual(rows["L2"]["status"], "not_started")

        emps = self.client.get("/api/supervisor/employees/?level=L1").data
        self.assertEqual(emps["count"], 1)
        self.assertEqual(self.client.get("/api/supervisor/employees/level-counts/").data["L1"], 1)
        # supervisors list endpoint doesn't expose staff
        self.assertEqual(self.client.get(f"/api/supervisor/employees/{self.sup.id}/").status_code, 404)

    def test_promotion_blocked_if_level_changed(self):
        aid = self.submit("L1")
        self.emp.level = "L2"
        self.emp.save()
        res = self.decide(aid, "PROMOTE")
        self.assertEqual(res.status_code, 400)
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L2")

    def test_history_filters_summary_and_export(self):
        a1 = self.submit("L1", correct=False)
        self.decide(a1, "REJECT", "again")
        a2 = self.submit("L1")
        self.decide(a2, "PROMOTE")
        other = User.objects.create_user(email="s3@x.com", password="x", first_name="Other", role="SUPERVISOR")
        a3 = self.submit("QUALITY")
        self.decide(a3, "APPROVE", user=other)

        self.client.force_authenticate(self.sup)
        base = "/api/supervisor/reviews/"
        summary = self.client.get(base + "summary/?status=reviewed").data
        self.assertEqual((summary["total"], summary["promoted"], summary["approved"], summary["rejected"]), (3, 1, 1, 1))
        self.assertEqual(self.client.get(base + f"summary/?status=reviewed&reviewer={other.id}").data["total"], 1)
        self.assertEqual(self.client.get(base + "?status=reviewed&reviewer=me").data["count"], 2)
        self.assertEqual(self.client.get(base + "?status=reviewed&level=L1").data["count"], 3)
        self.assertEqual(self.client.get(base + "?status=reviewed&level=L0").data["count"], 0)
        self.assertEqual(self.client.get(base + "?status=reviewed&from=2000-01-01&to=2000-01-31").data["count"], 0)
        today = timezone.localdate().isoformat()
        self.assertEqual(self.client.get(base + f"?status=reviewed&from={today}&to={today}").data["count"], 3)
        self.assertEqual(self.client.get(base + "?status=reviewed&from=bad").status_code, 400)

        names = [r["name"] for r in self.client.get("/api/supervisor/reviewers/").data]
        self.assertIn("Other", names)

        xlsx = self.client.get(base + "export/xlsx/?decision=PROMOTED")
        self.assertEqual(xlsx.status_code, 200)
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(xlsx.content))["Review history"]
        self.assertEqual(ws.max_row, 6)  # 4 header lines + column row + 1 promotion
        pdf = self.client.get(base + "export/pdf/")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.client.force_authenticate(self.emp)
        self.assertEqual(self.client.get(base + "export/pdf/").status_code, 403)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class AdvanceDojoTests(APITestCase):
    """Advance Dojo: level training after L4; opens at L4, approval keeps the level."""

    def setUp(self):
        self.emp = User.objects.create_user(email="e@x.com", password="x", first_name="Ravi")
        self.sup = User.objects.create_user(email="s@x.com", password="x", first_name="Sunita", role="SUPERVISOR")
        self.dojo = TrainingModule.objects.get(code="ADVANCE_DOJO")
        fill_module(self.dojo)

    def status(self):
        self.client.force_authenticate(self.emp)
        return {m["code"]: m["status"] for m in self.client.get("/api/training/modules/").data}["ADVANCE_DOJO"]

    def test_order_and_unlock(self):
        codes = list(TrainingModule.objects.values_list("code", flat=True))
        self.assertEqual(codes, ["L1", "L2", "L3", "L4", "ADVANCE_DOJO", "QUALITY", "HR", "EXTERNAL"])
        for level in ("L0", "L3"):
            self.emp.level = level
            self.emp.save()
            self.assertEqual(self.status(), "locked")
        self.emp.level = "L4"
        self.emp.save()
        self.assertEqual(self.status(), "not_started")

    def test_approve_keeps_l4(self):
        from training.models import ModuleProgress, TestAttempt
        self.emp.level = "L4"
        self.emp.save()
        p = ModuleProgress.objects.create(user=self.emp, module=self.dojo, status=ModuleProgress.Status.PENDING_REVIEW)
        a = TestAttempt.objects.create(progress=p, attempt_no=1, score=3, total=3, passed=True, level_before="L4")
        self.client.force_authenticate(self.sup)
        detail = self.client.get(f"/api/supervisor/reviews/{a.id}/").data
        self.assertEqual(detail["allowed_decisions"], ["APPROVE", "REJECT"])
        res = self.client.post(f"/api/supervisor/reviews/{a.id}/decide/", {"decision": "APPROVE"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L4")
        self.assertEqual(self.status(), "completed")

    def test_dashboards_and_employee_filter(self):
        from training.models import ModuleProgress
        other = User.objects.create_user(email="o@x.com", password="x", first_name="Other", level="L4")
        self.emp.level = "L4"
        self.emp.save()
        ModuleProgress.objects.create(user=self.emp, module=self.dojo, status=ModuleProgress.Status.COMPLETED)
        ModuleProgress.objects.create(user=other, module=self.dojo)  # still training
        admin = User.objects.create_superuser(email="a@x.com", password="x", first_name="A")
        self.client.force_authenticate(admin)
        dojo = self.client.get("/api/admin/stats/").data["employees"]["advance_dojo"]
        self.assertEqual(dojo, {"completed": 1, "in_training": 1, "eligible": 2})
        self.assertEqual(self.client.get("/api/admin/employees/level-counts/").data["ADVANCE_DOJO"], 1)
        names = [u["first_name"] for u in self.client.get("/api/admin/employees/?level=ADVANCE_DOJO").data["results"]]
        self.assertEqual(names, ["Ravi"])
        self.client.force_authenticate(self.sup)
        self.assertEqual(self.client.get("/api/supervisor/stats/").data["advance_dojo"]["completed"], 1)
        sup_names = [u["first_name"] for u in self.client.get("/api/supervisor/employees/?level=ADVANCE_DOJO").data["results"]]
        self.assertEqual(sup_names, ["Ravi"])
        self.assertEqual(self.client.get("/api/supervisor/employees/level-counts/").data["ADVANCE_DOJO"], 1)
