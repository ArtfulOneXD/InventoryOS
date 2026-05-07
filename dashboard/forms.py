from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from catalog.models import Product, ProductStatus, ProductVariant
from inventory.models import InventoryReason, SaleChannel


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

    def __init__(self, *args, include_inventory=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not include_inventory:
            self.fields.pop("quantity", None)
            self.fields.pop("low_stock_threshold", None)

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
            "cloudinary_folder",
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
            "cloudinary_folder": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "Assets/{Category}/{Product folder}"}),
        }
        labels = {
            "supplier": "Source / Maker",
            "is_one_of_a_kind": "This is a one-of-a-kind piece",
            "cost": "Cost (optional)",
            "barcode": "Barcode (optional)",
        }


class VariantForm(forms.ModelForm):
    initial_stock = forms.IntegerField(
        min_value=0,
        initial=0,
        label="Initial stock",
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    class Meta:
        model = ProductVariant
        fields = ["option_type", "option_label", "sku", "price", "is_active"]
        widgets = {
            "option_type": forms.TextInput(attrs={"class": "form-control", "placeholder": "Usually Color"}),
            "option_label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. green"}),
            "sku": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "e.g. BRA-DRG-GRN"}),
            "price":        forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "is_active":    forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "option_type": "What changes?",
            "option_label": "Color / folder name",
            "is_active":    "Active",
        }


class VariantStockAdjustmentForm(forms.Form):
    delta = forms.IntegerField(
        label="Stock change",
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. 3 or -1",
        }),
    )
    reason = forms.ChoiceField(
        choices=[
            (InventoryReason.PURCHASE, "Made / received more stock"),
            (InventoryReason.SALE, "Item sold"),
            (InventoryReason.RETURN, "Customer return"),
            (InventoryReason.DAMAGE, "Damaged / removed stock"),
            (InventoryReason.MANUAL_ADJUSTMENT, "Manual count correction"),
            (InventoryReason.INITIAL_STOCK, "Initial count setup"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    note = forms.CharField(
        required=False,
        label="Note",
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Optional note, e.g. counted at craft fair",
        }),
    )

    def clean_delta(self):
        delta = self.cleaned_data["delta"]
        if delta == 0:
            raise forms.ValidationError("Stock change cannot be 0.")
        return delta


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
    variant = forms.ModelChoiceField(
        queryset=ProductVariant.objects.filter(
            product__status=ProductStatus.ACTIVE,
            is_active=True,
        )
        .select_related("product", "inventory_item")
        .order_by("product__title", "-is_default", "option_label"),
        empty_label="Select item sold…",
        label="Item sold",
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].label_from_instance = self._variant_label

    @staticmethod
    def _variant_label(variant):
        label = variant.option_label or "default"
        return f"{variant.product.title} — {label} ({variant.sku}, stock: {variant.available_stock})"


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        from core.models import SiteSettings
        model = SiteSettings
        fields = [
            "banner_enabled", "banner_text", "banner_color", "banner_text_color",
            "hero_heading", "hero_subtext", "hero_cta_text",
            "hero_bg_image", "hero_overlay_opacity",
            "home_page_size", "home_max_custom_orders",
        ]
        fields = [
            "banner_enabled", "banner_text", "banner_color", "banner_text_color",
            "hero_heading", "hero_subtext", "hero_cta_text", "hero_overlay_opacity",
            "home_page_size", "home_max_custom_orders",
        ]
        widgets = {
            "banner_text":       forms.TextInput(attrs={"class": "form-control"}),
            "banner_color":      forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"}),
            "banner_text_color": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"}),
            "banner_enabled":    forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "hero_heading":      forms.Textarea(attrs={"rows": 2, "class": "form-control"}),
            "hero_subtext":      forms.Textarea(attrs={"rows": 3, "class": "form-control"}),
            "hero_cta_text":     forms.TextInput(attrs={"class": "form-control"}),
            "hero_overlay_opacity": forms.NumberInput(attrs={"step": "0.05", "min": "0", "max": "1", "class": "form-control"}),
            "home_page_size":    forms.NumberInput(attrs={"class": "form-control", "min": "1", "max": "48"}),
            "home_max_custom_orders": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
        }
