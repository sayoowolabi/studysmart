# AI assistance: this file was partly written with Claude.
from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm


class BootstrapFieldsMixin:
    """Gives every input Bootstrap's form-control style."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class SignUpForm(BootstrapFieldsMixin, UserCreationForm):
    """Django's own sign-up form: a username and the password twice, checked by AUTH_PASSWORD_VALIDATORS."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Tells phones and password managers what each box is for.
        self.fields["username"].widget.attrs["autocomplete"] = "username"
        self.fields["password1"].widget.attrs["autocomplete"] = "new-password"
        self.fields["password2"].widget.attrs["autocomplete"] = "new-password"


class LoginForm(BootstrapFieldsMixin, AuthenticationForm):
    """Django's own login form, styled."""


class DeleteAccountForm(BootstrapFieldsMixin, forms.Form):
    """Asks for the password again, so nobody can delete an account left logged in on a shared computer."""

    password = forms.CharField(
        label="Your password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("That password is not correct.")
        return password
