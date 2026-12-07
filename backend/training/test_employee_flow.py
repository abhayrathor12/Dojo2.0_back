import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import MaterialCompletion, ModuleProgress, Option, Question, TestAttempt, TrainingMaterial, TrainingModule

TEMP_MEDIA = tempfile.mkdtemp()


def done_all(client, code):
    """Open (= complete) every material of a module as the authenticated employee."""
    res = None
    for m in TrainingModule.objects.get(code=code.upper()).materials.all():
        res = client.post(f"/api/training/modules/{code}/materials/{m.id}/done/")
    return res


def fill_module(module, n_questions=3):
    for i, kind in enumerate(("PDF", "PDF", "VIDEO"), 1):
        ext = "mp4" if kind == "VIDEO" else "pdf"
        TrainingMaterial.objects.create(module=module, kind=kind, order=i, title=f"{kind} {i}",
                                        file=SimpleUploadedFile(f"f.{ext}", b"%PDF-x"), size=6)
    for i in range(n_questions):
        q = Question.objects.create(module=module, text=f"Q{i}", order=i)
        Option.objects.create(question=q, text="right", is_correct=True, order=0)
        Option.objects.create(question=q, text="wrong", is_correct=False, order=1)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class EmployeeFlowTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.emp = User.objects.create_user(email="e@x.com", password="x", first_name="E")
        self.l1 = TrainingModule.objects.get(code="L1")
        fill_module(self.l1)
        self.client.force_authenticate(self.emp)
        self.base = "/api/training/modules/L1"

    def answers(self, correct=True):
        return {str(q.id): q.options.get(is_correct=correct).id for q in self.l1.questions.all()}

    def complete_materials(self):
        res = done_all(self.client, "L1")
        self.assertEqual(res.status_code, 200, res.data)
        return res

    def cards(self):
        return {m["code"]: m for m in self.client.get("/api/training/modules/").data}

    def test_card_states(self):
        cards = self.cards()
        self.assertEqual(cards["L1"]["status"], "not_started")
        self.assertEqual(cards["L2"]["status"], "locked")
        self.assertEqual(cards["HR"]["status"], "unavailable")

    def test_locked_and_unavailable_modules_cannot_be_opened(self):
        self.assertEqual(self.client.get("/api/training/modules/L2/").status_code, 403)
        self.assertEqual(self.client.get("/api/training/modules/HR/").status_code, 403)
        l2_material = TrainingModule.objects.get(code="L2").materials.first()
        if l2_material:
            self.assertEqual(self.client.post(f"/api/training/modules/L2/materials/{l2_material.id}/done/").status_code, 403)

    def test_only_employees(self):
        sup = User.objects.create_user(email="s@x.com", password="x", first_name="S", role="SUPERVISOR")
        self.client.force_authenticate(sup)
        self.assertEqual(self.client.get(f"{self.base}/").status_code, 403)

    def test_test_locked_until_materials_done(self):
        self.client.post(f"{self.base}/materials/{self.l1.materials.first().id}/done/")
        self.assertEqual(self.client.get(f"{self.base}/test/").status_code, 400)
        detail = self.client.get(f"{self.base}/").data
        self.assertFalse(detail["can_take_test"])
        self.assertEqual(self.cards()["L1"]["steps_done"], 1)
        self.assertEqual(self.cards()["L1"]["status"], "in_progress")

    def test_full_flow_pass(self):
        detail = self.complete_materials().data
        self.assertTrue(detail["can_take_test"])
        self.assertTrue(all(m["done_at"] for m in detail["materials"]))

        test = self.client.get(f"{self.base}/test/").data
        self.assertEqual(len(test["questions"]), 3)
        self.assertNotIn("is_correct", test["questions"][0]["options"][0])

        res = self.client.post(f"{self.base}/test/submit/", {"answers": self.answers()}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["score"], res.data["total"], res.data["passed"]), (3, 3, True))
        self.assertEqual(res.data["review_status"], "PENDING")

        self.assertEqual(self.cards()["L1"]["status"], "pending_review")
        self.assertEqual(self.cards()["L1"]["steps_done"], 4)
        # no double submission / no changes while pending
        self.assertEqual(self.client.post(f"{self.base}/test/submit/", {"answers": self.answers()}, format="json").status_code, 400)
        # opening material while pending is allowed (read-only) but records nothing new
        before = MaterialCompletion.objects.count()
        self.assertEqual(self.client.post(f"{self.base}/materials/{self.l1.materials.first().id}/done/").status_code, 200)
        self.assertEqual(MaterialCompletion.objects.count(), before)
        self.assertEqual(self.client.get(f"{self.base}/test/").status_code, 400)
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.level, "L0")  # promotion is the supervisor's decision

    def test_wrong_answers_fail_but_still_go_to_review(self):
        self.complete_materials()
        answers = self.answers()
        first_q = self.l1.questions.first()
        answers[str(first_q.id)] = first_q.options.get(is_correct=False).id
        res = self.client.post(f"{self.base}/test/submit/", {"answers": answers}, format="json")
        self.assertEqual((res.data["score"], res.data["passed"]), (2, False))
        attempt = TestAttempt.objects.get()
        self.assertEqual(attempt.answers.filter(is_correct=False).count(), 1)
        self.assertEqual(attempt.answers.first().correct_text, "right")

    def test_all_questions_required_and_options_validated(self):
        self.complete_materials()
        partial = dict(list(self.answers().items())[:2])
        res = self.client.post(f"{self.base}/test/submit/", {"answers": partial}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("question 3", res.data["answers"])
        # an option belonging to another question is rejected
        qs = list(self.l1.questions.all())
        bad = self.answers()
        bad[str(qs[0].id)] = qs[1].options.first().id
        self.assertEqual(self.client.post(f"{self.base}/test/submit/", {"answers": bad}, format="json").status_code, 400)
        self.assertFalse(TestAttempt.objects.exists())

    def test_retake_after_rejection(self):
        self.complete_materials()
        self.client.post(f"{self.base}/test/submit/", {"answers": self.answers(False)}, format="json")
        # simulate a supervisor rejection (Phase 4 will do this through the API)
        progress = ModuleProgress.objects.get()
        progress.status = ModuleProgress.Status.REJECTED
        progress.save()
        TestAttempt.objects.update(review_status="REJECTED", remarks="Please read PDF 2 again.")

        detail = self.client.get(f"{self.base}/").data
        self.assertEqual(detail["status"], "rejected")
        self.assertTrue(detail["can_take_test"])
        self.assertEqual(detail["attempts"][0]["remarks"], "Please read PDF 2 again.")

        res = self.client.post(f"{self.base}/test/submit/", {"answers": self.answers()}, format="json")
        self.assertEqual((res.status_code, res.data["attempt_no"]), (201, 2))
        self.assertEqual(len(self.client.get(f"{self.base}/").data["attempts"]), 2)

    def test_level_completion_and_general_module(self):
        self.emp.level = "L1"
        self.emp.save()
        cards = self.cards()
        self.assertEqual(cards["L1"]["status"], "completed")
        self.assertEqual(cards["L1"]["steps_done"], 4)
        self.assertEqual(cards["L2"]["status"], "unavailable")  # no L2 content yet

        quality = TrainingModule.objects.get(code="QUALITY")
        fill_module(quality, n_questions=1)
        self.assertEqual(self.cards()["QUALITY"]["status"], "not_started")
        vid = quality.materials.get(kind="VIDEO").id
        self.assertEqual(self.client.post(f"/api/training/modules/quality/materials/{vid}/done/").status_code, 200)
        # a material of another module is rejected
        self.assertEqual(self.client.post(f"/api/training/modules/quality/materials/{self.l1.materials.first().id}/done/").status_code, 400)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class FlexibleMaterialTests(APITestCase):
    def setUp(self):
        self.emp = User.objects.create_user(email="f@x.com", password="x", first_name="F")
        self.l1 = TrainingModule.objects.get(code="L1")
        fill_module(self.l1, n_questions=1)
        self.client.force_authenticate(self.emp)

    def test_new_material_relocks_test_and_steps_follow_count(self):
        done_all(self.client, "L1")
        card = {m["code"]: m for m in self.client.get("/api/training/modules/").data}["L1"]
        self.assertEqual((card["steps_done"], card["steps_total"]), (3, 4))
        self.assertTrue(self.client.get("/api/training/modules/L1/").data["can_take_test"])

        extra = TrainingMaterial.objects.create(module=self.l1, kind="VIDEO", source="LINK", order=4, title="Extra",
                                                url="https://youtu.be/aqz-KE-bpKQ")
        detail = self.client.get("/api/training/modules/L1/").data
        self.assertFalse(detail["can_take_test"])
        self.assertEqual(detail["materials"][-1]["player"]["type"], "youtube")
        self.assertIsNone(detail["materials"][-1]["done_at"])
        self.assertEqual(self.client.get("/api/training/modules/L1/test/").status_code, 400)

        self.client.post(f"/api/training/modules/L1/materials/{extra.id}/done/")
        self.assertTrue(self.client.get("/api/training/modules/L1/").data["can_take_test"])

    def test_deleted_material_no_longer_blocks(self):
        first = self.l1.materials.first()
        for m in self.l1.materials.exclude(pk=first.pk):
            self.client.post(f"/api/training/modules/L1/materials/{m.id}/done/")
        self.assertFalse(self.client.get("/api/training/modules/L1/").data["can_take_test"])
        first.delete()
        self.assertTrue(self.client.get("/api/training/modules/L1/").data["can_take_test"])
