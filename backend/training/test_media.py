import shutil
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

TEMP_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TEMP_MEDIA, CORS_ALLOWED_ORIGINS=["https://dojo.example.app"],
                   MEDIA_FRAME_ANCESTORS=["https://dojo.example.app"])
class MediaServeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (Path(TEMP_MEDIA) / "training").mkdir(exist_ok=True)
        (Path(TEMP_MEDIA) / "training" / "clip.mp4").write_bytes(bytes(range(100)))

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def test_full_file_with_cors_and_frame_headers(self):
        res = self.client.get("/media/training/clip.mp4", HTTP_ORIGIN="https://dojo.example.app")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(b"".join(res.streaming_content), bytes(range(100)))
        self.assertEqual(res["Access-Control-Allow-Origin"], "https://dojo.example.app")
        self.assertIn("https://dojo.example.app", res["Content-Security-Policy"])
        self.assertNotIn("X-Frame-Options", res)
        self.assertEqual(res["Accept-Ranges"], "bytes")

    def test_range_requests(self):
        res = self.client.get("/media/training/clip.mp4", HTTP_RANGE="bytes=10-19")
        self.assertEqual((res.status_code, res.content, res["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/100"))
        tail = self.client.get("/media/training/clip.mp4", HTTP_RANGE="bytes=-5")
        self.assertEqual(tail.content, bytes(range(95, 100)))
        open_end = self.client.get("/media/training/clip.mp4", HTTP_RANGE="bytes=98-")
        self.assertEqual(open_end.content, bytes([98, 99]))
        self.assertEqual(self.client.get("/media/training/clip.mp4", HTTP_RANGE="bytes=200-").status_code, 416)

    def test_missing_and_traversal(self):
        self.assertEqual(self.client.get("/media/training/none.mp4").status_code, 404)
        self.assertEqual(self.client.get("/media/../manage.py").status_code, 404)
        self.assertEqual(self.client.get("/media/%2e%2e/manage.py").status_code, 404)

    def test_other_origin_gets_no_cors(self):
        res = self.client.get("/media/training/clip.mp4", HTTP_ORIGIN="https://evil.example.com")
        self.assertNotIn("Access-Control-Allow-Origin", res)
