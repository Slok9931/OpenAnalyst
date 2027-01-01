import pytest

from app.data.csv_loader import CsvLoadError, load_csv


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_load_csv_sniffs_common_delimiters(tmp_path, delimiter: str) -> None:
    path = tmp_path / "delimited.csv"
    path.write_text(f"name{delimiter}value\nalpha{delimiter}1\nbeta{delimiter}2\n")

    table = load_csv(path)

    assert table.delimiter == delimiter
    assert table.has_header is True
    assert list(table.iter_rows()) == [
        {"name": "alpha", "value": "1"},
        {"name": "beta", "value": "2"},
    ]


def test_load_csv_uses_explicit_delimiter(tmp_path) -> None:
    path = tmp_path / "single-column.tsv"
    path.write_text("place\nParis, France\nRome, Italy\n")

    table = load_csv(path, delimiter="\t")

    assert table.delimiter == "\t"
    assert table.columns == ("place",)
    assert list(table.iter_rows()) == [{"place": "Paris, France"}, {"place": "Rome, Italy"}]


@pytest.mark.parametrize(
    ("encoding", "text", "expected_city"),
    [
        ("utf-8-sig", "city,name\nMünchen,André\n", "München"),
        ("cp1252", "city,name\nMünchen,André\n", "München"),
        ("utf-16", "city,name\n東京,Analyst\n", "東京"),
        ("utf-16-le", "city,name\nTokyo,Analyst\n", "Tokyo"),
        ("cp1251", "city,name\nМосква,Аналитик\n", "Москва"),
        ("cp1256", "city,name\nالقاهرة,محلل\n", "القاهرة"),
    ],
)
def test_detects_common_legacy_and_unicode_encodings(
    tmp_path, encoding: str, text: str, expected_city: str
) -> None:
    path = tmp_path / "encoded.csv"
    path.write_bytes(text.encode(encoding))

    table = load_csv(path)

    assert table.has_header is True
    assert next(iter(table.iter_rows()))["city"] == expected_city


def test_detects_headerless_data_and_generates_column_names(tmp_path) -> None:
    path = tmp_path / "no-header.csv"
    path.write_text("1,2\n3,4\n")

    table = load_csv(path)

    assert table.has_header is False
    assert table.columns == ("column_1", "column_2")
    assert list(table.iter_rows()) == [
        {"column_1": "1", "column_2": "2"},
        {"column_1": "3", "column_2": "4"},
    ]


def test_normalizes_blank_duplicate_headers_and_pads_short_rows(tmp_path) -> None:
    path = tmp_path / "messy.csv"
    path.write_text(",name,name\n1,Alice,Smith\n2,Bob\n")

    table = load_csv(path)

    assert table.columns == ("column_1", "name", "name_2")
    assert list(table.iter_rows())[-1] == {"column_1": "2", "name": "Bob", "name_2": ""}


def test_extra_fields_raise_clear_parse_error_when_iterating(tmp_path) -> None:
    path = tmp_path / "extra-fields.csv"
    path.write_text("id,name\n1,Alice\n2,Bob,extra\n")

    table = load_csv(path)

    with pytest.raises(CsvLoadError, match="more fields"):
        list(table.iter_rows())


def test_empty_csv_is_rejected(tmp_path) -> None:
    path = tmp_path / "empty.csv"
    path.write_text("")

    with pytest.raises(CsvLoadError, match="empty"):
        load_csv(path)


def test_quoted_newlines_are_preserved(tmp_path) -> None:
    path = tmp_path / "multiline.csv"
    path.write_text('id,comment\n1,"first line\nsecond line"\n')

    table = load_csv(path)

    assert list(table.iter_rows()) == [{"id": "1", "comment": "first line\nsecond line"}]
