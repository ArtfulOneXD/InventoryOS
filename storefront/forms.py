from django import forms


class ContactForm(forms.Form):
    name = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "Your name", "class": "field-input"}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"placeholder": "your@email.com", "class": "field-input"}),
    )
    phone = forms.CharField(
        required=False,
        max_length=30,
        widget=forms.TextInput(attrs={"placeholder": "(optional)", "class": "field-input"}),
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={"placeholder": "Tell us what you have in mind…", "rows": 5, "class": "field-input"}),
    )
