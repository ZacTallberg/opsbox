from django.urls import path
from . import notices, views

app_name = "app"
urlpatterns = [
    path("", views.home, name="home"),
    path("health/", views.health, name="health"),
    path("notices/", notices.index, name="notices"),
    path("notices/licenses/<str:name>", notices.text, name="notice"),
]
