import shutil
import tempfile

from django.core.management import call_command
from django.test import TestCase, override_settings

from accounts.models import User
from training.models import Question, TestAttempt, TrainingMaterial

TEMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class DemoCommandTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def test_load_and_clear(self):
        call_command("load_demo_data", verbosity=0, stdout=open(tempfile.mktemp(), "w"))
        # 8 trainings x (2 PDFs + 1 video), plus 2 images for Advance Dojo
        self.assertEqual(TrainingMaterial.objects.count(), 26)
        self.assertEqual(TrainingMaterial.objects.filter(kind="IMAGE", module__code="ADVANCE_DOJO").count(), 2)
        self.assertEqual(Question.objects.count(), 24)
        self.assertEqual(User.objects.get(email="vikram@demo.local").level, "L4")
        self.assertTrue(TestAttempt.objects.filter(review_status="PENDING").exists())
        # running again is safe (content and users are skipped)
        call_command("load_demo_data", stdout=open(tempfile.mktemp(), "w"))
        self.assertEqual(TrainingMaterial.objects.count(), 26)

        call_command("load_demo_data", "--clear", stdout=open(tempfile.mktemp(), "w"))
        self.assertFalse(User.objects.filter(email__endswith="@demo.local").exists())
        self.assertEqual((TrainingMaterial.objects.count(), Question.objects.count()), (0, 0))
