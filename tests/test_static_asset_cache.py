"""Cache policy for the packaged WebView entry point and content assets."""

from hashlib import sha256
import re

from fastapi.testclient import TestClient

from petrol_station_app.app import app


def test_index_revalidates_and_versioned_assets_are_immutable():
    client = TestClient(app)
    index = client.get("/")
    assert index.status_code == 200
    assert index.headers["cache-control"] == "no-store, max-age=0"
    references = re.findall(r'(?:src|href)="(/[\w./-]+\.(?:js|css))\?v=([a-f0-9]{12})"', index.text)
    assets = re.findall(r'(?:src|href)="(/[\w./-]+\.(?:js|css))(?:\?[^"]*)?"', index.text)
    assert {'/app.js','/app.css','/styles.css'} <= set(assets)
    assert [path for path, _ in references] == assets

    for path, version in references:
        response = client.get(f"{path}?v={version}")
        assert response.status_code == 200
        assert version == sha256(response.content).hexdigest()[:12], path
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"

    stale = client.get(f"{references[0][0]}?v=outdated")
    assert stale.headers["cache-control"] == "no-cache, must-revalidate"
    unversioned = client.get(references[0][0])
    assert unversioned.headers["cache-control"] == "no-cache, must-revalidate"
