"""The front door is the operator's sign-in; the console lives under /studio/."""
from django.urls import include, path

urlpatterns = [
    path("", include("app.urls")),
    path("studio/", include("studio.urls")),
]
