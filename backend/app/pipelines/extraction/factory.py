from app.models.data_source import SourceType

from .api_extractor import APIExtractor
from .base import Extractor
from .csv_extractor import CSVExtractor
from .errors import UnsupportedSourceTypeError
from .excel_extractor import ExcelExtractor
from .json_extractor import JSONExtractor
from .xml_extractor import XMLExtractor

_EXTRACTORS: dict[SourceType, type[Extractor]] = {
    SourceType.CSV: CSVExtractor,
    SourceType.EXCEL: ExcelExtractor,
    SourceType.JSON: JSONExtractor,
    SourceType.XML: XMLExtractor,
    SourceType.REST_API: APIExtractor,
}


def get_extractor(source_type: SourceType | str, **options) -> Extractor:
    """Select by the same case-sensitive source type used by DataSource."""
    try:
        extractor = _EXTRACTORS[SourceType(source_type)]
    except (KeyError, ValueError):
        raise UnsupportedSourceTypeError("Unsupported extraction source type") from None
    return extractor(**options)
