import pytest
import requests

import scrape_listing

PAGE = """<table><tbody>
<tr><td>1</td><td>Crime Statistics, July-2025</td><td>PHQ</td><td>2025-07-10</td>
<td><a href="/files/july.pdf">pdf</a></td></tr>
<tr><td>2</td><td>No pdf row</td><td>PHQ</td><td>2025-07-01</td><td>-</td></tr>
</tbody></table>"""


class _Resp:
    def __init__(self, text="", fail=False):
        self.text, self._fail = text, fail

    def raise_for_status(self):
        if self._fail:
            raise requests.exceptions.HTTPError("503")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(scrape_listing.time, "sleep", lambda s: None)


def test_parses_rows_and_skips_rows_without_pdf(monkeypatch):
    monkeypatch.setattr(scrape_listing.requests, "get", lambda *a, **k: _Resp(PAGE))
    records = scrape_listing.fetch_listing_page(1)
    assert len(records) == 1
    assert (records[0]["month"], records[0]["year"]) == ("July", 2025)


def test_empty_page_returns_empty_list(monkeypatch):
    monkeypatch.setattr(scrape_listing.requests, "get", lambda *a, **k: _Resp("<p>none</p>"))
    assert scrape_listing.fetch_listing_page(9) == []


def test_recovers_after_transient_errors(monkeypatch):
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] < 3:
            raise requests.exceptions.ConnectionError("refused")
        return _Resp(PAGE)

    monkeypatch.setattr(scrape_listing.requests, "get", flaky)
    assert len(scrape_listing.fetch_listing_page(1)) == 1
    assert calls["n"] == 3


def test_raises_after_exhausting_attempts(monkeypatch):
    def down(*a, **k):
        raise requests.exceptions.ConnectionError("refused")

    monkeypatch.setattr(scrape_listing.requests, "get", down)
    with pytest.raises(requests.exceptions.ConnectionError):
        scrape_listing.fetch_listing_page(1)
