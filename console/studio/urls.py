from django.urls import path

from . import views

urlpatterns = [
    path("console/", views.console, name="studio-console"),
    path("console/auth", views.console_auth, name="studio-console-auth"),
    path("console/version", views.console_version, name="studio-console-version"),
    path("login", views.site_login, name="studio-login"),
    path("logout", views.sign_out, name="studio-logout"),
    path("console/upload", views.console_upload, name="studio-console-upload"),
    path("console/second-step/", views.console_second_step, name="studio-console-second-step"),
    path("console/sso/<slug:app>", views.console_sso, name="studio-console-sso"),
    path("console/files/", views.console_files, name="studio-console-files"),
    path("console/files/<path:name>", views.console_file, name="studio-console-file"),
    path("console/sw.js", views.console_sw, name="studio-console-sw"),
    path("console/manifest.json", views.console_manifest, name="studio-console-manifest"),
]
