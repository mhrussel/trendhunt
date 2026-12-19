"""Page fetching through Obscura (default), Playwright's Chromium, or plain HTTP.

Obscura exposes a Chrome DevTools Protocol (CDP) endpoint, so TrendHunt drives it with
Playwright's connect_over_cdp. Every fetch passes the robots.txt and rate-limit checks first.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .config import Settings
from .politeness import Politeness, RobotsBlocked

__all__ = ["BlockedAddress", "Fetcher", "PageResult", "RobotsBlocked"]

ALLOWED_SCHEMES = ("http://", "https://")


class BlockedAddress(Exception):
    """Raised for private, loopback or link-local addresses (protects cloud servers)."""


def _check_public(url: str) -> None:
    """Refuse addresses inside your own network, such as a cloud provider's metadata service."""
    if os.environ.get("TRENDHUNT_ALLOW_PRIVATE", "").lower() in ("1", "true", "yes"):
        return
    host = urlsplit(url).hostname or ""
    if not host:
        raise BlockedAddress("The address has no host name")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return  # unknown names fail later with a normal network error
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise BlockedAddress(f"{host} points to a private or internal address")


@dataclass
class PageResult:
    url: str
    final_url: str
    status: int
    html: str
    backend: str


class Fetcher:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.politeness = Politeness(
            user_agent=settings.user_agent,
            robots_agent=settings.robots_agent,
            respect_robots=settings.respect_robots,
            min_delay=settings.min_delay_seconds,
            timeout=min(settings.timeout_seconds, 20.0),
        )
        self._pw = None
        self._browser = None
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> "Fetcher":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            await self._pw.stop()
            self._pw = None

    async def _ensure_browser(self):
        async with self._lock:
            if self._browser is not None:
                return self._browser
            from playwright.async_api import async_playwright

            self._pw = await async_playwright().start()
            if self.settings.browser == "obscura":
                headers = {}
                if self.settings.obscura_cdp_token:
                    headers["Authorization"] = f"Bearer {self.settings.obscura_cdp_token}"
                self._browser = await self._pw.chromium.connect_over_cdp(
                    self.settings.obscura_cdp_url, headers=headers,
                    timeout=self.settings.timeout_seconds * 1000,
                )
            else:
                self._browser = await self._pw.chromium.launch(headless=True)
            return self._browser

    async def fetch(self, url: str, wait_until: str = "load", settle_ms: int = 1500) -> PageResult:
        if not url.startswith(ALLOWED_SCHEMES):
            raise ValueError("Only http and https addresses are supported")
        await asyncio.to_thread(_check_public, url)
        await self.politeness.check(url)
        await self.politeness.wait_turn(url)

        if self.settings.browser == "http":
            return await self._fetch_http(url)
        return await self._fetch_browser(url, wait_until, settle_ms)

    async def fetch_text(self, url: str) -> PageResult:
        """Plain HTTP fetch (feeds, JSON, robots-checked), whatever the browser backend."""
        if not url.startswith(ALLOWED_SCHEMES):
            raise ValueError("Only http and https addresses are supported")
        await asyncio.to_thread(_check_public, url)
        await self.politeness.check(url)
        await self.politeness.wait_turn(url)
        return await self._fetch_http(url)

    async def _fetch_http(self, url: str) -> PageResult:
        headers = {"User-Agent": self.settings.user_agent, "Accept-Language": "en-US,en;q=0.8,bn;q=0.6"}
        async with httpx.AsyncClient(timeout=self.settings.timeout_seconds, follow_redirects=True,
                                     headers=headers) as client:
            resp = await client.get(url)
        if not await self.politeness.allowed(str(resp.url)):
            raise RobotsBlocked(f"robots.txt does not allow {resp.url}")
        return PageResult(url, str(resp.url), resp.status_code, resp.text, "http")

    async def _fetch_browser(self, url: str, wait_until: str, settle_ms: int) -> PageResult:
        browser = await self._ensure_browser()
        own_context = True
        try:
            context = await browser.new_context(user_agent=self.settings.user_agent,
                                                locale="en-US")
        except Exception:
            # Some CDP servers do not support every context option; fall back to the default one.
            if browser.contexts:
                context, own_context = browser.contexts[0], False
            else:
                context = await browser.new_context()
        page = await context.new_page()
        try:
            resp = await page.goto(url, wait_until=wait_until, timeout=self.settings.timeout_seconds * 1000)
            if settle_ms:
                await page.wait_for_timeout(settle_ms)
            final_url = page.url
            if not await self.politeness.allowed(final_url):
                raise RobotsBlocked(f"robots.txt does not allow {final_url}")
            html = await page.content()
            status = resp.status if resp is not None else 0
            backend = self.settings.browser
            return PageResult(url, final_url, status, html, backend)
        finally:
            await page.close()
            if own_context:
                try:
                    await context.close()
                except Exception:
                    pass
