"""Content versions and HTTP cache policy for bundled frontend assets."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import parse_qs

from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles


ASSET_REFERENCE = re.compile(r'((?:src|href)=")(/[A-Za-z0-9._/-]+\.(?:js|css))(?:\?v=[^"]*)?(")')


def asset_version(content: bytes) -> str:
    return sha256(content).hexdigest()[:12]


def versioned_index(html: str, static_dir: Path) -> str:
    def replace(match: re.Match[str]) -> str:
        asset_path = static_dir / match.group(2).lstrip("/")
        return f"{match.group(1)}{match.group(2)}?v={asset_version(asset_path.read_bytes())}{match.group(3)}"

    return ASSET_REFERENCE.sub(replace, html)


class VersionedStaticFiles(StaticFiles):
    """Revalidate the entry page; cache assets only under their content URL."""

    async def get_response(self, path: str, scope: dict):
        response = await super().get_response(path, scope)
        if response.status_code != 200:
            return response

        static_dir = Path(self.directory)
        if path in {"", ".", "index.html"}:
            html = versioned_index((static_dir / "index.html").read_text(encoding="utf-8"), static_dir)
            response = HTMLResponse(html if scope["method"] != "HEAD" else "")
            response.headers["Cache-Control"] = "no-store, max-age=0"
            return response

        version = parse_qs(scope.get("query_string", b"").decode("ascii", "ignore")).get("v", [""])[0]
        asset_path, stat_result = self.lookup_path(path)
        if version and stat_result and Path(asset_path).suffix in {".js", ".css"}:
            if version == asset_version(Path(asset_path).read_bytes()):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return response
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response
