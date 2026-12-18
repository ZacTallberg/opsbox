"""The promises this app was born with. Add the app's own tests below them, and run them all in the
image before every ship (CLAUDE.md, "Tests")."""
import json
import os
import tempfile

from django.test import TestCase, override_settings

from .owner import tell_owner
from .views import operator_required


class BornWith(TestCase):
    def test_the_front_page_says_which_build_it_is(self):
        self.assertContains(self.client.get("/"), '<meta name="build" content="build-')

    def test_it_can_live_on_a_home_screen(self):
        m = self.client.get("/manifest.webmanifest").json()
        self.assertEqual((m["display"], m["icons"][0]["src"]), ("standalone", "/icon.svg"))
        self.assertContains(self.client.get("/icon.svg"), "<svg")
        self.assertContains(self.client.get("/"), 'rel="manifest"')

    def test_health_answers(self):
        self.assertEqual(self.client.get("/health/").json()["status"], "ok")

    def test_a_page_for_the_operator_sends_anyone_else_to_the_console(self):
        from django.http import HttpResponse
        from django.test import RequestFactory
        from django.contrib.auth.models import AnonymousUser
        request = RequestFactory().get("/private/")
        request.user = AnonymousUser()
        answer = operator_required(lambda r: HttpResponse("secret"))(request)
        self.assertEqual(answer.status_code, 302)
        self.assertNotIn(b"secret", answer.content)

    def test_a_note_for_the_operator_is_left_where_the_box_looks(self):
        with tempfile.TemporaryDirectory() as d, override_settings(DATA_DIR=d):
            self.assertTrue(tell_owner("New sign-up", "Maria is bringing lasagne"))
            names = [n for n in os.listdir(os.path.join(d, "tell-owner")) if n.endswith(".json")]
            self.assertEqual(len(names), 1)
            with open(os.path.join(d, "tell-owner", names[0]), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["title"], "New sign-up")
