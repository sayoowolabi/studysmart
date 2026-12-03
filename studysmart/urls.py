from django.contrib import admin
from django.urls import include, path

from social.urls import api_urlpatterns, session_urlpatterns

urlpatterns = [
    path("api/friends/", include((api_urlpatterns, "friends"))),
    path("api/sessions/", include((session_urlpatterns, "sessions"))),
    path("", include("spaces.urls")),
    path("admin/", admin.site.urls),
    path("accounts/", include("social.urls")),
]
