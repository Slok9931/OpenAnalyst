import re
from urllib.parse import quote


def safe_stem(name: str) -> str:
    """A file name without its extension, from any title."""
    clean = " ".join(re.sub(r'[\x00-\x1f\x7f"\\/:*?<>|]+', " ", name).split())
    return clean[:80].strip(". ") or "export"


def attachment(name: str, extension: str) -> dict[str, str]:
    """A Content-Disposition header that is safe for any title."""
    stem = safe_stem(name)
    plain = stem.encode("ascii", "ignore").decode().strip() or "export"
    return {
        "Content-Disposition": f'attachment; filename="{plain}.{extension}"; '
        f"filename*=UTF-8''{quote(f'{stem}.{extension}', safe='')}",
        "X-Content-Type-Options": "nosniff",
    }
