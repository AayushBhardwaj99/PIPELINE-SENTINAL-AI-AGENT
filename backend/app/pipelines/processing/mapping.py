"""Validate backend-owned mappings once, then apply them without touching the database."""

from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError

from app.models import SchemaMapping, Transformation
from app.pipelines.extraction.models import JSONValue

from .models import ConfigurationError, Issue
from .validation import CanonicalInvoice, DateFormat

RULES = {
    Transformation.TRIM: str.strip,
    Transformation.UPPER: str.upper,
    Transformation.LOWER: str.lower,
}
FIELDS = CanonicalInvoice.model_fields
REQUIRED = {name for name, field in FIELDS.items() if field.is_required()}


def validate_mappings(mappings: Sequence[SchemaMapping], date_format: DateFormat) -> None:
    sources: set[str] = set()
    targets: set[str] = set()
    for mapping in mappings:
        source, target = mapping.source_field, mapping.target_field
        if target not in FIELDS:
            raise ConfigurationError("unsupported_target", "Unknown invoice target field")
        if not source.strip() or source in sources or target in targets:
            raise ConfigurationError(
                "ambiguous_mapping", "Expected unique source and target fields"
            )
        sources.add(source)
        targets.add(target)
        rule = mapping.transformation
        if rule is not None and rule not in RULES:
            raise ConfigurationError("unsupported_rule", "Unknown transformation identifier")
        if mapping.default_value is not None:
            value = mapping.default_value
            if rule is not None:
                value = RULES[rule](value)
            try:
                # Validate even unused defaults before the first record is processed.
                TypeAdapter(FIELDS[target].rebuild_annotation()).validate_python(
                    value, strict=True, context={"date_format": date_format}
                )
            except ValidationError:
                raise ConfigurationError("invalid_default", "Invalid configured default") from None
    if REQUIRED - targets:
        raise ConfigurationError("missing_mapping", "A required invoice target has no mapping")


def transform(
    raw: dict[str, JSONValue], mappings: Sequence[SchemaMapping], date_format: DateFormat
) -> tuple[CanonicalInvoice | None, tuple[Issue, ...]]:
    values = {}
    sources = {}
    errors = []
    for mapping in mappings:
        source, target = mapping.source_field, mapping.target_field
        sources[target] = source
        if source not in raw and mapping.default_value is None and not mapping.is_required:
            continue
        value = raw.get(source, mapping.default_value)
        if mapping.is_required and (value is None or isinstance(value, str) and not value.strip()):
            errors.append(
                Issue(
                    stage="mapping",
                    code="missing_required_source",
                    message="Required source value is absent, null or blank",
                    source_field=source,
                    target_field=target,
                )
            )
            continue
        if mapping.transformation is not None and value is not None:
            if not isinstance(value, str):
                errors.append(
                    Issue(
                        stage="transformation",
                        code="unsupported_value_type",
                        message="Text rule requires a string",
                        source_field=source,
                        target_field=target,
                    )
                )
                continue
            rule = RULES.get(mapping.transformation)
            if rule is None:
                raise ConfigurationError("unsupported_rule", "Unknown transformation identifier")
            value = rule(value)
        values[target] = value

    if errors:
        return None, tuple(errors)
    try:
        return CanonicalInvoice.model_validate(values, context={"date_format": date_format}), ()
    except ValidationError as exc:
        for error in exc.errors(include_input=False, include_url=False, include_context=False):
            target = str(error["loc"][0])
            code = error["type"]
            if code == "missing":
                code = "missing_canonical_field"
            elif code in {"invalid_text", "invalid_date"}:
                code = f"invalid_{target}"
            errors.append(
                Issue(
                    stage="validation",
                    code=code,
                    message=error["msg"],
                    source_field=sources.get(target),
                    target_field=target,
                )
            )
        return None, tuple(errors)
