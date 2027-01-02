"""Source failures. Messages are fixed by the extractor, never copied from the source."""


class ExtractionError(Exception):
    code = "extraction_error"


class UnsupportedSourceTypeError(ExtractionError):
    code = "unsupported_source_type"


class SourceReadError(ExtractionError):
    code = "source_read_error"


class InvalidSourceFormatError(ExtractionError):
    code = "invalid_source_format"


class InvalidSourceStructureError(ExtractionError):
    code = "invalid_source_structure"


class ExtractionLimitError(ExtractionError):
    code = "extraction_limit"


class ExternalAPIError(ExtractionError):
    code = "external_api_error"

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ExternalAPITimeoutError(ExternalAPIError):
    code = "external_api_timeout"


class ExternalAPIAuthenticationError(ExternalAPIError):
    code = "external_api_authentication"


class ExternalAPIRateLimitError(ExternalAPIError):
    code = "external_api_rate_limit"
