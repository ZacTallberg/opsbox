from django.urls import path

from . import views

app_name = "app"
urlpatterns = [
    path("", views.home, name="home"),
    path("health/", views.health, name="health"),
    path("robots.txt", views.robots, name="robots"),
    path("sso/", views.sso, name="sso"),
    path("message/", views.message, name="message"),
    path("inbox/", views.inbox, name="inbox"),
]
