"""Outbound HTTP with runtime SSRF protection (A1-6, A3-11).

Every call: re-parse the URL, resolve DNS, refuse any non-public address, then connect to
the vetted IP (so a DNS answer cannot change between check and connect), with no redirects
and a 1 MB response cap. The only exception is the exact demo receiver URL from settings."""
import asyncio
import ipaddress
import json
import socket
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from ..core.config import get_settings

MAX_RESPONSE = 1024 * 1024
_EXTRA_BLOCKED = [ipaddress.ip_network(n) for n in ("100.64.0.0/10", "192.0.0.0/24", "198.18.0.0/15", "169.254.0.0/16",
                                                   "fd00::/8", "fe80::/10", "::ffff:0:0/96", "64:ff9b::/96")]


class BlockedDestination(Exception):
    code = "ssrf_blocked"


def _ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return _ip_allowed(ip.ipv4_mapped)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_private:
        return False
    return not any(ip in n for n in _EXTRA_BLOCKED)


def is_allowlisted(url: str) -> bool:
    """Exact match on scheme, host, port and path prefix of DEMO_RECEIVER_URL."""
    allowed = urlsplit(get_settings().demo_receiver_url)
    u = urlsplit(url)
    return (u.scheme, u.hostname, u.port) == (allowed.scheme, allowed.hostname, allowed.port) and \
        (u.path == allowed.path or u.path.startswith(allowed.path.rstrip("/") + "/")) and not u.username and not u.password


async def resolve_public(host: str, port: int) -> str:
    try:
        literal = ipaddress.ip_address(host)
        if not _ip_allowed(literal):
            raise BlockedDestination(f"destination {host} is not a public address")
        return str(literal)
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ConnectionError(f"cannot resolve {host}: {e}") from e
    addrs = {info[4][0] for info in infos}
    for a in addrs:
        if not _ip_allowed(ipaddress.ip_address(a)):
            raise BlockedDestination(f"{host} resolves to a non-public address ({a})")
    return sorted(addrs)[0]


async def send(method: str, url: str, headers: dict, body: Any, timeout: float) -> dict:
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise BlockedDestination("only http and https URLs are allowed")
    if u.username or u.password:
        raise BlockedDestination("credentials in the URL are not allowed")
    content: bytes | None = None
    hdrs = {str(k): str(v) for k, v in headers.items()}
    if body is not None and method != "GET":
        if isinstance(body, (dict, list, int, float, bool)):
            content = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
        else:
            content = str(body).encode()
            hdrs.setdefault("Content-Type", "text/plain")

    port = u.port or (443 if u.scheme == "https" else 80)
    extensions: dict = {}
    target = url
    if not is_allowlisted(url):
        ip = await resolve_public(u.hostname, port)
        netloc = f"[{ip}]" if ":" in ip else ip
        target = urlunsplit((u.scheme, f"{netloc}:{port}", u.path or "/", u.query, ""))
        hdrs["Host"] = u.hostname if u.port is None else f"{u.hostname}:{u.port}"
        if u.scheme == "https":
            extensions["sni_hostname"] = u.hostname  # TLS still verifies the real hostname

    async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as client:
        req = client.build_request(method, target, headers=hdrs, content=content, extensions=extensions)
        resp = await client.send(req, stream=True)
        try:
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE:
                    raise ValueError("response larger than 1 MB")
                chunks.append(chunk)
        finally:
            await resp.aclose()
    raw = b"".join(chunks)
    try:
        parsed: Any = json.loads(raw) if raw else None
    except ValueError:
        parsed = raw.decode(errors="replace")
    return {"status_code": resp.status_code, "body": parsed}
