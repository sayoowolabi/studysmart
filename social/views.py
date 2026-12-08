# AI assistance: this file was partly written with Claude.
"""Sign-up, login with a limit on failed attempts, and the account page where users can delete their account."""
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from . import login_limit
from .forms import DeleteAccountForm, LoginForm, SignUpForm


def signup(request):
    if request.user.is_authenticated:
        return redirect("spaces:home")
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)  # Straight in, without a second trip to the login page.
            return redirect("spaces:home")
    else:
        form = SignUpForm()
    return render(request, "social/signup.html", {"form": form})


class LimitedLoginView(LoginView):
    """Django's login view, plus the failed-attempt limit in login_limit.py."""

    template_name = "social/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        username = request.POST.get("username", "")
        # Checked before the form, so a blocked visitor's password is never even tested.
        if login_limit.is_blocked(request, username):
            form = self.get_form_class()(request, initial={"username": username})
            context = self.get_context_data(form=form, blocked=True)
            return self.render_to_response(context, status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        login_limit.clear_failures(self.request, form.cleaned_data["username"])
        return super().form_valid(form)

    def form_invalid(self, form):
        login_limit.record_failure(self.request, form.data.get("username", ""))
        return super().form_invalid(form)


@login_required
def account(request):
    return render(request, "social/account.html", {"form": DeleteAccountForm(request.user)})


@login_required
def friends(request):
    # The page is only a shell. Its script loads everything from the friends API.
    return render(request, "social/friends.html")


@login_required
def sessions(request):
    # The page is only a shell. Its script loads the sessions and friends from the API.
    return render(request, "social/sessions.html")


@login_required
def session(request, pk):
    # Also only a shell. The API decides who may see the session, so a non-member gets the page but no data.
    return render(request, "social/session.html", {"session_id": pk})


@login_required
@require_POST
def delete_account(request):
    user = request.user
    # Administrators manage accounts in the admin. This also stops the only superuser being deleted by mistake.
    if user.is_staff:
        return render(request, "social/account.html", status=403)
    form = DeleteAccountForm(user, request.POST)
    if not form.is_valid():
        return render(request, "social/account.html", {"form": form}, status=400)
    logout(request)
    # Deleting the user also deletes everything linked to it, such as friends and friend requests.
    user.delete()
    # Back to the map. Its fresh copy also replaces the offline copy that showed the username.
    return redirect("spaces:home")
