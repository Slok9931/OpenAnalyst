from html.parser import HTMLParser

from fastapi.testclient import TestClient

from app.exports.report import MAX_ROWS, Section, Table, conversation_sections, to_html
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload
from tests.test_dashboards import create, pin
from tests.test_exports import REPLY, sample_steps

__all__ = ["fake"]


class Tags(HTMLParser):
    """Collects the tags and checks that they are nested properly."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.seen: list[str] = []
        self.open: list[str] = []
        self.attributes: list[str] = []
        self.feed(html)
        assert self.open == []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.seen.append(tag)
        self.attributes += [name for name, _ in attrs]
        if tag not in {"meta"}:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.seen.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag


def test_a_conversation_report_has_answers_charts_tables_and_code() -> None:
    html = to_html("Sales", conversation_sections(sample_steps()))
    tags = Tags(html)
    assert tags.seen.count("section") == 3
    assert tags.seen.count("svg") == 1 and tags.seen.count("table") == 2
    for text in ("South has 30.", "The model gave up", "SUM(", "show_text("):
        assert text in html


def test_nothing_from_the_data_becomes_markup() -> None:
    bad = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
    option = {
        "yAxis": {"type": "category", "data": [bad]},
        "xAxis": {"type": "value", "name": bad},
        "series": [{"type": "bar", "data": [1]}],
    }
    section = Section(
        title=bad,
        texts=[bad],
        notes=[bad],
        kpi=bad,
        code=bad,
        charts=[option, {"title": bad}],
        tables=[Table(columns=[bad], rows=[[bad], [None]])],
    )
    tags = Tags(to_html(bad, [section]))
    assert not {"script", "img"} & set(tags.seen)
    assert "onerror" not in tags.attributes and "src" not in tags.attributes


def test_numbers_are_shown_without_float_noise() -> None:
    table = Table(columns=["n"], rows=[[11002.949999999999], [0.1 + 0.2], [1234567], [None]])
    html = to_html("T", [Section(title="T", tables=[table])])
    for cell in ("11002.95", "0.3", "1234567", ""):
        assert f"<td>{cell}</td>" in html


def test_answers_keep_bold_text_and_lists() -> None:
    section = Section(title="t", texts=["**North** <b>leads</b>\n\n- 2 ** 3\n- **5**"])
    html = to_html("t", [section])

    assert '<p class="text" dir="auto"><strong>North</strong> &lt;b&gt;leads&lt;/b&gt;</p>' in html
    assert '<ul dir="auto"><li>2 ** 3</li><li><strong>5</strong></li></ul>' in html


def test_long_tables_say_that_they_are_cut() -> None:
    rows = [[f"row{number}"] for number in range(MAX_ROWS + 1)]
    html = to_html("T", [Section(title="T", tables=[Table(columns=["a"], rows=rows)])])
    assert f"First {MAX_ROWS} rows" in html and f"row{MAX_ROWS}<" not in html


def test_exports_a_dashboard_and_a_conversation(client: TestClient, fake: FakeClient) -> None:
    owner, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    dataset = upload(client, owner)
    url = create(client, owner)
    pin(client, owner, url, dataset, note="South leads.")
    pin(client, owner, url, dataset, title="Rows", sql="SELECT COUNT(*) FROM dataset")
    fake.replies = [REPLY, "South has 30."]
    conversation = ask(client, owner, dataset)[0][1]["id"]

    board = client.get(f"{url}/export", headers=owner)
    chat_url = f"/api/v1/conversations/{conversation}/export?format=html"
    chat = client.get(chat_url, headers=owner)

    assert "Sales.html" in board.headers["content-disposition"]
    assert "South leads." in board.text and "<svg" in board.text
    assert '<p class="kpi">3</p>' in board.text
    assert "South has 30." in chat.text and "<svg" in chat.text
    assert client.get(f"{url}/export", headers=other).status_code == 404
    assert client.get(chat_url, headers=other).status_code == 404
    assert SQL.split()[0] in board.text
