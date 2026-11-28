from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("spaces", views.StudySpaceViewSet, basename="studyspace")

app_name = "spaces"
urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("offline/", views.offline, name="offline"),
    # Both live at the site root, because the service worker's path decides which pages it can control.
    path("sw.js", views.service_worker, name="service-worker"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("api/areas/", views.AreaBoundaryView.as_view(), name="area-list"),
    path("api/areas/coverage/", views.AreaCoverageView.as_view(), name="area-coverage"),
    path("api/areas/intersecting/", views.AreaIntersectionView.as_view(), name="area-intersecting"),
    path("api/sync-status/", views.SyncStatusView.as_view(), name="sync-status"),
    path("api/", include(router.urls)),
]
