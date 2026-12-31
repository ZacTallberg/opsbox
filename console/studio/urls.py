from django.urls import path

from . import files, laptops, views

urlpatterns = [
    path("console/", views.console, name="studio-console"),
    path("console/auth", views.console_auth, name="studio-console-auth"),
    path("console/version", views.console_version, name="studio-console-version"),
    path("login", views.site_login, name="studio-login"),
    path("logout", views.sign_out, name="studio-logout"),
    path("in/<str:token>", views.link_in, name="studio-link-in"),
    path("console/upload", views.console_upload, name="studio-console-upload"),
    path("console/upload/<str:name>", views.console_upload_file, name="studio-console-upload-file"),
    path("console/second-step/", views.console_second_step, name="studio-console-second-step"),
    path("console/keys/", views.console_keys, name="studio-console-keys"),
    path("console/box/", views.console_box, name="studio-console-box"),
    path("console/sso/<slug:app>", views.console_sso, name="studio-console-sso"),
    path("console/files/", files.console_files, name="studio-console-files"),
    path("console/files-act", files.console_files_act, name="studio-console-files-act"),
    path("console/files/<path:name>", files.console_file, name="studio-console-file"),
    path("console/laptops/", laptops.laptops, name="studio-console-laptops"),
    path("desk/in", laptops.desk_in, name="studio-desk-in"),
    path("desk/auth", laptops.desk_auth, name="studio-desk-auth"),
    path("console/sw.js", views.console_sw, name="studio-console-sw"),
    path("console/manifest.json", views.console_manifest, name="studio-console-manifest"),
]
