import re
from dataclasses import dataclass
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.models.data_source import SourceType

from .base import Batch, FileExtractor
from .errors import ExtractionLimitError, InvalidSourceFormatError, InvalidSourceStructureError
from .models import JSONValue


def _check_container(element: Element) -> None:
    if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
        raise InvalidSourceStructureError("Mixed XML content is unsupported")


@dataclass(frozen=True, kw_only=True)
class XMLExtractor(FileExtractor):
    source_type = SourceType.XML
    record_element: str = "invoice"

    def _parse(self, data: bytes, batch: Batch) -> None:
        if not re.fullmatch(r"(?:\{[^{}]+\})?[A-Za-z_][\w.-]*", self.record_element):
            raise InvalidSourceStructureError("Expected one XML record element name")
        depth = 0
        try:
            events = ElementTree.iterparse(
                BytesIO(data),
                events=("start", "end", "pi"),
                forbid_dtd=True,
                forbid_entities=True,
                forbid_external=True,
            )
            for event, element in events:
                if event == "pi":
                    raise InvalidSourceStructureError("XML processing instructions are unsupported")
                if event == "start":
                    depth += 1
                    if depth > self.limits.max_depth:
                        raise ExtractionLimitError("XML nesting limit exceeded")
                    if element.attrib or depth > 3:
                        raise InvalidSourceStructureError(
                            "Expected flat XML fields without attributes"
                        )
                    if depth == 2 and element.tag != self.record_element:
                        raise InvalidSourceStructureError("Unexpected XML record element")
                    continue

                if depth == 1:
                    _check_container(element)
                    batch.metadata.update(root=element.tag, record_element=self.record_element)
                elif depth == 2:
                    _check_container(element)
                    if not len(element):
                        raise InvalidSourceStructureError("XML record has no fields")
                    record: dict[str, JSONValue] = {}
                    for field in element:
                        if field.tag in record:
                            raise InvalidSourceStructureError("Duplicate XML field")
                        record[field.tag] = field.text or ""
                    batch.add(record)
                    # Retain the record node and tail for the root's mixed-content check.
                    del element[:]
                depth -= 1
        except (DefusedXmlException, ParseError, LookupError, ValueError):
            raise InvalidSourceFormatError("Malformed or forbidden XML document") from None
