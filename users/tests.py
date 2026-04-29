from django.test import SimpleTestCase, TestCase

from .forms import RegistrationForm
from .models import CustomUser


class CustomUserHasSavedAddressTests(SimpleTestCase):
    def _user(self, **kwargs):
        u = CustomUser()
        for k, v in kwargs.items():
            setattr(u, k, v)
        return u

    def test_returns_true_when_all_required_fields_present(self):
        u = self._user(address_line1="123 Main St", city="New York", postal_code="10001")
        self.assertTrue(u.has_saved_address())

    def test_returns_false_on_fresh_instance(self):
        self.assertFalse(CustomUser().has_saved_address())

    def test_returns_false_when_address_line1_empty(self):
        u = self._user(address_line1="", city="New York", postal_code="10001")
        self.assertFalse(u.has_saved_address())

    def test_returns_false_when_city_empty(self):
        u = self._user(address_line1="123 Main St", city="", postal_code="10001")
        self.assertFalse(u.has_saved_address())

    def test_returns_false_when_postal_code_empty(self):
        u = self._user(address_line1="123 Main St", city="New York", postal_code="")
        self.assertFalse(u.has_saved_address())

    def test_address_line2_not_required(self):
        u = self._user(address_line1="123 Main St", address_line2="", city="New York", postal_code="10001")
        self.assertTrue(u.has_saved_address())


class RegistrationFormTests(TestCase):
    def _data(self, **overrides):
        data = {
            "first_name": "Lora",
            "last_name": "Smith",
            "email": "lora@example.com",
            "password": "securepassword1",
            "confirm_password": "securepassword1",
        }
        data.update(overrides)
        return data

    def test_valid_data_passes(self):
        form = RegistrationForm(data=self._data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_email_is_lowercased_and_stripped(self):
        form = RegistrationForm(data=self._data(email="  Lora@Example.COM  "))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["email"], "lora@example.com")

    def test_password_too_short_is_invalid(self):
        form = RegistrationForm(data=self._data(password="abc123", confirm_password="abc123"))
        self.assertFalse(form.is_valid())
        self.assertIn("password", form.errors)

    def test_mismatched_passwords_are_invalid(self):
        form = RegistrationForm(data=self._data(confirm_password="different"))
        self.assertFalse(form.is_valid())
        self.assertIn("confirm_password", form.errors)

    def test_duplicate_email_is_invalid(self):
        CustomUser.objects.create_user(username="existing", email="lora@example.com", password="pw123456")
        form = RegistrationForm(data=self._data(email="LORA@EXAMPLE.COM"))
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)
