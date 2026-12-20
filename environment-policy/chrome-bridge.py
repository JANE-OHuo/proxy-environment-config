"""Local Chrome proxy. Every outbound socket connects to the local mihomo core."""
import argparse
from base64 import b64encode
import core_http
import http.client
import ipaddress
import json
from pathlib import Path
import os
import re
import select
import socket
import socketserver
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.parse import urlsplit

LOOPBACK = "127.0.0.1"
MODE_NAMES = {"rule", "global", "direct"}
MAX_HEADER = 32 * 1024
MAX_THREADS = 80


class Controller:
    def __init__(self, config_path):
        self.config_path = Path(config_path)

    def get(self, path):
        return self.request(path)

    def request(self, path, method="GET", body=None):
        port, secret = core_http.endpoint(self.config_path)
        timeout = 12 if method != "GET" else 8 if "/delay?" in path else 0.8
        return core_http.request(port, secret, path, method, body, timeout)

    def mode(self):
        value = self.get("/configs").get("mode", "")
        if not isinstance(value, str) or value not in MODE_NAMES:
            raise ValueError("Unknown native mode")
        return value

    def ready(self, marker):
        rules = self.get("/rules")["rules"]
        return self.marker_active(rules, marker)

    @staticmethod
    def marker_active(rules, marker):
        return bool(rules) and rules[0].get("payload") == marker and rules[0].get("proxy") == "REJECT"

    def routes(self, marker):
        rules = self.get("/rules")["rules"]
        if not self.marker_active(rules, marker):
            raise OSError("The expected rules are inactive")
        kinds = {"Domain": "DOMAIN", "DomainSuffix": "DOMAIN-SUFFIX", "IPCIDR": "IP-CIDR", "IPCIDR6": "IP-CIDR6"}
        return [(kinds[rule["type"]], rule["payload"]) for rule in rules if
                rule.get("proxy") == "DIRECT" and rule.get("type") in kinds and isinstance(rule.get("payload"), str)]


def domain_match(host, suffix):
    return host == suffix or host.endswith("." + suffix)


def whitelisted(host, allow, ai):
    if any(domain_match(host, domain) for domain in ai):
        return False
    for kind, target in allow:
        if kind == "DOMAIN" and host == target:
            return True
        if kind == "DOMAIN-SUFFIX" and domain_match(host, target):
            return True
        if kind in {"IP-CIDR", "IP-CIDR6"}:
            try:
                interface = ipaddress.ip_interface(target)
                if interface.network.prefixlen == interface.max_prefixlen and ipaddress.ip_address(host) == interface.ip:
                    return True
            except ValueError:
                continue
    return False


def read_request(sock):
    data = bytearray()
    while len(data) <= MAX_HEADER:
        packet = sock.recv(8192)
        if not packet:
            raise EOFError
        data.extend(packet)
        if b"\r\n\r\n" in data:
            break
    header, sep, tail = bytes(data).partition(b"\r\n\r\n")
    if not sep or len(header) > MAX_HEADER:
        raise ValueError("Invalid proxy headers")
    first, *headers = header.split(b"\r\n")
    method, target, version = first.decode("ascii").split(" ")
    if not re.fullmatch(r"[A-Z]+", method) or version not in {"HTTP/1.0", "HTTP/1.1"}:
        raise ValueError("Invalid proxy request")
    connect = method == "CONNECT"
    uri = urlsplit("//" + target if connect else target)
    if uri.username or uri.password or uri.fragment or not uri.hostname:
        raise ValueError("Invalid proxy target")
    if connect and (uri.path or uri.query or not uri.port):
        raise ValueError("Invalid CONNECT authority")
    if not connect and uri.scheme != "http":
        raise ValueError("An absolute HTTP proxy target is required")

    rewritten = []
    can_direct = connect or method in {"GET", "HEAD"}
    host_count = 0
    for line in headers:
        key, value = line.split(b":", 1)
        key = key.lower()
        if not re.fullmatch(rb"[a-z0-9!#$%&'*+.^_`|~-]+", key) or b"\r" in value or b"\n" in value:
            raise ValueError("Invalid proxy header")
        if key in {b"proxy-authorization", b"proxy-connection", b"connection"}:
            continue
        if key == b"host":
            host_count += 1
            if not connect:
                host = urlsplit("//" + value.strip().decode("ascii"))
                if (host.hostname, host.port or 80) != (uri.hostname, uri.port or 80):
                    can_direct = False
        if not connect and (key == b"transfer-encoding" or (key == b"content-length" and value.strip() != b"0")):
            can_direct = False
        rewritten.append(line)
    if not connect and (host_count != 1 or tail):
        can_direct = False
    return first, rewritten, tail, uri.hostname.rstrip(".").lower(), connect, can_direct


class Bridge(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, policy, controller):
        from threading import BoundedSemaphore, Lock

        self.policy = policy
        self.controller = controller
        self.slots = BoundedSemaphore(MAX_THREADS)
        self.direct_lock = Lock()
        self.direct_state = (0.0, False, [])
        ports = [policy[key] for key in ("relay", "protected", "direct")]
        if len(set(ports)) != 3 or any(type(port) is not int or not 1024 <= port <= 65535 for port in ports):
            raise ValueError("Invalid local port assignment")
        user = policy["credentials"]
        token = (user["username"] + ":" + user["password"]).encode("ascii")
        self.auth = b"Proxy-Authorization: Basic " + b64encode(token)
        super().__init__((LOOPBACK, policy["relay"]), Handler)

    def direct_allowed(self, host, live=False):
        with self.direct_lock:
            expires, rule_mode, routes = self.direct_state
            if live or monotonic() >= expires:
                rule_mode = self.controller.mode() == "rule"
                routes = self.controller.routes(self.policy["marker"]) if rule_mode else []
                self.direct_state = (monotonic() + 0.15, rule_mode, routes)
        return rule_mode and whitelisted(host, routes, self.policy["ai"])

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # Requests may contain sensitive URLs or session traffic.
        return


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(4)
        status = b"503 Service Unavailable"
        try:
            first, headers, tail, host, connect, can_direct = read_request(client)
            policy = self.server.policy
            controller = self.server.controller
            routes = controller.routes(policy["marker"])
            direct = can_direct and whitelisted(host, routes, policy["ai"]) and controller.mode() == "rule"
            port = policy["direct"] if direct else policy["protected"]
            with socket.create_connection((LOOPBACK, port), timeout=3) as upstream:
                if direct and not self.server.direct_allowed(host, live=True):
                    raise OSError("The routing policy changed while connecting")
                headers.append(self.server.auth)
                if not connect:
                    headers.append(b"Connection: close")
                upstream.sendall(b"\r\n".join([first, *headers]) + b"\r\n\r\n" + tail)
                status = None
                self.transfer(client, upstream, host, direct, connect)
        except EOFError:
            return
        except (OSError, ValueError, KeyError, UnicodeError, TypeError, http.client.HTTPException):
            if status:
                try:
                    client.sendall(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                except OSError:
                    pass

    def transfer(self, client, upstream, host, direct, connect):
        sockets = [upstream] if direct and not connect else [upstream, client]
        next_check = 0.0
        last_activity = monotonic()
        while monotonic() - last_activity < 900:
            if direct and monotonic() >= next_check:
                if not self.server.direct_allowed(host):
                    return
                next_check = monotonic() + 0.25
            ready, _, _ = select.select(sockets, [], [], 0.25 if direct else 15)
            for source in ready:
                packet = source.recv(16 * 1024)
                if not packet:
                    return
                target = client if source == upstream else upstream
                target.sendall(packet)
                last_activity = monotonic()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", type=Path)
    parser.add_argument("controller_config", type=Path)
    parser.add_argument("--skip-recovery", action="store_true")
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text(encoding="utf-8"))
    if not args.skip_recovery and args.controller_config.parent.name == "io.github.clash-verge-rev.clash-verge-rev":
        recover_managed_extension(args.controller_config.parent, args.policy.parent, policy["marker"])
    with Bridge(policy, Controller(args.controller_config)) as bridge:
        bridge.serve_forever()


def recover_managed_extension(app, bundle, marker):
    path = app / "profiles" / "Script.js"
    candidate = bundle / "Script.js"
    if not path.parent.is_dir() or not candidate.is_file():
        return False
    current = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    source = candidate.read_text(encoding="utf-8")
    if current == source:
        return False
    without_comments = re.sub(r"(?m)^\s*//[^\n]*", "", current).strip()
    if without_comments and not re.fullmatch(
        r"function\s+main\s*\(\s*config\s*(?:,\s*profileName\s*)?\)\s*\{\s*return\s+config\s*;?\s*\}\s*;?",
        without_comments,
    ):
        return False
    if not re.fullmatch(r"environment-stock-[0-9a-f]{20}\.invalid", marker) or marker not in source:
        return False
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        file.write(source.encode())
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)
    return True


if __name__ == "__main__":
    main()
