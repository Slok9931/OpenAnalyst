"""Download a Google Sheet that anyone with the link can view, as CSV.

No Google account is involved. Only Google's own hosts are contacted, also after a redirect.
"""

import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpx

from app.connectors.errors import ConnectorError, SourceTooLargeError

TIMEOUT_SECONDS = 60.0
MAX_REDIRECTS = 5
_PATH = re.compile(r"^/spreadsheets/(?:u/\d+/)?d/(e/)?([A-Za-z0-9_-]{10,200})(?:/|$)")
_NOT_SHARED = (
    "Google did not let us read this sheet. In Google Sheets choose Share, then "
    '"Anyone with the link" as Viewer'
)


def export_url(link: str) -> str:
    """The CSV address of a sheet, from the address in the browser's address bar."""
    parts = urlsplit(link.strip())
    found = _PATH.match(parts.path)
    if parts.scheme != "https" or parts.netloc != "docs.google.com" or not found:
        raise ConnectorError("Paste the full link of a Google Sheet")
    ids = parse_qs(parts.fragment).get("gid") or parse_qs(parts.query).get("gid") or ["0"]
    gid = ids[0] if ids[0].isdigit() else "0"
    published, key = found.groups()
    if published:
        return (
            f"https://docs.google.com/spreadsheets/d/e/{key}/pub?output=csv&single=true&gid={gid}"
        )
    return f"https://docs.google.com/spreadsheets/d/{key}/export?format=csv&gid={gid}"


def _is_google(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.netloc
    return parts.scheme == "https" and (
        host == "docs.google.com" or host.endswith(".googleusercontent.com")
    )


def _title(header: str) -> str | None:
    """Google names the file "Workbook - Sheet.csv"."""
    encoded = re.search(r"filename\*=UTF-8''([^;]+)", header)
    return unquote(encoded.group(1)).removesuffix(".csv").strip() or None if encoded else None


def download_sheet(
    link: str,
    destination: Path,
    max_bytes: int,
    transport: httpx.BaseTransport | None = None,
) -> tuple[int, str | None]:
    """Save the sheet as CSV. Returns its size, and its title if Google gave one."""
    url = export_url(link)
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            for _ in range(MAX_REDIRECTS):
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        if not _is_google(url):  # A private sheet leads to the sign-in page.
                            raise ConnectorError(_NOT_SHARED)
                        continue
                    if response.status_code in {401, 403}:
                        raise ConnectorError(_NOT_SHARED)
                    if response.status_code in {400, 404, 410}:
                        raise ConnectorError("Google cannot find this sheet. Check the link")
                    if response.status_code != 200:
                        raise ConnectorError("Google could not send the sheet. Try again shortly")
                    if not response.headers.get("content-type", "").startswith("text/csv"):
                        raise ConnectorError(_NOT_SHARED)
                    size = 0
                    with destination.open("wb") as output:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > max_bytes:
                                raise SourceTooLargeError(
                                    f"The sheet is larger than {max_bytes // 1024**2} MB"
                                )
                            output.write(chunk)
                    if size == 0:
                        raise ConnectorError("The sheet is empty")
                    return size, _title(response.headers.get("content-disposition", ""))
    except httpx.HTTPError:
        raise ConnectorError("Could not reach Google. Check your connection") from None
    raise ConnectorError(_NOT_SHARED)
