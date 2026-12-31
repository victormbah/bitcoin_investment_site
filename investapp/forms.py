from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.models import User

from .models import Trade


class SignupForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username"]


class LoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Wrong username or password. After 10 wrong tries, logging in pauses for 15 minutes.",
    }


class RecoveryForm(SetPasswordForm):
    """Set a new password using a username and recovery code."""

    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "username"}))
    code = forms.CharField(label="Recovery code", max_length=40, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    field_order = ["username", "code", "new_password1", "new_password2"]


class TradeForm(forms.Form):
    side = forms.ChoiceField(choices=[(Trade.BUY, "Buy"), (Trade.SELL, "Sell")])
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    everything = forms.BooleanField(required=False)

    def clean(self):
        data = super().clean()
        if not data.get("everything") and data.get("amount") is None and "amount" not in self.errors:
            self.add_error("amount", "Enter an amount in dollars.")
        return data
