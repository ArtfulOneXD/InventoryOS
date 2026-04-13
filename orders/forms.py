from django import forms


class CheckoutForm(forms.Form):
    DEFAULT_PAYMENT_CHOICES = (
        ("stripe", "Credit / Debit Card"),
        ("paypal", "PayPal"),
    )

    first_name = forms.CharField(max_length=100, label="First Name")
    last_name = forms.CharField(max_length=100, label="Last Name")
    email = forms.EmailField(label="Email Address")
    phone = forms.CharField(max_length=30, required=False, label="Phone (optional)")

    address_line1 = forms.CharField(max_length=255, label="Address")
    address_line2 = forms.CharField(max_length=255, required=False, label="Apartment, suite, etc.")
    city = forms.CharField(max_length=100, label="City")
    state = forms.CharField(max_length=100, label="State / Province")
    postal_code = forms.CharField(max_length=20, label="Postal Code")
    country = forms.CharField(max_length=100, label="Country", initial="US")

    notes = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}),
        required=False,
        label="Order Notes (optional)",
    )
    payment_provider = forms.ChoiceField(
        choices=DEFAULT_PAYMENT_CHOICES,
        initial="stripe",
        label="Payment Method",
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, payment_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        if payment_choices:
            self.fields["payment_provider"].choices = payment_choices

        css = "form-control"
        for name, field in self.fields.items():
            if name == "payment_provider":
                continue
            field.widget.attrs.setdefault("class", css)
        self.fields["notes"].widget.attrs["class"] = css
