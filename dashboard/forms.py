from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from catalog.models import Category, Product, ProductStatus, Supplier
from inventory.models import InventoryItem, SaleChannel


class ProductForm(forms.ModelForm):
    """
    Handles both Product fields and the related InventoryItem fields (quantity,
    low_stock_threshold). Image upload is handled separately via Cloudinary in
    the view — the CloudinaryField on the model is excluded here.
    """

    quantity = forms.IntegerField(
        min_value=0,
        initial=0,
        label="Quantity on hand",
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    low_stock_threshold = forms.IntegerField(
        min_value=0,
        initial=1,
        label="Low stock warning at",
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    image_upload = forms.FileField(
        required=False,
        label="Image",
        widget=forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
    )

    class Meta:
        model = Product
        fields = [
            "title",
            "sku",
            "category",
            "supplier",
            "status",
            "price",
            "cost",
            "materials",
            "size_details",
            "description",
            "is_one_of_a_kind",
            "barcode",
        ]
        # image and slug are excluded — both handled in the view
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Red Dragon Bracelet"}),
            "sku": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "e.g. BRA-DRG-005"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "supplier": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "placeholder": "0.00"}),
            "cost": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "placeholder": "0.00 (optional)"}),
            "materials": forms.TextInput(attrs={"class": "form-control", "placeholder": 'e.g. "glass beads, brass findings"'}),
            "size_details": forms.TextInput(attrs={"class": "form-control", "placeholder": 'e.g. "8 in length"'}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 4}),
            "is_one_of_a_kind": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "barcode": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "Optional"}),
        }
        labels = {
            "supplier": "Source / Maker",
            "is_one_of_a_kind": "This is a one-of-a-kind piece",
            "cost": "Cost (optional)",
            "barcode": "Barcode (optional)",
        }


class UserCreateForm(UserCreationForm):
    class Meta:
        model = get_user_model()
        fields = ["username", "first_name", "last_name", "email", "is_staff"]
        widgets = {
            "username":   forms.TextInput(attrs={"class": "form-control"}),
            "first_name": forms.TextInput(attrs={"class": "form-control"}),
            "last_name":  forms.TextInput(attrs={"class": "form-control"}),
            "email":      forms.EmailInput(attrs={"class": "form-control"}),
            "is_staff":   forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "is_staff": "Grant dashboard access (staff)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Add Bootstrap classes to the password fields inherited from UserCreationForm.
        self.fields["password1"].widget.attrs["class"] = "form-control"
        self.fields["password2"].widget.attrs["class"] = "form-control"


class RecordSaleForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.filter(status=ProductStatus.ACTIVE).order_by("title"),
        empty_label="Select a product…",
        widget=forms.Select(attrs={"class": "form-select form-select-lg"}),
    )
    quantity = forms.IntegerField(
        min_value=1,
        initial=1,
        widget=forms.NumberInput(attrs={"class": "form-control form-control-lg", "min": "1"}),
    )
    sale_channel = forms.ChoiceField(
        choices=SaleChannel.choices,
        widget=forms.RadioSelect(),
        initial=SaleChannel.IN_PERSON,
    )
    note = forms.CharField(
        required=False,
        label="Note (optional)",
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. market sale, customer name…",
        }),
    )
