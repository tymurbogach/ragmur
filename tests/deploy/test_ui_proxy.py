"""Proxy de la pantalla: qué rutas deja pasar y con qué protección, leído del fichero."""

import re
from pathlib import Path

CONF = Path(__file__).resolve().parents[2] / "deploy" / "ui" / "nginx.conf"
GUARD = "if ($from_ui = 0) { return 403; }"
KEY = "include /etc/nginx/ui_key.conf;"


def _locations() -> dict[str, str]:
    text = CONF.read_text(encoding="utf-8")
    blocks = re.finditer(r"^ {8}location (.+?) \{\n(.*?)^ {8}\}", text, re.M | re.S)
    return {match.group(1): match.group(2) for match in blocks}


def test_only_the_expected_api_routes_pass() -> None:
    api = {path for path in _locations() if "/v1/" in path}
    assert api == {
        "= /v1/documents",
        '~ "^/v1/documents/[0-9a-f-]{36}$"',
        "= /v1/search",
        "= /v1/answer",
    }


def test_every_api_route_requires_the_ui_header_before_the_key() -> None:
    for path, body in _locations().items():
        if "/v1/" in path:
            assert GUARD in body and KEY in body, path
            assert body.index(GUARD) < body.index(KEY), path


def test_search_accepts_only_post_and_goes_to_core() -> None:
    body = _locations()["= /v1/search"]
    assert "if ($request_method != POST) { return 405; }" in body
    assert "set $core http://api:8000;" in body
    assert "proxy_pass $core;" in body
