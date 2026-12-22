from unittest import TestCase

from app import response


class AppTest(TestCase):
    def test_health(self):
        self.assertEqual(response("/health"), (200, b"ok\n"))

    def test_home(self):
        status, body = response("/")
        self.assertEqual(status, 200)
        self.assertIn(b"VDC PaaS", body)

    def test_missing(self):
        self.assertEqual(response("/missing")[0], 404)
