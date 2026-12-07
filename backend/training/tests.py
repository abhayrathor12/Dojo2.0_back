import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import TrainingModule

TEMP_MEDIA = tempfile.mkdtemp()
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def pdf(name="a.pdf", content=PDF):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


def mcq(text="What is 2+2?", correct=1, options=("3", "4", "5")):
    return {"text": text, "options": [{"text": o, "is_correct": i == correct} for i, o in enumerate(options)]}


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class AdminApiTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_superuser(email="admin@x.com", password="Admin#Pass91", first_name="A")
        self.emp = User.objects.create_user(email="emp@x.com", password="Emp#Pass9191", first_name="Ravi",
                                            last_name="Kumar", aadhaar="111122223333", mobile="9876543210")
        self.module = TrainingModule.objects.get(code="L1")
        self.client.force_authenticate(self.admin)

    # ---- permissions
    def test_non_admin_forbidden(self):
        self.client.force_authenticate(self.emp)
        for url in ("/api/admin/stats/", "/api/admin/supervisors/", "/api/admin/employees/", "/api/admin/modules/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        sup = User.objects.create_user(email="s@x.com", password="x", first_name="S", role="SUPERVISOR")
        self.client.force_authenticate(sup)
        self.assertEqual(self.client.get("/api/admin/employees/").status_code, 403)

    # ---- supervisors
    def test_supervisor_lifecycle(self):
        res = self.client.post("/api/admin/supervisors/", {
            "email": "Sup@X.com", "first_name": "Sunita", "last_name": "Rao",
            "mobile": "9123456789", "password": "Strong#Pass91"})
        self.assertEqual(res.status_code, 201, res.data)
        sid = res.data["id"]
        sup = User.objects.get(pk=sid)
        self.assertEqual((sup.role, sup.email), ("SUPERVISOR", "sup@x.com"))

        dup = self.client.post("/api/admin/supervisors/", {
            "email": "sup@x.com", "first_name": "X", "password": "Strong#Pass91"})
        self.assertIn("email", dup.data)

        self.client.patch(f"/api/admin/supervisors/{sid}/", {"last_name": "Sharma"})
        self.client.post(f"/api/admin/supervisors/{sid}/set-active/", {"is_active": False})
        sup.refresh_from_db()
        self.assertEqual((sup.last_name, sup.is_active), ("Sharma", False))

        self.client.post(f"/api/admin/supervisors/{sid}/reset-password/", {"password": "Brand#New7788"})
        sup.refresh_from_db()
        self.assertTrue(sup.check_password("Brand#New7788"))

        # supervisors endpoint never exposes employees
        self.assertEqual(self.client.get(f"/api/admin/supervisors/{self.emp.pk}/").status_code, 404)

    def test_supervisor_requires_password(self):
        res = self.client.post("/api/admin/supervisors/", {"email": "a@b.com", "first_name": "A"})
        self.assertIn("password", res.data)

    # ---- employees
    def test_employee_list_filters_and_counts(self):
        User.objects.create_user(email="e2@x.com", password="x", first_name="Meena", level="L2")
        res = self.client.get("/api/admin/employees/?level=L2")
        self.assertEqual(res.data["count"], 1)
        self.assertEqual(res.data["results"][0]["first_name"], "Meena")
        res = self.client.get("/api/admin/employees/?search=ravi")
        self.assertEqual(res.data["count"], 1)
        counts = self.client.get("/api/admin/employees/level-counts/").data
        self.assertEqual((counts["all"], counts["L0"], counts["L2"]), (2, 1, 1))

    def test_employee_detail_shows_full_id_and_edit(self):
        res = self.client.get(f"/api/admin/employees/{self.emp.pk}/")
        self.assertEqual(res.data["id_number_full"], "111122223333")
        res = self.client.patch(f"/api/admin/employees/{self.emp.pk}/",
                                {"address": "New address", "id_number": "4444 5555 6666", "state": "Goa",
                                 "pincode": "403001", "level": "L4"})
        self.assertEqual(res.status_code, 200, res.data)
        self.emp.refresh_from_db()
        self.assertEqual((self.emp.state, self.emp.pincode), ("Goa", "403001"))
        # switch the proof to PAN -> Aadhaar cleared
        res = self.client.patch(f"/api/admin/employees/{self.emp.pk}/", {"id_type": "PAN", "id_number": "pqrst6789z"})
        self.assertEqual(res.data["id_number_full"], "PQRST6789Z")
        self.emp.refresh_from_db()
        self.assertEqual((self.emp.id_type, self.emp.aadhaar), ("PAN", None))
        full = self.client.get(f"/api/admin/employees/{self.emp.pk}/").data
        self.assertEqual((full["pan_full"], full["aadhaar_full"], full["completed_trainings"]), ("PQRST6789Z", None, 0))
        self.assertIn("pincode", self.client.patch(f"/api/admin/employees/{self.emp.pk}/", {"pincode": "12"}).data)
        self.emp.aadhaar = "444455556666"
        self.assertEqual((self.emp.address, self.emp.aadhaar, self.emp.level),
                         ("New address", "444455556666", "L0"))  # level is not editable here

    # ---- materials
    def add(self, **data):
        return self.client.post(f"/api/admin/modules/{self.module.pk}/materials/", data, format="multipart")

    def test_material_add_edit_replace_delete(self):
        self.assertIn("kind", self.add(title="x", file=pdf()).data)
        self.assertIn("file", self.add(kind="PDF", title="Fake", file=pdf("x.pdf", b"not a pdf")).data)
        res = self.add(kind="PDF", title="Safety basics", file=pdf())
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["kind"], res.data["source"], res.data["player"]["type"]), ("PDF", "FILE", "pdf"))
        mid = res.data["id"]
        url = f"/api/admin/materials/{mid}/"
        first_path = self.module.materials.get().file.name

        # title-only edit keeps the file
        self.assertEqual(self.client.patch(url, {"title": "v2"}, format="multipart").status_code, 200)
        self.assertEqual(self.module.materials.get().file.name, first_path)

        # replace file deletes the old one
        self.client.patch(url, {"file": pdf("b.pdf")}, format="multipart")
        mat = self.module.materials.get()
        self.assertNotEqual(mat.file.name, first_path)
        self.assertFalse(mat.file.storage.exists(first_path))
        # a PDF can never become a link
        self.client.patch(url, {"source": "LINK", "url": "https://example.com/a"}, format="multipart")
        self.assertEqual(self.module.materials.get().source, "FILE")

        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(self.module.materials.exists())
        self.assertFalse(mat.file.storage.exists(mat.file.name))

    def test_video_upload_and_links(self):
        self.assertEqual(self.add(kind="VIDEO", title="Intro", file=pdf("clip.avi")).status_code, 400)
        up = self.add(kind="VIDEO", title="Intro", file=SimpleUploadedFile("clip.mp4", b"0000", "video/mp4"))
        self.assertEqual((up.status_code, up.data["player"]["type"]), (201, "file"))

        self.assertIn("url", self.add(kind="VIDEO", source="LINK", title="L").data)
        self.assertIn("url", self.add(kind="VIDEO", source="LINK", title="L", url="ftp://x.com/v").data)
        yt = self.add(kind="VIDEO", source="LINK", title="YT", url="https://youtu.be/aqz-KE-bpKQ").data
        self.assertEqual(yt["player"], {"type": "youtube", "url": "https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ?rel=0"})
        direct = self.add(kind="VIDEO", source="LINK", title="D", url="https://cdn.example.com/v.mp4").data
        self.assertEqual(direct["player"]["type"], "direct")

        # switch the uploaded video to a link -> uploaded file removed
        mat = self.module.materials.get(pk=up.data["id"])
        path = mat.file.name
        res = self.client.patch(f"/api/admin/materials/{mat.id}/",
                                {"source": "LINK", "url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ"}, format="multipart")
        self.assertEqual(res.data["player"]["type"], "youtube")
        self.assertFalse(mat.file.storage.exists(path))
        # and back to a file requires an upload
        self.assertIn("file", self.client.patch(f"/api/admin/materials/{mat.id}/", {"source": "FILE"}, format="multipart").data)

    def test_image_upload(self):
        self.assertIn("file", self.add(kind="IMAGE", title="Bad", file=pdf("photo.bmp")).data)
        res = self.add(kind="IMAGE", title="Layout", source="LINK", url="https://x.com/a.png",
                       file=SimpleUploadedFile("layout.png", b"\x89PNG0000", "image/png"))
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["kind"], res.data["source"], res.data["player"]["type"]), ("IMAGE", "FILE", "image"))
        self.assertTrue(res.data["player"]["url"].endswith(".png"))

    def test_material_order_and_move(self):
        ids = [self.add(kind="PDF", title=t, file=pdf()).data["id"] for t in ("A", "B", "C")]
        moved = self.client.post(f"/api/admin/materials/{ids[2]}/move/", {"direction": "up"}).data
        self.assertEqual([m["title"] for m in moved], ["A", "C", "B"])
        detail = self.client.get(f"/api/admin/modules/{self.module.pk}/").data
        self.assertEqual([m["title"] for m in detail["materials"]], ["A", "C", "B"])

    # ---- questions
    def test_question_crud_and_validation(self):
        url = f"/api/admin/modules/{self.module.pk}/questions/"
        two_correct = mcq()
        two_correct["options"][0]["is_correct"] = True
        self.assertIn("options", self.client.post(url, two_correct, format="json").data)
        self.assertIn("options", self.client.post(url, mcq(options=("only",), correct=0), format="json").data)

        q1 = self.client.post(url, mcq("Q1"), format="json").data
        q2 = self.client.post(url, mcq("Q2"), format="json").data
        self.assertEqual([q["text"] for q in self.client.get(url).data], ["Q1", "Q2"])

        res = self.client.put(f"/api/admin/questions/{q1['id']}/", mcq("Q1 edited", correct=2, options=("a", "b", "c", "d")),
                              format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(len(res.data["options"]), 4)
        self.assertTrue(res.data["options"][2]["is_correct"])

        moved = self.client.post(f"/api/admin/questions/{q2['id']}/move/", {"direction": "up"}).data
        self.assertEqual([q["text"] for q in moved], ["Q2", "Q1 edited"])

        self.assertEqual(self.client.delete(f"/api/admin/questions/{q1['id']}/").status_code, 204)
        self.assertEqual(len(self.client.get(url).data), 1)

    def test_module_ready_and_stats(self):
        self.add(kind="PDF", title="Only one PDF", file=pdf())
        self.assertFalse(self.client.get(f"/api/admin/modules/{self.module.pk}/").data["is_ready"])
        self.client.post(f"/api/admin/modules/{self.module.pk}/questions/", mcq(), format="json")
        self.assertTrue(self.client.get(f"/api/admin/modules/{self.module.pk}/").data["is_ready"])

        res = self.client.patch(f"/api/admin/modules/{self.module.pk}/", {"title": "Level 1", "code": "HACK"})
        self.assertEqual((res.data["title"], res.data["code"]), ("Level 1", "L1"))

        stats = self.client.get("/api/admin/stats/").data
        self.assertEqual(stats["employees"]["total"], 1)
        self.assertEqual(stats["employees"]["by_level"]["L0"], 1)
        self.assertEqual(stats["pending_reviews"], 0)
        self.assertEqual(set(stats["review_outcomes"]), {"PENDING", "PROMOTED", "APPROVED", "REJECTED"})
        self.assertEqual(len(stats["completions"]), 8)
