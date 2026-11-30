"""Polite networking for the portal fetchers (plan Phase 11 item 4).

* a minimum interval between two requests to the same host (pacing);
* for idempotent GETs only, retries with backoff and jitter on failures that can pass (a connection error, a timeout,
  HTTP 429, 502, 503, 504), honouring Retry-After up to a cap; never for a POST (CAPTCHA answers, searches);
* a per-host circuit breaker: after `breaker` failures in a row a host gets no more requests in this run, so one dead
  portal cannot eat the run's time.

Serverless runs default to no retries (the run has a time budget); the PC retries once. Only the standard library and
requests are used. The state belongs to one Polite object, which lives as long as one refresh's session.
"""
import random
import time
import urllib.parse

import requests

RETRY_STATUS = {429, 502, 503, 504}
MAX_RETRY_AFTER = 20.0
sleep = time.sleep  # the tests replace it


class CircuitOpen(requests.ConnectionError):
    """A host failed too often in a row in this run: no further requests to it until the next run."""


class Polite:
    def __init__(self, min_interval=0.5, retries=1, backoff=2.0, breaker=3):
        self.min_interval, self.retries, self.backoff, self.breaker = min_interval, retries, backoff, breaker
        self.last = {}      # host -> time of the last request
        self.failures = {}  # host -> failures in a row
        self.stats = {"retries": 0, "paced": 0.0, "open": set()}

    @staticmethod
    def host(url):
        return (urllib.parse.urlsplit(url).hostname or "").lower()

    def _pace(self, host):
        wait = self.min_interval - (time.time() - self.last.get(host, 0.0))
        if wait > 0:
            self.stats["paced"] += wait
            sleep(wait)
        self.last[host] = time.time()

    def _wait_for(self, attempt, response=None):
        after = None
        if response is not None:
            try:
                after = float(response.headers.get("Retry-After", ""))
            except (TypeError, ValueError):
                after = None
        if after is not None:
            return min(max(after, 0.0), MAX_RETRY_AFTER)
        return self.backoff * (2 ** attempt) + random.uniform(0, 1)

    def call(self, method, url, send):
        """Run send() (one HTTP request) under the rules above and return its response, or raise its error."""
        host = self.host(url)
        if host and self.failures.get(host, 0) >= self.breaker:
            self.stats["open"].add(host)
            raise CircuitOpen(f"{host}: {self.failures[host]} failures in a row in this run; not asked again until the next run")
        retries = self.retries if method.upper() == "GET" else 0
        for attempt in range(retries + 1):
            if host:
                self._pace(host)
            try:
                r = send()
            except (requests.ConnectionError, requests.Timeout) as e:
                if isinstance(e, CircuitOpen):
                    raise
                self.failures[host] = self.failures.get(host, 0) + 1
                if attempt < retries and self.failures[host] < self.breaker:
                    self.stats["retries"] += 1
                    sleep(self._wait_for(attempt))
                    continue
                raise
            if r.status_code in RETRY_STATUS:
                self.failures[host] = self.failures.get(host, 0) + 1
                if attempt < retries and self.failures[host] < self.breaker:
                    self.stats["retries"] += 1
                    sleep(self._wait_for(attempt, r))
                    continue
                return r
            self.failures[host] = 0
            return r
        return r
