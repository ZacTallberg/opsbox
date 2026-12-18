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

    def test_names_get_a_colour_and_initials_of_their_own(self):
        from .templatetags.look import hue, initials
        self.assertEqual(hue("Lily"), hue(" lily "))
        self.assertTrue(0 <= hue("Grandma Ruth") < 360)
        self.assertEqual((initials("Grandma Ruth"), initials("lily"), initials("")), ("GR", "L", "?"))

    def test_a_picture_someone_added_is_served_and_nothing_outside_it(self):
        with tempfile.TemporaryDirectory() as d, override_settings(MEDIA_ROOT=d):
            open(os.path.join(d, "face.jpg"), "wb").write(b"\xff\xd8picture")
            self.assertEqual(b"".join(self.client.get("/media/face.jpg").streaming_content), b"\xff\xd8picture")
            self.assertIn(self.client.get("/media/../settings.py").status_code, (400, 404))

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

    @override_settings(SSO_KEY="k" * 40, APP_NAME="t")
    def test_a_member_of_the_console_arrives_as_themselves_and_cannot_take_an_app_account(self):
        import secrets
        from django.contrib.auth import get_user_model
        from django.core import signing

        def arrive(name):
            c = self.client_class()
            t = signing.dumps({"u": name, "n": secrets.token_urlsafe(16), "a": "t"}, key="k" * 40, salt="opsbox.sso")
            return c, c.get("/sso/", {"t": t, "next": "/"})
        c, answer = arrive("mum")
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(int(c.session["_auth_user_id"]), get_user_model().objects.get(username="mum").pk)
        get_user_model().objects.create_user("bob", password="his own sign-in here")
        _, refused = arrive("bob")
        self.assertEqual(refused.status_code, 403)

    def test_a_note_for_the_operator_is_left_where_the_box_looks(self):
        with tempfile.TemporaryDirectory() as d, override_settings(DATA_DIR=d):
            self.assertTrue(tell_owner("New sign-up", "Maria is bringing lasagne"))
            names = [n for n in os.listdir(os.path.join(d, "tell-owner")) if n.endswith(".json")]
            self.assertEqual(len(names), 1)
            with open(os.path.join(d, "tell-owner", names[0]), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["title"], "New sign-up")
