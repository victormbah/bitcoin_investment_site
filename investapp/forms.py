from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Trade


class SignupForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username"]


class TradeForm(forms.Form):
    side = forms.ChoiceField(choices=[(Trade.BUY, "Buy"), (Trade.SELL, "Sell")])
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    everything = forms.BooleanField(required=False)

    def clean(self):
        data = super().clean()
        if not data.get("everything") and data.get("amount") is None and "amount" not in self.errors:
            self.add_error("amount", "Enter an amount in dollars.")
        return data
