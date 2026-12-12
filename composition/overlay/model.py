"""Versioned envelope projects and bounded declarative barcode payloads."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from composition.engine.barcode_profiles import INSERTER_I25, BarcodeProfile
from composition.engine.barcode_profiles import BarcodeToken as BarcodeToken
from composition.pdf_source.model import EnvelopeSettings, SourceInfo
from composition.pdf_source.planner import SCOPES, SYSTEM_FIELDS, EnvelopePlan
from composition.production.model import new_job_id, now
from composition.template.model import (
    CompositionError,
    Element,
    Template,
    omit_inactive_text_fit,
    required_fields,
)


@dataclass
class OverlayObject:
    element: Element
    scope: str = "all_source"
    letter_page: int = 1
    control: bool = False
    profile: BarcodeProfile | None = None
    template_ids: list[str] = field(default_factory=list)


@dataclass
class EnvelopeSpec:
    source: SourceInfo
    settings: EnvelopeSettings = field(default_factory=EnvelopeSettings)
    objects: list[OverlayObject] = field(default_factory=list)
    required_scope: str = "all_source"
    name: str = "Envelope overlay"
    overlay_version: int = 8
    project_kind: str = "pdf_overlay"
    external_fields: list[str] = field(default_factory=list)
    detection_review: dict = field(default_factory=dict)
    source_link: dict = field(default_factory=dict)
    media: dict = field(default_factory=dict)
    customer_profile: dict = field(default_factory=dict)

    @property
    def requires_control_barcode(self) -> bool:
        """A declared machine-control object opts the project into read-position checks."""
        return any(obj.control for obj in self.objects)

    @property
    def needs_detection_review(self):
        return self.detection_review.get("required") is True and self.detection_review.get("accepted") is not True

    @property
    def needs_source_review(self):
        return self.source_link.get("review_required", False)

    @property
    def template_ids(self):
        review = self.detection_review
        if review.get("report_version") == 3:
            return review.get("template_ids", [])
        if review.get("profile"):
            from composition.pdf_source.profile_library import validate_profile
            profile = validate_profile(review["profile"], for_scan=True)
            return sorted({r["template_id"] for r in profile["rule_sets"]})
        return []

    @property
    def contextual_fields(self):
        return {"TemplateID"} if self.overlay_version == 9 and self.template_ids else set()

    def validate(self):
        from composition.media.model import MediaSpec
        MediaSpec.from_dict(self.media)
        from composition.handoff import validate_link
        validate_link(self.source_link)
        if self.source_link and (len(self.source_link["page_map"]) != self.source.pages or self.source_link["sha256"] != self.source.sha256):
            raise CompositionError("PDF source provenance does not match the source snapshot.")
        if type(self.overlay_version) is not int or self.overlay_version not in (8, 9) or self.project_kind != "pdf_overlay":
            raise CompositionError("Unsupported envelope project version.")
        if (not isinstance(self.external_fields,list) or len(self.external_fields)>400
                or any(not isinstance(v,str) or not re.fullmatch(r"(?:Page_|Envelope_)?[A-Za-z_][A-Za-z0-9_]{0,63}",v)
                       or v in SYSTEM_FIELDS or v.startswith("Barcode_") for v in self.external_fields)
                or len(set(self.external_fields))!=len(self.external_fields)):
            raise CompositionError("Invalid workflow extraction fields.")
        if not isinstance(self.name, str) or len(self.name) > 200:
            raise CompositionError("Invalid envelope project name.")
        if not isinstance(self.source.path, str) or not isinstance(self.source.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.source.sha256):
            raise CompositionError("Inspect a PDF source before saving/generating an overlay.")
        if type(self.source.size) is not int or self.source.size < 1 or type(self.source.mtime_ns) is not int:
            raise CompositionError("Invalid source fingerprint.")
        if not isinstance(self.source.geometries, list):
            raise CompositionError("Invalid source geometry.")
        if self.source.geometry_mode not in ("roles", "uniform"):
            raise CompositionError("Unsupported source geometry mode.")
        if self.settings.groups and self.source.geometry_mode != "uniform":
            raise CompositionError("Reinspect the source for dynamic grouping.")
        if len(self.source.geometries) != (1 if self.source.geometry_mode == "uniform" else self.settings.pages_per_envelope):
            raise CompositionError("Reinspect the source after changing pages per envelope.")
        import math
        for item in self.source.geometries:
            if (not isinstance(item, dict) or type(item.get("rotation")) is not int or
                item["rotation"] not in (0, 90, 180, 270) or
                any(type(item.get(key)) not in (int, float) or not math.isfinite(item[key])
                    or not 1 <= item[key] <= 2000*72/25.4 for key in ("width_pt", "height_pt"))):
                raise CompositionError("Invalid source page dimensions/rotation.")
        plan = EnvelopePlan(self.source.pages, self.settings)
        if (not isinstance(self.detection_review, dict) or
                ("required" in self.detection_review and type(self.detection_review["required"]) is not bool)):
            raise CompositionError("Invalid detection review.")
        if self.settings.groups and (self.detection_review.get("accepted") is not True or
                self.detection_review.get("source_sha256") != self.source.sha256 or
                self.detection_review.get("groups") != self.settings.groups or
                self.detection_review.get("excluded_pages") != self.settings.excluded_pages):
            raise CompositionError("Review and accept detection boundaries for this source before production.")
        if self.settings.groups and self.detection_review.get("report_version") == 3:
            if self.overlay_version != 9:
                raise CompositionError("Classified mailpieces require overlay version 9.")
            from composition.pdf_source.classification import validate_descriptor
            validate_descriptor(self.detection_review, self.source, self.settings.groups, self.settings.excluded_pages)
        elif self.settings.groups:
            from composition.pdf_source.detection import DetectionConfig
            try:
                DetectionConfig(**self.detection_review["config"]).validate()
                findings = self.detection_review["findings"]
                evidence = self.detection_review["evidence"]
                edits = self.detection_review["edits"]
                if (self.detection_review["pages"] != self.source.pages or
                        not isinstance(findings, list) or len(findings) > self.source.pages*6+10 or
                        not isinstance(evidence, list) or not isinstance(edits, list)):
                    raise CompositionError("Invalid detection audit record.")
                for finding in findings:
                    if (not isinstance(finding, dict) or type(finding.get("page")) is not int or
                            not 1 <= finding["page"] <= self.source.pages or
                            not isinstance(finding.get("message"), str) or len(finding["message"]) > 1000):
                        raise CompositionError("Invalid detection finding.")
                for boundary in evidence:
                    if (not isinstance(boundary, dict) or type(boundary.get("page")) is not int or
                            not 1 <= boundary["page"] <= self.source.pages or
                            not isinstance(boundary.get("matched"), list) or
                            any(not isinstance(item, str) for item in boundary["matched"])):
                        raise CompositionError("Invalid boundary evidence.")
            except (KeyError, TypeError) as exc:
                raise CompositionError("Invalid detection audit record.") from exc
        if self.required_scope not in SCOPES[:-1]:
            raise CompositionError("Choose a supported required barcode read scope.")
        if (not isinstance(self.customer_profile, dict) or (self.customer_profile and (
                self.overlay_version != 9 or set(self.customer_profile) != {"profile_id", "name", "revision"}
                or not isinstance(self.customer_profile["profile_id"], str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.customer_profile["profile_id"])
                or not isinstance(self.customer_profile["name"], str) or not 1 <= len(self.customer_profile["name"]) <= 120
                or type(self.customer_profile["revision"]) is not int or not 1 <= self.customer_profile["revision"] <= 1000000))):
            raise CompositionError("Invalid customer production profile identity.")
        contextual = self.contextual_fields
        if contextual & set(self.external_fields):
            raise CompositionError("TemplateID is reserved for the classified mailpiece; rename the extraction field.")
        template = render_template(self)
        unknown = required_fields(template)-SYSTEM_FIELDS-contextual-set(self.external_fields)-{barcode_field(obj) for obj in self.objects if obj.profile}
        if unknown:
            raise CompositionError("Unknown overlay fields: " + ", ".join(sorted(unknown)))
        for obj in self.objects:
            if (not isinstance(obj.template_ids, list) or len(obj.template_ids) > 16
                    or any(not isinstance(t, str) or t not in self.template_ids for t in obj.template_ids)
                    or len(set(obj.template_ids)) != len(obj.template_ids)
                    or (obj.template_ids and self.overlay_version != 9)):
                raise CompositionError("Overlay TemplateID scope must use a known type in a version 9 profile.")
            page_limit = self.source.pages if self.needs_detection_review else plan.max_source_pages
            if self.needs_source_review:
                page_limit = max(100, self.source.pages)
            if obj.scope != "letter_page":
                page_limit = max(100, page_limit)
            if obj.scope not in SCOPES or type(obj.letter_page) is not int or not 1 <= obj.letter_page <= page_limit:
                raise CompositionError("Invalid overlay object page scope.")
            if type(obj.control) is not bool or (obj.control and obj.element.type not in ("code128", "i25", "qr")):
                raise CompositionError("A machine control object must be a barcode.")
            if obj.element.type in ("code128", "i25", "qr"):
                if obj.profile is None:
                    raise CompositionError("Barcode objects need a declarative profile.")
                obj.profile.validate(set(self.external_fields) | contextual)
                if obj.profile.preset == INSERTER_I25 and (
                        obj.element.type != "i25" or not obj.control or obj.scope != "front"):
                    raise CompositionError("Inserter I25 must be an I25 control barcode on sheet fronts.")
            elif obj.profile is not None:
                raise CompositionError("Only barcode objects use barcode profiles.")

    def to_dict(self):
        value = asdict(self)
        for obj in value["objects"]:
            omit_inactive_text_fit(obj["element"])
        if self.overlay_version < 9:
            value.pop("customer_profile", None)
            for obj in value["objects"]:
                if not obj["template_ids"]:
                    obj.pop("template_ids")
        return value

    @classmethod
    def from_dict(cls, raw):
        try:
            data = dict(raw)
            version = data.get("overlay_version", 1)
            if type(version) is not int or version not in (1, 2, 3, 4, 5, 6, 7, 8, 9):
                raise CompositionError("Unsupported envelope project version.")
            if version<6 and data.get("media"):
                raise CompositionError("Print Media requires overlay version 6.")
            if version < 5 and data.get("external_fields"):
                raise CompositionError("Workflow extraction fields require envelope project version 5.")
            if version < 4 and data.get("source_link"):
                raise CompositionError("PDF source links require envelope project version 4.")
            if version == 1 and any(obj.get("element", {}).get("rotation_deg", 0) != 0 for obj in data.get("objects", [])):
                raise CompositionError("Object rotation requires envelope project version 2.")
            if version < 3 and (data.get("settings", {}).get("groups") or
                    data.get("settings", {}).get("excluded_pages") or data.get("source", {}).get("geometry_mode", "roles") != "roles"):
                raise CompositionError("Dynamic detection requires envelope project version 3.")
            if version < 7 and any(obj.get("profile", {}).get("preset") == INSERTER_I25
                                   for obj in data.get("objects", []) if obj.get("profile")):
                raise CompositionError("Inserter I25 requires overlay version 7.")
            if version < 8 and any(obj.get("profile", {}).get("layout_mode") == "fixed"
                                   for obj in data.get("objects", []) if obj.get("profile")):
                raise CompositionError("Fixed-length barcode layouts require overlay version 8.")
            if version < 9 and data.get("customer_profile"):
                raise CompositionError("Customer production profiles require overlay version 9.")
            if version < 9 and any(obj.get("template_ids") for obj in data.get("objects", [])):
                raise CompositionError("TemplateID scopes require overlay version 9.")
            if version < 9 and data.get("detection_review", {}).get("report_version") == 3:
                raise CompositionError("Classified mailpieces require overlay version 9.")
            data["overlay_version"] = 9 if version == 9 else 8
            data["source"] = SourceInfo(**data["source"])
            data["settings"] = EnvelopeSettings(**data["settings"])
            stub = Template(width_mm=2000, height_mm=2000).to_dict()
            stub["pages"][0]["elements"] = [item["element"] for item in data["objects"]]
            parsed = Template.from_dict(stub)
            objects = []
            for item, element in zip(data["objects"], parsed.elements, strict=True):
                item = dict(item)
                profile = item.get("profile")
                if profile is not None:
                    item["profile"] = BarcodeProfile.from_dict(profile)
                item["element"] = element
                objects.append(OverlayObject(**item))
            data["objects"] = objects
            result = cls(**data)
            result.validate()
            return result
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, CompositionError):
                raise
            raise CompositionError(f"Invalid envelope project: {exc}") from exc


def barcode_field(obj):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", obj.element.id):
        raise CompositionError("Overlay object IDs need 1 to 64 letters, digits or underscores.")
    return "Barcode_" + obj.element.id


def render_template(spec):
    import copy

    from composition.template.model import validate_template
    elements = []
    for obj in spec.objects:
        element = copy.deepcopy(obj.element)
        element.barcode_profile = {}
        if obj.profile:
            element.value = "{{" + barcode_field(obj) + "}}"
        elements.append(element)
    template = Template(width_mm=2000, height_mm=2000, elements=elements)
    validate_template(template)
    return template


@dataclass
class OverlayJob:
    project: dict
    output_dir: str
    job_id: str = field(default_factory=new_job_id)
    chunk_size: int = 500
    auto_repair: bool = True
    output_name: str = "production.pdf"
    variable_context: dict = field(default_factory=dict)
    output_policy: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.variable_context:
            from core.variables import VariableContext
            self.variable_context=VariableContext.for_job(input_path=self.project.get("source",{}).get("path",""),
                job_id=self.job_id,job_name=self.project.get("name","")).to_dict()


@dataclass
class OverlayResult:
    job_id: str
    status: str = "running"
    started_at: str = field(default_factory=now)
    finished_at: str = ""
    source_pages: int = 0
    copied_source_pages: int = 0
    excluded_source_pages: int = 0
    rendered_inserted_blanks: int = 0
    input_envelopes: int = 0
    processed_envelopes: int = 0
    composed_envelopes: int = 0
    unverified_envelopes: int = 0
    successful_envelopes: int = 0
    failed_envelopes: int = 0
    expected_pages: int = 0
    generated_pages: int = 0
    inserted_blanks: int = 0
    sheets: int = 0
    expected_barcodes: int = 0
    rendered_barcodes: int = 0
    decoded_barcodes: int = 0
    generated_files: int = 0
    output_pdf: str = ""
    output_ps: str = ""
    output_files: list[dict] = field(default_factory=list)
    output_policy: dict = field(default_factory=dict)
    report_dir: str = ""
    error: str = ""
    error_envelope: int | None = None
    error_source_page: int | None = None
    error_output_page: int | None = None
    warnings: list[str] = field(default_factory=list)
    font_scan: dict = field(default_factory=dict)
    composer_peak_memory_bytes: int = 0
    assembler_peak_memory_bytes: int = 0
    output_size: int = 0
    media_summary: dict = field(default_factory=dict)
