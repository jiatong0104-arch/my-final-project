from django.urls import path

from .views import HomeView, SwitchModeView, TeachView, robots_txt

app_name = "core"

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("teach/", TeachView.as_view(), name="teach"),
    path("robots.txt", robots_txt, name="robots"),
    path("mode/", SwitchModeView.as_view(), name="switch-mode"),
]
