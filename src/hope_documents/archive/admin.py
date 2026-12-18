import json
import re
from typing import Any

from PIL import Image
from admin_extra_buttons.api import ExtraButtonsMixin, button
from django import forms
from django.contrib import admin, messages
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db.models import Field as ModelField
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.module_loading import import_string
from django_regex.fields import RegexField
from unfold.admin import TabularInline
from unfold.widgets import UnfoldAdminTextInputWidget

from ..extractors import OCRAttributeExtractor
from ..ocr.engine import CV2Config, MatchMode, Processor, ScanEntryInfo, SearchInfo, TSConfig
from ..ocr.loaders import Loader, loader_registry
from ..utils._timeit import time_it
from ..utils.image import get_image_base64
from ..utils.language import fqn
from ..utils.preprocessing import detect_and_normalise
from . import models
from .region import BoundingBox

PSM_CHOICES = (
    (0, "(0) Orientation and script detection (OSD) only."),
    (1, "(1) Automatic page segmentation with OSD."),
    (2, "(2) Automatic page segmentation, but no OSD, or OCR."),
    (3, "(3) Fully automatic page segmentation, but no OSD. (Default)"),
    (4, "(4) Assume a single column of text of variable sizes."),
    (5, "(5) Assume a single uniform block of vertically aligned text."),
    (6, "(6) Assume a single uniform block of text."),
    (7, "(7) Treat the image as a single text line."),
    (8, "(8) Treat the image as a single word."),
    (9, "(9) Treat the image as a single word in a circle."),
    (10, "(10) Treat the image as a single character."),
    (11, "(11) Sparse text. Find as much text as possible in no particular order."),
    (12, "(12) Sparse text with OSD."),
    (13, "(13) Raw line. Treat the image as a single text line, bypassing hacks that are Tesseract-specific."),
)
OEM_CHOICES = (
    (0, "(0) Legacy engine only."),
    (1, "(1) Neural nets LSTM engine only."),
    (2, "(2) Legacy + LSTM engines."),
    (3, "(3) Default, based on what is available."),
)

LOADERS = [(fqn(p), p.__name__) for p in loader_registry]


class TestImageForm(forms.Form):
    image = forms.ImageField(validators=[])
    psm = forms.ChoiceField(initial=11, choices=PSM_CHOICES, help_text="Page segmentation modes")
    oem = forms.ChoiceField(initial=3, choices=OEM_CHOICES, help_text="OCR Engine modes")
    number_only = forms.BooleanField(initial=False, required=False, help_text="Only extract numbers")
    detect = forms.BooleanField(initial=False, required=False, help_text="Try to detect Document type")

    threshold = forms.IntegerField(initial=128, validators=[MinValueValidator(1), MaxValueValidator(255)])
    loaders = forms.MultipleChoiceField(choices=LOADERS, initial=[x[0] for x in LOADERS])

    target = forms.CharField(required=False, help_text="Text to search for in the document")
    max_errors = forms.IntegerField(
        initial=5, validators=[MinValueValidator(0)], help_text="Maximum number of errors allowed for a match"
    )
    mode = forms.TypedChoiceField(
        initial=MatchMode.FIRST.value,
        choices=MatchMode.choices(),
        coerce=lambda x: MatchMode(int(x)),
        help_text="Debug mode",
    )

    def clean_loaders(self) -> list[type[Loader]]:
        return [import_string(p) for p in self.cleaned_data["loaders"]]


@admin.register(models.Country)
class CountryAdmin(admin.ModelAdmin[models.Country]):
    list_display = ["name", "code2", "code3", "number", "full_name", "iso_code2", "iso_code3", "un_code"]
    search_fields = ["code2", "code3", "number", "name", "full_name", "iso_code2", "iso_code3", "un_code"]


@admin.register(models.DocumentType)
class DocumentTypeAdmin(admin.ModelAdmin[models.DocumentType]):
    list_display = ["code", "name", "description"]
    search_fields = ["code", "name"]


@admin.register(models.Attribute)
class AttributeAdmin(admin.ModelAdmin[models.Attribute]):
    list_display = ["name", "description", "system"]
    search_fields = ["name"]
    list_filter = ["system"]

    def get_readonly_fields(self, request: HttpRequest, obj: models.Attribute | None = None) -> list[str]:
        if obj and obj.system:
            return ["name", "system"]
        return ["system"]


class DocumentAttributeInline(TabularInline):
    model = models.DocumentAttribute
    extra = 1
    autocomplete_fields = ["attribute"]
    fields = ["attribute", "validation_expression", "region"]

    def formfield_for_dbfield(self, db_field: ModelField, request: HttpRequest, **kwargs: Any) -> forms.Field | None:
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if isinstance(db_field, RegexField) and formfield is not None:
            formfield.widget = UnfoldAdminTextInputWidget()
        return formfield


@admin.register(models.Document)
class DocumentAdmin(ExtraButtonsMixin, admin.ModelAdmin[models.Document]):
    list_display = ["document_type", "country", "version"]
    search_fields = ["document_type__name", "country__name", "version"]
    list_filter = ["document_type", "country"]
    autocomplete_fields = ["document_type", "country"]
    inlines = [DocumentAttributeInline]

    _BUTTON_STYLE = "background:transparent;color:inherit;border:1px solid currentColor;border-radius:4px;"

    @button(change=True, html_attrs={"style": _BUTTON_STYLE})
    def define_regions(self, request: HttpRequest, pk: str) -> HttpResponse:
        document = get_object_or_404(models.Document, pk=pk)
        doc_attrs = list(
            models.DocumentAttribute.objects.filter(document=document)
            .select_related("attribute")
            .order_by("attribute__name")
        )
        ctx = self.get_common_context(request)
        ctx["document"] = document

        if request.method == "POST":
            if "image" in request.FILES:
                image = Image.open(request.FILES["image"])
                image.load()
                processed = detect_and_normalise(image)
                w, h = processed.size
                return JsonResponse(
                    {"image_src": get_image_base64(processed, img_format="JPEG", quality=85), "width": w, "height": h}
                )
            # Save region coordinates (and optional reference dims)
            ref_w = int(request.POST.get("reference_width") or 0) or None
            ref_h = int(request.POST.get("reference_height") or 0) or None
            if ref_w and ref_h:
                document.reference_width = ref_w
                document.reference_height = ref_h
                document.save(update_fields=["reference_width", "reference_height"])
            for da in doc_attrs:
                x = request.POST.get(f"region_{da.pk}_x", "")
                y = request.POST.get(f"region_{da.pk}_y", "")
                w = request.POST.get(f"region_{da.pk}_width", "")
                h = request.POST.get(f"region_{da.pk}_height", "")
                if all(v.strip() for v in (x, y, w, h)):
                    da.region = BoundingBox.from_rect(float(x), float(y), float(w), float(h))
                else:
                    da.region = None
                da.save(update_fields=["region"])
            self.message_user(request, "Regions saved.")

        ctx["doc_attrs_json"] = json.dumps(
            [
                {
                    "pk": da.pk,
                    "name": da.attribute.name,
                    "region": da.region.to_dict() if da.region else None,
                }
                for da in doc_attrs
            ]
        )
        ctx["doc_attrs"] = doc_attrs
        return render(request, "hope_documents/define_regions.html", ctx)

    @button(change=True, html_attrs={"style": _BUTTON_STYLE})
    def test_regions(self, request: HttpRequest, pk: str) -> HttpResponse:
        document = get_object_or_404(models.Document, pk=pk)
        doc_attrs = list(
            models.DocumentAttribute.objects.filter(document=document)
            .select_related("attribute")
            .order_by("attribute__name")
        )
        ctx = self.get_common_context(request)
        ctx["document"] = document
        ctx["doc_attrs"] = doc_attrs
        ctx["doc_attrs_json"] = json.dumps(
            [
                {
                    "pk": da.pk,
                    "name": da.attribute.name,
                    "region": da.region.to_dict() if da.region else None,
                }
                for da in doc_attrs
            ]
        )

        if request.method == "POST" and request.FILES.get("image"):
            processor = Processor(ts_config=TSConfig(), cv2_config=CV2Config())
            extractor = OCRAttributeExtractor(processor)
            image = Image.open(request.FILES["image"])
            image.load()
            image = detect_and_normalise(image)
            ctx["image_src"] = get_image_base64(image, img_format="JPEG", quality=85)
            proc_w, proc_h = image.size
            sx = proc_w / document.reference_width if document.reference_width else 1.0
            sy = proc_h / document.reference_height if document.reference_height else 1.0
            results = []
            for da in doc_attrs:
                scaled_region = da.region.scale(sx, sy) if da.region else None
                result = extractor.extract_attribute(image, da.attribute.name, scaled_region)
                value = result.value
                valid = None
                if da.validation_expression and value:
                    valid = bool(re.fullmatch(da.validation_expression, value))
                results.append(
                    {
                        "name": da.attribute.name,
                        "has_region": da.region is not None,
                        "value": value,
                        "valid": valid,
                        "validation_expression": da.validation_expression or "",
                    }
                )
            ctx["results"] = results

        return render(request, "hope_documents/test_regions.html", ctx)


@admin.register(models.DocumentAttribute)
class DocumentAttributeAdmin(admin.ModelAdmin[models.DocumentAttribute]):
    list_display = ["document", "attribute", "validation_expression", "region"]
    search_fields = ["document__document_type__name", "document__country__name", "attribute__name"]
    list_filter = ["document__document_type", "document__country", "attribute"]
    autocomplete_fields = ["document", "attribute"]


@admin.register(models.DocumentRule)
class DocumentRuleAdmin(ExtraButtonsMixin, admin.ModelAdmin[models.DocumentRule]):
    list_display = ["country", "type"]
    search_fields = ["code", "name"]
    list_filter = ["country", "type"]
    autocomplete_fields = ["country", "type"]

    @button()  # type: ignore[arg-type]
    def scan_image(self, request: HttpRequest) -> HttpResponse:
        ctx = self.get_common_context(request)
        extractions: list[ScanEntryInfo]
        findings: list[SearchInfo]
        if request.method == "POST":
            form = TestImageForm(request.POST, request.FILES)
            if form.is_valid():
                with time_it() as m:
                    image_file = form.cleaned_data["image"]

                    ts_config = TSConfig(
                        psm=form.cleaned_data["psm"],
                        oem=form.cleaned_data["oem"],
                        number_only=form.cleaned_data["number_only"],
                    )
                    cv2_config = CV2Config(threshold=form.cleaned_data["threshold"])
                    p = Processor(ts_config=ts_config, cv2_config=cv2_config, loaders=form.cleaned_data["loaders"])
                    image = Image.open(image_file)
                    if form.cleaned_data["target"]:
                        findings = list(
                            p.find_text(
                                image,
                                form.cleaned_data["target"],
                                mode=form.cleaned_data["mode"],
                                max_errors=form.cleaned_data["max_errors"],
                            )
                        )
                        if text_found := any(x.found for x in findings):
                            self.message_user(request, "Text found")
                        else:
                            self.message_user(request, "Text not found", messages.WARNING)
                        ctx["text_found"] = text_found
                        ctx["searched_text"] = form.cleaned_data["target"]
                        ctx["results"] = findings
                    else:
                        self.message_user(request, "Document processed")
                        extractions = list(p.process(image_file))
                        ctx["results"] = extractions

                ctx["total_time"] = m

                ctx["infos"] = {"filename": image_file, "config": ts_config}
                ctx["image_src"] = get_image_base64(image_file)
        else:
            form = TestImageForm()
        ctx["form"] = form
        return render(request, "hope_documents/test_image.html", ctx)
