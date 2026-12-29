"""Polite HTTP client for public job sources: size limits, robots.txt, pacing, and no access to private networks."""
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "JobDiscoveryBot/1.0"
MAX_BYTES = 40 * 1024 * 1024
MAX_SECONDS = 120
PAGE_DELAY = 1.0


class FetchError(Exception):
    """The message is safe to show to the user."""


def _public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value.split("%")[0])
    return ip.is_global and not ip.is_multicast


def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise FetchError("Only public http and https addresses are supported")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or 443)}
    except (OSError, ValueError, UnicodeError):
        raise FetchError(f"Could not find {parts.hostname}")
    if not addresses or not all(_public_ip(a) for a in addresses):
        raise FetchError("Addresses on a private network are not allowed")


class Fetcher:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        # trust_env is off so a proxy cannot bypass the private-network check.
        self._client = httpx.Client(transport=transport, timeout=30, trust_env=False,
                                    headers={"User-Agent": USER_AGENT})
        self._robots: dict[str, RobotFileParser] = {}
        self._last_page: dict[str, float] = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._client.close()

    def _get(self, url: str) -> tuple[int, bytes, str]:
        started = time.monotonic()
        try:
            for _ in range(5):
                check_url(url)
                with self._client.stream("GET", url) as response:
                    stream = response.extensions.get("network_stream")
                    peer = stream.get_extra_info("server_addr") if stream else None
                    if peer and not _public_ip(peer[0]):  # DNS changed between the check and the connection
                        raise FetchError("Addresses on a private network are not allowed")
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FetchError("The response was too large")
                        if time.monotonic() - started > MAX_SECONDS:
                            raise FetchError("The site took too long to respond")
                    return response.status_code, bytes(body), url
        except httpx.TimeoutException:
            raise FetchError("The site took too long to respond")
        except (httpx.HTTPError, httpx.InvalidURL):
            raise FetchError("Could not connect to the site")
        raise FetchError("Too many redirects")

    def get(self, url: str) -> bytes:
        return self._ok(*self._get(url))[0]

    @staticmethod
    def _ok(status: int, body: bytes, url: str) -> tuple[bytes, str]:
        if status == 404:
            raise FetchError("Not found. Check the address.")
        if status == 429:
            raise FetchError("The site asked us to slow down. It will be tried again later.")
        if status in (401, 403):
            raise FetchError("The site does not allow automated access")
        if status != 200:
            raise FetchError(f"The site returned an error ({status})")
        return body, url

    def get_page(self, url: str) -> tuple[str, str]:
        """An HTML page and its final address, only if robots.txt allows it."""
        host = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        if host not in self._robots:
            rules = RobotFileParser()
            status, body, _ = self._get(f"{host}/robots.txt")
            if status == 200:
                rules.parse(body.decode("utf-8", "replace").splitlines())
            elif 400 <= status < 500 and status not in (401, 403, 429):
                rules.parse([])  # no rules published
            else:
                rules.disallow_all = True
            self._robots[host] = rules
        rules = self._robots[host]
        if not rules.can_fetch(USER_AGENT, url):
            raise FetchError("The site does not allow automated access to this page")
        delay = min(float(rules.crawl_delay(USER_AGENT) or 0), 10) or PAGE_DELAY
        time.sleep(max(0.0, self._last_page.get(host, 0) + delay - time.monotonic()))
        try:
            body, final = self._ok(*self._get(url))
        finally:
            self._last_page[host] = time.monotonic()
        return body.decode("utf-8", "replace"), final
