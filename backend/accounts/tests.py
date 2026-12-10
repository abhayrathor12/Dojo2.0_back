import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APITestCase

from accounts.models import User
from training.models import TrainingModule

TEMP_MEDIA = tempfile.mkdtemp()
CREATE_URL = "/api/auth/employees/"


def make_photo(name="me.png"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "teal").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


def employee_payload(**over):
    data = {
        "first_name": "Ravi", "last_name": "Kumar", "mobile": "9876543210",
        "email": "Ravi@Example.com", "father_name": "Suresh Kumar",
        "id_type": "AADHAAR", "id_number": "1234 5678 9012", "address": "12 MG Road",
        "state": "Maharashtra", "pincode": "411001",
        "password": "Strong#Pass91", "confirm_password": "Strong#Pass91",
        "photo": make_photo(),
    }
    data.update(over)
    return data


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class AuthTests(APITestCase):
    def setUp(self):
        # Only admins and supervisors can add employees.
        self.staff = User.objects.create_user(email="staff@x.com", password="Strong#Pass91", first_name="Staff",
                                              role=User.Role.SUPERVISOR)
        self.client.force_authenticate(self.staff)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def test_supervisor_creates_l0_employee(self):
        res = self.client.post(CREATE_URL, employee_payload(), format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email="ravi@example.com")
        self.assertEqual(user.role, User.Role.EMPLOYEE)
        self.assertEqual(user.level, "L0")
        self.assertEqual(user.aadhaar, "123456789012")
        self.assertEqual(res.data["user"]["id_number"], "XXXX-XXXX-9012")
        self.assertEqual((user.id_type, user.state, user.pincode), ("AADHAAR", "Maharashtra", "411001"))

    def test_cannot_create_admin_or_higher_level(self):
        res = self.client.post(CREATE_URL, employee_payload(role="ADMIN", level="L4"),
                               format="multipart")
        self.assertEqual(res.status_code, 201)
        user = User.objects.get(email="ravi@example.com")
        self.assertEqual((user.role, user.level), (User.Role.EMPLOYEE, "L0"))

    def test_create_validation(self):
        res = self.client.post(CREATE_URL,
                               employee_payload(pincode="12", state="Atlantis", mobile="12345",
                                              confirm_password="nope", photo="", first_name=""),
                               format="multipart")
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("photo", res.data)  # photo is optional
        for field in ("pincode", "state", "mobile", "first_name"):
            self.assertIn(field, res.data)

    def test_duplicate_email_and_aadhaar_rejected(self):
        self.client.post(CREATE_URL, employee_payload(), format="multipart")
        res = self.client.post(CREATE_URL, employee_payload(), format="multipart")
        self.assertEqual(res.status_code, 400)
        self.assertIn("email", res.data)
        res = self.client.post(CREATE_URL, employee_payload(email="other@example.com"), format="multipart")
        self.assertIn("id_number", res.data)

    def test_login_returns_tokens_and_user(self):
        self.client.post(CREATE_URL, employee_payload(), format="multipart")
        self.client.force_authenticate(None)
        res = self.client.post("/api/auth/login/",
                               {"email": " RAVI@example.com ", "password": "Strong#Pass91"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn("access", res.data)
        self.assertEqual(res.data["user"]["role"], "EMPLOYEE")

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.data["email"], "ravi@example.com")

    def test_admin_creates_employee_without_photo(self):
        admin = User.objects.create_user(email="adm@x.com", password="x", first_name="A", role=User.Role.ADMIN)
        self.client.force_authenticate(admin)
        payload = employee_payload()
        payload.pop("photo")
        res = self.client.post(CREATE_URL, payload, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email="ravi@example.com")
        self.assertFalse(user.photo)
        self.assertEqual(res.data["user"]["employee_id"], user.employee_id)
        self.assertTrue(user.employee_id.startswith("EMP"))

    def test_only_admin_or_supervisor_can_create(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(CREATE_URL, employee_payload(), format="multipart").status_code, 401)
        emp = User.objects.create_user(email="emp@x.com", password="x", first_name="E")
        self.client.force_authenticate(emp)
        self.assertEqual(self.client.post(CREATE_URL, employee_payload(), format="multipart").status_code, 403)
        self.assertFalse(User.objects.filter(email="ravi@example.com").exists())

    def test_public_signup_is_closed(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post("/api/auth/signup/", employee_payload(), format="multipart").status_code, 404)

    def test_inactive_user_cannot_login(self):
        User.objects.create_user(email="sup@x.com", password="Strong#Pass91", first_name="S",
                                 role=User.Role.SUPERVISOR, is_active=False)
        res = self.client.post("/api/auth/login/", {"email": "sup@x.com", "password": "Strong#Pass91"})
        self.assertEqual(res.status_code, 401)

    def test_module_status_for_l0_employee(self):
        user = User.objects.create_user(email="e@x.com", password="Strong#Pass91", first_name="E")
        self.client.force_authenticate(user)
        res = self.client.get("/api/training/modules/")
        status = {m["code"]: m["status"] for m in res.data}
        self.assertEqual(len(status), 8)
        # no content uploaded yet -> open modules show as unavailable
        self.assertEqual(status["L1"], "unavailable")
        self.assertEqual(status["L2"], "locked")
        self.assertEqual(status["QUALITY"], "unavailable")

        user.level = "L2"
        user.save()
        status = {m["code"]: m["status"] for m in self.client.get("/api/training/modules/").data}
        self.assertEqual((status["L1"], status["L2"], status["L3"], status["L4"]),
                         ("completed", "completed", "unavailable", "locked"))

    def test_change_password(self):
        user = User.objects.create_user(email="e@x.com", password="Strong#Pass91", first_name="E")
        self.client.force_authenticate(user)
        bad = self.client.post("/api/auth/change-password/",
                               {"current_password": "wrong", "new_password": "Another#Pass77"})
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/auth/change-password/",
                              {"current_password": "Strong#Pass91", "new_password": "Another#Pass77"})
        self.assertEqual(ok.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("Another#Pass77"))


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class IdProofTests(APITestCase):
    def setUp(self):
        # Only admins and supervisors can add employees.
        self.staff = User.objects.create_user(email="staff@x.com", password="Strong#Pass91", first_name="Staff",
                                              role=User.Role.SUPERVISOR)
        self.client.force_authenticate(self.staff)

    def test_bad_aadhaar_rejected(self):
        res = self.client.post(CREATE_URL, employee_payload(id_number="1234"), format="multipart")
        self.assertIn("id_number", res.data)

    def test_pan_normalised_and_masked(self):
        res = self.client.post(CREATE_URL, employee_payload(id_type="PAN", id_number="abcde1234f"), format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email="ravi@example.com")
        self.assertEqual((user.id_type, user.pan, user.aadhaar), ("PAN", "ABCDE1234F", None))
        self.assertEqual(res.data["user"]["id_number"], "XXXXXX234F")
        self.assertEqual(res.data["user"]["id_type_label"], "PAN card")

    def test_invalid_and_duplicate_pan(self):
        bad = self.client.post(CREATE_URL, employee_payload(id_type="PAN", id_number="1234567890"), format="multipart")
        self.assertIn("id_number", bad.data)
        self.client.post(CREATE_URL, employee_payload(id_type="PAN", id_number="ABCDE1234F"), format="multipart")
        dup = self.client.post(CREATE_URL, employee_payload(email="x@y.com", id_type="PAN", id_number="ABCDE1234F"),
                               format="multipart")
        self.assertIn("id_number", dup.data)

    def test_id_type_required(self):
        res = self.client.post(CREATE_URL, employee_payload(id_type="VOTER"), format="multipart")
        self.assertIn("id_type", res.data)


class EmployeeExportTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(email="boss@x.com", password="Pass@1234", first_name="B")
        for i, lvl in enumerate(["L0", "L1", "L1", "L2"]):
            User.objects.create_user(email=f"e{i}@x.com", password="Pass@1234", first_name=f"Emp{i}", level=lvl,
                                     aadhaar=f"12341234123{i}")
        self.client.force_authenticate(self.admin)

    def test_excel_respects_level_filter(self):
        from openpyxl import load_workbook
        res = self.client.get("/api/admin/employees/export/xlsx/?level=L1")
        self.assertEqual(res.status_code, 200)
        self.assertIn('employees-l1-', res["Content-Disposition"])
        ws = load_workbook(io.BytesIO(res.content)).active
        names = [r[1] for r in ws.iter_rows(min_row=6, values_only=True)]
        self.assertEqual(sorted(names), ["Emp1", "Emp2"])
        self.assertEqual(sorted(r[0] for r in ws.iter_rows(min_row=6, values_only=True)), ["EMP002", "EMP003"])
        self.assertIn("L1 - Operator employees", ws["A2"].value)
        self.assertNotIn("12341234123", str(list(ws.values)))  # ID numbers are masked

    def test_all_levels_and_pdf(self):
        from openpyxl import load_workbook
        res = self.client.get("/api/admin/employees/export/xlsx/")
        self.assertEqual(load_workbook(io.BytesIO(res.content)).active.max_row - 5, 4)
        pdf = self.client.get("/api/admin/employees/export/pdf/?level=L2")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_export_is_admin_only(self):
        emp = User.objects.get(email="e0@x.com")
        self.client.force_authenticate(emp)
        self.assertEqual(self.client.get("/api/admin/employees/export/xlsx/").status_code, 403)


class EmployeeIdTests(TestCase):
    def test_codes_are_sequential_and_employees_only(self):
        a = User.objects.create_user(email="a1@x.com", password="x", first_name="A")
        b = User.objects.create_user(email="b1@x.com", password="x", first_name="B")
        sup = User.objects.create_user(email="s1@x.com", password="x", first_name="S", role="SUPERVISOR")
        admin = User.objects.create_superuser(email="ad@x.com", password="x", first_name="Ad")
        self.assertEqual((a.employee_id, b.employee_id), ("EMP001", "EMP002"))
        self.assertIsNone(sup.employee_id)
        self.assertIsNone(admin.employee_id)
        # continues after the highest code, keeps codes on save
        User.objects.filter(pk=b.pk).update(employee_id="EMP009")
        c = User.objects.create_user(email="c1@x.com", password="x", first_name="C")
        self.assertEqual(c.employee_id, "EMP010")
        c.first_name = "Cee"
        c.save()
        c.refresh_from_db()
        self.assertEqual(c.employee_id, "EMP010")


class OpenAsEmployeeTests(APITestCase):
    URL = "/api/admin/open-as-employee/"

    def setUp(self):
        self.admin = User.objects.create_user(email="adm@x.com", password="x", first_name="A", role=User.Role.ADMIN)
        self.emp = User.objects.create_user(email="Real.Emp@x.com", password="Secret#9911", first_name="Real")

    @override_settings(OPEN_AS_EMPLOYEE_EMAIL="real.emp@x.com")
    def test_admin_gets_employee_session(self):
        self.client.force_authenticate(self.admin)
        res = self.client.post(self.URL)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["user"]["email"], self.emp.email)
        # the issued token really is the employee's
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        me = self.client.get("/api/auth/me/")
        self.assertEqual((me.data["email"], me.data["role"]), (self.emp.email, "EMPLOYEE"))

    @override_settings(OPEN_AS_EMPLOYEE_EMAIL="real.emp@x.com")
    def test_only_admin(self):
        sup = User.objects.create_user(email="s@x.com", password="x", first_name="S", role=User.Role.SUPERVISOR)
        for u in (sup, self.emp):
            self.client.force_authenticate(u)
            self.assertEqual(self.client.post(self.URL).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(self.URL).status_code, 401)

    def test_not_configured_or_missing(self):
        self.client.force_authenticate(self.admin)
        with self.settings(OPEN_AS_EMPLOYEE_EMAIL=""):
            self.assertEqual(self.client.post(self.URL).status_code, 400)
        with self.settings(OPEN_AS_EMPLOYEE_EMAIL="nobody@x.com"):
            self.assertEqual(self.client.post(self.URL).status_code, 404)
        # an admin/supervisor email is never accepted, only employees
        with self.settings(OPEN_AS_EMPLOYEE_EMAIL="adm@x.com"):
            self.assertEqual(self.client.post(self.URL).status_code, 404)
