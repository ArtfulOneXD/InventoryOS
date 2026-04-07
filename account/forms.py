from django import forms
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError

from users.models import CustomUser


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=100, label="First Name",
                                  widget=forms.TextInput(attrs={"class": "sf-input"}))
    last_name = forms.CharField(max_length=100, label="Last Name",
                                 widget=forms.TextInput(attrs={"class": "sf-input"}))
    email = forms.EmailField(label="Email Address",
                              widget=forms.EmailInput(attrs={"class": "sf-input"}))

    # Password change — all optional; only processed if new_password is filled
    current_password = forms.CharField(required=False, label="Current Password",
                                        widget=forms.PasswordInput(attrs={"class": "sf-input"}))
    new_password = forms.CharField(required=False, label="New Password",
                                    widget=forms.PasswordInput(attrs={"class": "sf-input"}))
    confirm_password = forms.CharField(required=False, label="Confirm New Password",
                                        widget=forms.PasswordInput(attrs={"class": "sf-input"}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = CustomUser.objects.filter(email__iexact=email).exclude(pk=self.user.pk)
        if qs.exists():
            raise ValidationError("That email is already in use by another account.")
        return email

    def clean(self):
        cleaned = super().clean()
        new_pw = cleaned.get("new_password")
        if new_pw:
            if len(new_pw) < 8:
                self.add_error("new_password", "Password must be at least 8 characters.")
            current_pw = cleaned.get("current_password")
            if not current_pw:
                self.add_error("current_password", "Enter your current password to set a new one.")
            elif not self.user.check_password(current_pw):
                self.add_error("current_password", "Current password is incorrect.")
            confirm = cleaned.get("confirm_password")
            if new_pw and confirm and new_pw != confirm:
                self.add_error("confirm_password", "Passwords do not match.")
        return cleaned


class AddressForm(forms.Form):
    address_line1 = forms.CharField(max_length=255, label="Address Line 1",
                                     widget=forms.TextInput(attrs={"class": "sf-input"}))
    address_line2 = forms.CharField(max_length=255, required=False, label="Address Line 2 (optional)",
                                     widget=forms.TextInput(attrs={"class": "sf-input"}))
    city = forms.CharField(max_length=100, label="City",
                            widget=forms.TextInput(attrs={"class": "sf-input"}))
    state = forms.CharField(max_length=100, label="State / Province",
                             widget=forms.TextInput(attrs={"class": "sf-input"}))
    postal_code = forms.CharField(max_length=20, label="Postal Code",
                                   widget=forms.TextInput(attrs={"class": "sf-input"}))
    country = forms.CharField(max_length=100, label="Country",
                               widget=forms.TextInput(attrs={"class": "sf-input"}))
