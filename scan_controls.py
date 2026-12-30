"""Per-scan counters and limits for the sequential scanner."""
from collections import Counter, deque
from contextlib import contextmanager
from contextvars import ContextVar
import time

import requests

import config


_active = ContextVar("scan_controls", default=None)


class ClaudeLimitReached(RuntimeError):
    """A configured per-scan limit blocked a new request."""


class ScanControls:
    def __init__(self):
        self.started = time.monotonic()
        self.requests = Counter()
        self.tokens = Counter()
        self.skipped = Counter()
        self.stages = Counter()
        self.daily = Counter()
        self.window = deque()
        self.rate = min(200, max(1, config.ALPACA_REQUESTS_PER_MINUTE))

    @property
    def total_tokens(self):
        return sum(n for (_, field), n in self.tokens.items() if field != "thinking_tokens")

    def pace(self):
        while True:
            now = time.monotonic()
            while self.window and self.window[0] <= now - 60:
                self.window.popleft()
            if len(self.window) < self.rate:
                self.window.append(now)
                return
            time.sleep(max(0, self.window[0] + 60 - now))

    def report(self):
        print(f"SCAN PERFORMANCE | Runtime {time.monotonic() - self.started:.2f}s")
        for label, counts in (("API requests", self.requests), ("Daily symbols", self.daily),
                              ("Excluded by stage", self.stages), ("Claude skips", self.skipped)):
            print(label + " | " + (", ".join(f"{k}={v}" for k, v in counts.items()) or "None"))
        print(f"Claude reported tokens including retries | {self.total_tokens:,}")


@contextmanager
def scan_controls():
    stats = ScanControls()
    token = _active.set(stats)
    try:
        yield stats
    finally:
        _active.reset(token)
        stats.report()


def record_request(provider):
    stats = _active.get()
    if stats is not None:
        if provider == "Alpaca":
            stats.pace()
        stats.requests[provider] += 1


def alpaca_get(url, **kwargs):
    """Retry only transient errors. Each attempt consumes a rate-limit slot."""
    if _active.get() is None:
        return requests.get(url, **kwargs)
    for attempt in range(3):
        record_request("Alpaca")
        try:
            response = requests.get(url, **kwargs)
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 2:
                raise
            delay = 2 ** attempt
        else:
            if attempt == 2 or (response.status_code != 429 and response.status_code < 500):
                return response
            hint = response.headers.get("Retry-After", "")
            delay = int(hint) if str(hint).isdigit() else 2 ** attempt
            if delay > 60:
                return response
        print(f"Alpaca retry {attempt + 1} in {delay}s")
        time.sleep(delay)


def reserve_claude_call():
    """Call immediately before each SDK request, after checking local caches."""
    stats = _active.get()
    if stats is None:
        return None
    if config.CLAUDE_MAX_CALLS is not None and stats.requests["Claude"] >= config.CLAUDE_MAX_CALLS:
        return "CLAUDE_CALL_LIMIT"
    if config.CLAUDE_TOKEN_THRESHOLD is not None and stats.total_tokens >= config.CLAUDE_TOKEN_THRESHOLD:
        return "CLAUDE_TOKEN_THRESHOLD"
    stats.requests["Claude"] += 1
    return None


def record_usage(stage, usage):
    stats = _active.get()
    if stats is not None:
        for field in ("total_input_tokens", "output_tokens", "thinking_tokens"):
            stats.tokens[stage, field] += usage.get(field, 0)


def next_page(data, seen, key="next_page_token"):
    token = data.get(key)
    if token is None:
        return None
    if not isinstance(token, str) or not token or token in seen:
        raise ValueError("Invalid or repeated Alpaca page token")
    seen.add(token)
    return token
