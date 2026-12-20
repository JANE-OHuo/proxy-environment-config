"""Strict loopback transport used by the relay, desktop backend and monitor."""
from contextlib import closing
import http.client
import json
import re


def endpoint(path):
    text = path.read_text(encoding="utf-8-sig")
    port = re.search(r"""^external-controller:\s*['"]?127\.0\.0\.1:(\d{1,5})(?=['"\s#]|$)""", text, re.M)
    secret = re.search(r"""^secret:[ \t]*['"]?([A-Za-z0-9_.~+/=\-]+)""", text, re.M)
    if not port:
        raise ValueError("A loopback IPv4 controller is required")
    if not 0 < int(port[1]) <= 65535:
        raise ValueError("Invalid controller port")
    return int(port[1]), secret[1] if secret else ""


def request(port, secret, path, method="GET", body=None, timeout=0.8, limit=256 * 1024):
    headers = {"Authorization": "Bearer " + secret} if secret else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)) as conn:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        if response.status == 204 and method != "GET":
            return None
        if response.status != 200:
            raise OSError(f"Local controller returned HTTP {response.status}")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Controller response too large")
        return json.loads(raw) if raw else {}
