"""Robust HTTP Fetcher subsystem with exponential retries, throttling, and custom headers."""

import logging
import random
import time
from typing import Dict, Optional
import requests
from requests.adapters import HTTPAdapter

from datascrap.exceptions import NetworkError
from datascrap.models import ScraperJobConfig

logger = logging.getLogger("datascrap.fetcher")

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


class Fetcher:
    """HTTP Fetcher handling requests, headers, delays, retries, and network errors."""

    def __init__(
        self,
        config: Optional[ScraperJobConfig] = None,
        session: Optional[requests.Session] = None,
    ):
        self.config = config or ScraperJobConfig()
        self.session = session or requests.Session()
        self._last_request_time: float = 0.0

        # Configure session defaults
        user_agent = self.config.user_agent or DEFAULT_USER_AGENT
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        if self.config.headers:
            self.session.headers.update(self.config.headers)

        if self.config.proxy:
            self.session.proxies.update({
                "http": self.config.proxy,
                "https": self.config.proxy,
            })

    def _apply_rate_limit(self) -> None:
        """Apply polite delay with jitter between consecutive requests."""
        if self._last_request_time > 0 and (self.config.delay > 0 or self.config.delay_jitter > 0):
            elapsed = time.time() - self._last_request_time
            jitter = (
                random.uniform(-self.config.delay_jitter, self.config.delay_jitter)
                if self.config.delay_jitter > 0
                else 0.0
            )
            target_delay = max(0.0, self.config.delay + jitter)
            if elapsed < target_delay:
                sleep_duration = target_delay - elapsed
                time.sleep(sleep_duration)

    def fetch(self, url: str) -> requests.Response:
        """
        Fetch a URL with automatic retries, backoff, and polite rate limiting.

        Raises:
            NetworkError: If the request fails after exhausting retries or receives a fatal HTTP status.
        """
        self._apply_rate_limit()

        max_retries = max(0, self.config.retries)
        attempt = 0
        last_exception: Optional[Exception] = None
        last_response: Optional[requests.Response] = None

        timeout = (
            min(5.0, self.config.timeout),
            self.config.timeout,
        ) if self.config.timeout > 0 else (5.0, 15.0)

        while attempt <= max_retries:
            try:
                self._last_request_time = time.time()
                response = self.session.get(
                    url,
                    timeout=timeout,
                    verify=self.config.verify_ssl,
                    allow_redirects=True,
                )
                last_response = response

                # Check if retryable HTTP status code
                if response.status_code in RETRY_STATUS_CODES and attempt < max_retries:
                    attempt += 1
                    sleep_time = self._calculate_backoff(response, attempt)
                    logger.warning(
                        f"HTTP {response.status_code} fetching '{url}'. Retrying in {sleep_time:.2f}s (attempt {attempt}/{max_retries})."
                    )
                    time.sleep(sleep_time)
                    continue

                # Check if fatal or unrecovered HTTP status
                if response.status_code >= 400:
                    self._handle_http_error(response, url)

                return response

            except requests.exceptions.Timeout as e:
                last_exception = e
                if attempt < max_retries:
                    attempt += 1
                    sleep_time = 0.5 * (2 ** attempt) + random.uniform(0.1, 0.4)
                    logger.warning(
                        f"Timeout fetching '{url}'. Retrying in {sleep_time:.2f}s (attempt {attempt}/{max_retries})."
                    )
                    time.sleep(sleep_time)
                    continue
                raise NetworkError(
                    f"Connection timed out fetching '{url}' after {attempt} retries.",
                    hint="Consider increasing --timeout or checking target server responsiveness.",
                    url=url,
                ) from e

            except requests.exceptions.SSLError as e:
                raise NetworkError(
                    f"SSL certificate verification failed for '{url}': {e}",
                    hint="Use --insecure if this is a development or self-signed environment.",
                    url=url,
                ) from e

            except requests.exceptions.ConnectionError as e:
                last_exception = e
                if attempt < max_retries:
                    attempt += 1
                    sleep_time = 0.5 * (2 ** attempt) + random.uniform(0.1, 0.4)
                    logger.warning(
                        f"Connection error fetching '{url}'. Retrying in {sleep_time:.2f}s (attempt {attempt}/{max_retries})."
                    )
                    time.sleep(sleep_time)
                    continue
                raise NetworkError(
                    f"Failed to establish connection to '{url}': {e}",
                    hint="Verify host domain name, network connection, or proxy settings.",
                    url=url,
                ) from e

            except requests.exceptions.RequestException as e:
                raise NetworkError(
                    f"HTTP request error fetching '{url}': {e}",
                    hint="Check URL syntax and target endpoint accessibility.",
                    url=url,
                ) from e

        # If loop exited without returning
        if last_response is not None:
            self._handle_http_error(last_response, url)
        raise NetworkError(
            f"Failed to fetch '{url}' after {max_retries} retries: {last_exception}",
            url=url,
        )

    def _calculate_backoff(self, response: requests.Response, attempt: int) -> float:
        """Calculate exponential backoff or honor Retry-After header."""
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                seconds = float(retry_after)
                return min(30.0, max(0.5, seconds))
            except ValueError:
                pass
        # Exponential backoff: base 0.5s * 2^attempt + jitter
        return min(30.0, 0.5 * (2 ** attempt) + random.uniform(0.1, 0.5))

    def _handle_http_error(self, response: requests.Response, url: str) -> None:
        """Map HTTP error status codes to descriptive NetworkError exceptions."""
        code = response.status_code
        if code == 404:
            raise NetworkError(
                f"HTTP 404 Not Found fetching '{url}'.",
                hint="Check the target URL spelling and verify page existence.",
                status_code=code,
                url=url,
            )
        elif code == 403:
            raise NetworkError(
                f"HTTP 403 Forbidden fetching '{url}'.",
                hint="Target server blocked access. Try passing a custom User-Agent via -A or custom headers via -H.",
                status_code=code,
                url=url,
            )
        elif code == 401:
            raise NetworkError(
                f"HTTP 401 Unauthorized fetching '{url}'.",
                hint="Authentication required. Pass Authorization header via -H 'Authorization: Bearer <token>'.",
                status_code=code,
                url=url,
            )
        elif code == 429:
            raise NetworkError(
                f"HTTP 429 Too Many Requests fetching '{url}'.",
                hint="Rate limit exceeded. Increase --delay or configure higher backoff retries.",
                status_code=code,
                url=url,
            )
        elif code >= 500:
            raise NetworkError(
                f"HTTP {code} Server Error fetching '{url}'.",
                hint="Target server encountered an internal failure.",
                status_code=code,
                url=url,
            )
        else:
            raise NetworkError(
                f"HTTP {code} Error fetching '{url}'.",
                status_code=code,
                url=url,
            )
