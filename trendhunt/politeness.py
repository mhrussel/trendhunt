"""robots.txt checks and per-site rate limiting.

TrendHunt reads robots.txt before every page it opens and waits between requests to the
same site. These checks run in front of every browser backend, Obscura included.
"""

from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx


class RobotsBlocked(Exception):
    """Raised when a site's robots.txt does not allow the page."""


class Politeness:
    def __init__(self, user_agent: str, robots_agent: str, respect_robots: bool = True,
                 min_delay: float = 3.0, timeout: float = 15.0):
        self.user_agent = user_agent
        self.robots_agent = robots_agent
        self.respect_robots = respect_robots
        self.min_delay = min_delay
        self.timeout = timeout
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last_hit: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def origin(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    async def _load_robots(self, origin: str) -> RobotFileParser | None:
        if origin in self._robots:
            return self._robots[origin]
        parser = RobotFileParser()
        robots_url = origin + "/robots.txt"
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True,
                                         headers={"User-Agent": self.user_agent}) as client:
                resp = await client.get(robots_url)
            if resp.status_code in (401, 403):
                # The site refuses robots.txt itself: treat everything as disallowed.
                parser.parse(["User-agent: *", "Disallow: /"])
            elif resp.status_code >= 400:
                parser.parse([])  # no robots.txt means no rules
            else:
                parser.parse(resp.text.splitlines())
        except httpx.HTTPError:
            # Could not read robots.txt. Be safe and skip the site this time.
            parser.parse(["User-agent: *", "Disallow: /"])
        self._robots[origin] = parser
        return parser

    async def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parser = await self._load_robots(self.origin(url))
        if parser is None:
            return True
        return parser.can_fetch(self.robots_agent, url) and parser.can_fetch(self.user_agent, url)

    async def check(self, url: str) -> None:
        if not await self.allowed(url):
            raise RobotsBlocked(f"robots.txt does not allow {url}")

    async def wait_turn(self, url: str) -> None:
        """Wait so that requests to one site are at least min_delay seconds apart."""
        host = urlsplit(url).netloc
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last_hit.get(host)
            if last is not None:
                gap = self.min_delay - (time.monotonic() - last)
                if gap > 0:
                    await asyncio.sleep(gap)
            self._last_hit[host] = time.monotonic()
