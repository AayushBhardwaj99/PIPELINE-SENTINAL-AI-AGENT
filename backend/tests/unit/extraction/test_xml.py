import pytest

from app.pipelines.extraction import ExtractionLimits, get_extractor
from app.pipelines.extraction.errors import (
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)


def test_named_records_ns_and_empty_elements(source_file):
    xml = (
        '<r xmlns:x="urn:billing"><x:bill><x:amt> 0.0050 </x:amt><amt/>'
        "<note>F &amp; B</note></x:bill></r>"
    )
    result = get_extractor("XML", record_element="{urn:billing}bill").extract(source_file(xml))
    assert result.metadata["root"] == "r"
    assert result.records[0].raw_data == {
        "{urn:billing}amt": " 0.0050 ",
        "amt": "",
        "note": "F & B",
    }


def test_empty_root_and_depth_limit(source_file, samples):
    extractor = get_extractor("XML", limits=ExtractionLimits(max_depth=2))
    assert extractor.extract(source_file("<invoices/>")).record_count == 0
    with pytest.raises(ExtractionLimitError):
        extractor.extract(samples / "invoices.xml")


@pytest.mark.parametrize(
    "content",
    [
        "<invoice><a/><a/></invoice>",
        "<bill><amt/></bill>",
        "<invoice/>",
        '<invoice id="1"><amt/></invoice>',
        "<invoice><a><b/></a></invoice>",
        "<invoice>abc<amt/></invoice>",
        "<invoice><amt/>text</invoice>",
        "<invoice><amt/></invoice>abc",
        "<?custom something?>",
    ],
)
def test_reject_ambiguous_or_unsupported_structures(source_file, content):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("XML").extract(source_file(f"<r>{content}</r>"))


def test_no_xpath(samples):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("XML", record_element=".//invoice").extract(samples / "invoices.xml")


def test_invalid_xml(samples):
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("XML").extract(samples / "invalid.xml")


@pytest.mark.parametrize(
    "declaration",
    [
        "<!DOCTYPE r>",
        '<!DOCTYPE r [<!ENTITY test "internal">]>',
        '<!DOCTYPE r [<!ENTITY test SYSTEM "https://forbidden.test/data">]>',
    ],
)
def test_reject_dtd_even_before_entity_expansion(source_file, declaration):
    content = "&test;" if "ENTITY" in declaration else "plain"
    source = source_file(f"{declaration}<r><invoice><v>{content}</v></invoice></r>")
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("XML").extract(source)
