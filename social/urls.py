from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = "social"
urlpatterns = [
    path("", views.account, name="account"),
    path("signup/", views.signup, name="signup"),
    path("login/", views.LimitedLoginView.as_view(), name="login"),
    # Django only accepts POST for logout, so a link or an image on another site cannot log anyone out.
    path("logout/", LogoutView.as_view(), name="logout"),
    path("delete/", views.delete_account, name="delete"),
]
