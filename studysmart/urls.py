from django.contrib import admin
from django.urls import include, path

from social.urls import api_urlpatterns

urlpatterns = [
    path("api/friends/", include((api_urlpatterns, "friends"))),
    path("", include("spaces.urls")),
    path("admin/", admin.site.urls),
    path("accounts/", include("social.urls")),
]
