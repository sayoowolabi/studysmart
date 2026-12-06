from django.contrib.auth.views import LogoutView
from django.urls import path

from . import friends_api, sessions_api, views

app_name = "social"
urlpatterns = [
    path("", views.account, name="account"),
    path("signup/", views.signup, name="signup"),
    path("login/", views.LimitedLoginView.as_view(), name="login"),
    # Django only accepts POST for logout, so a link or an image on another site cannot log anyone out.
    path("logout/", LogoutView.as_view(), name="logout"),
    path("delete/", views.delete_account, name="delete"),
    path("friends/", views.friends, name="friends"),
    path("sessions/", views.sessions, name="sessions"),
    path("sessions/<int:pk>/", views.session, name="session"),
]

# Included under /api/friends/ in studysmart/urls.py.
api_urlpatterns = [
    path("", friends_api.FriendsView.as_view(), name="friend-list"),
    path("search/", friends_api.FriendSearchView.as_view(), name="friend-search"),
    path("<int:pk>/", friends_api.FriendDetailView.as_view(), name="friend-detail"),
    path("<int:pk>/accept/", friends_api.AcceptFriendView.as_view(), name="friend-accept"),
]

# Included under /api/sessions/ in studysmart/urls.py.
session_urlpatterns = [
    path("", sessions_api.SessionsView.as_view(), name="session-list"),
    path("<int:pk>/", sessions_api.SessionDetailView.as_view(), name="session-detail"),
    path("<int:pk>/location/", sessions_api.SessionLocationView.as_view(), name="session-location"),
]
