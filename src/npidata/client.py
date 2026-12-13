"""NPIData.net API client implementation using only the Python standard library."""

from __future__ import annotations

import json
import math
import re
import socket
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterable, Optional

DEFAULT_BASE_URL = "https://npidata.net"
DEFAULT_TIMEOUT = 10.0
DEFAULT_USER_AGENT = "npidata-python/0.1.0 (+https://npidata.net/api-docs/)"
MAX_BATCH_WORKERS = 4

_NPI_PATTERN = re.compile(r"^[0-9]{10}$")


class NpiDataError(Exception):
    """Base exception for all NPIData.net SDK errors."""


class NpiNotFoundError(NpiDataError):
    """Raised when the requested 10-digit NPI is not found (HTTP 404)."""

    def __init__(self, npi: str, message: Optional[str] = None) -> None:
        self.npi = npi
        super().__init__(message or f"NPI not found: {npi}")


class NpiApiError(NpiDataError):
    """Raised on network failures, invalid JSON, or non-404 HTTP error responses."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        npi: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        self.npi = npi
        super().__init__(message)


def _validate_npi(npi: str) -> str:
    if not isinstance(npi, str):
        raise ValueError("NPI must be a 10-digit string.")
    cleaned = npi.strip()
    if not _NPI_PATTERN.fullmatch(cleaned):
        raise ValueError(f"Invalid 10-digit NPI: {npi!r}")
    return cleaned


class NpiDataClient:
    """Client for the NPIData.net unified NPI, PECOS, and OIG LEIE REST API.

    Args:
        base_url: API origin URL (default ``https://npidata.net``).
        timeout: Request timeout in seconds (default ``10.0``).
        user_agent: Custom ``User-Agent`` header sent with HTTP requests.
        opener: Optional URL opener callable (mainly for testing/custom transports).
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        user_agent: str = DEFAULT_USER_AGENT,
        opener: Optional[Callable[..., Any]] = None,
    ) -> None:
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url must be a non-empty string.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be a finite number greater than 0.")
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self._opener = opener or urllib.request.urlopen

    def _request_json(self, url: str, npi: str) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": self.user_agent,
            },
            method="GET",
        )
        try:
            with self._opener(req, timeout=self.timeout) as resp:
                status = getattr(resp, "status", None)
                if status is None and hasattr(resp, "getcode"):
                    status = resp.getcode()
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise NpiNotFoundError(npi) from exc
            body_preview = ""
            try:
                body_preview = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                body_preview = ""
            detail = f"HTTP {exc.code} from {url}"
            if body_preview:
                detail = f"{detail}: {body_preview[:200]}"
            raise NpiApiError(detail, status_code=exc.code, npi=npi) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise NpiApiError(
                f"Network error querying {url}: {reason}",
                status_code=None,
                npi=npi,
            ) from exc

        if status is not None and status == 404:
            raise NpiNotFoundError(npi)
        if status is not None and status >= 400:
            raise NpiApiError(
                f"HTTP {status} from {url}",
                status_code=status,
                npi=npi,
            )

        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NpiApiError(
                f"Invalid JSON response from {url}: {exc}",
                status_code=status,
                npi=npi,
            ) from exc

        if not isinstance(payload, dict):
            raise NpiApiError(
                f"Unexpected JSON payload type from {url}: expected object",
                status_code=status,
                npi=npi,
            )
        return payload

    def get_provider(self, npi: str) -> dict[str, Any]:
        """Fetch full enriched provider profile, PECOS, OIG, and utilization data."""
        cleaned = _validate_npi(npi)
        url = f"{self.base_url}/api/v1/npi/{cleaned}"
        return self._request_json(url, cleaned)

    def is_oig_excluded(self, npi: str) -> bool:
        """Return True if the NPI matches an active HHS OIG LEIE exclusion record.

        Handles both standard responses (``compliance.oig_leie_exclusion.excluded``)
        and privacy-redacted responses (``oig_screening.excluded``).
        """
        data = self.get_provider(npi)
        compliance = data.get("compliance")
        if isinstance(compliance, dict):
            oig = compliance.get("oig_leie_exclusion")
            if isinstance(oig, dict) and "excluded" in oig:
                return bool(oig["excluded"])

        redacted_oig = data.get("oig_screening")
        if isinstance(redacted_oig, dict) and "excluded" in redacted_oig:
            return bool(redacted_oig["excluded"])

        return False

    def get_pecos_eligibility(self, npi: str) -> Optional[dict[str, Any]]:
        """Return CMS PECOS Order & Referring eligibility flags, or None if unavailable.

        Handles all 3 live API response shapes:
        1. Enrolled individual provider (``compliance.cms_pecos_eligibility``
           contains ``"PARTB"``): returns the PECOS eligibility dictionary.
        2. Non-enrolled or institutional NPI-2 provider (``cms_pecos_eligibility``
           is a ``{"note": ...}`` object without ``"PARTB"``): returns ``None``.
        3. Privacy-redacted provider (``status == "contact_redacted_by_provider"``,
           where ``compliance`` is omitted): returns ``None``.
        """
        data = self.get_provider(npi)
        if data.get("status") == "contact_redacted_by_provider":
            return None
        compliance = data.get("compliance")
        if not isinstance(compliance, dict):
            return None
        pecos = compliance.get("cms_pecos_eligibility")
        if not isinstance(pecos, dict):
            return None
        if "PARTB" not in pecos:
            return None
        return pecos

    def batch_lookup(
        self,
        npis: Iterable[str],
        max_workers: int = MAX_BATCH_WORKERS,
    ) -> list[dict[str, Any]]:
        """Screen multiple NPIs concurrently with deduplication and bounded concurrency.

        Args:
            npis: Iterable of 10-digit NPI strings.
            max_workers: Concurrent worker count, bounded to ``1 <= workers <= 4``.

        Returns:
            List of result dictionaries in deduplicated input order, each with:
            ``{"npi", "ok", "data", "error", "error_type"}``.
        """
        workers = max(1, min(int(max_workers), MAX_BATCH_WORKERS))
        ordered_unique: list[str] = []
        seen: set[str] = set()
        for raw in npis:
            key = raw.strip() if isinstance(raw, str) else str(raw)
            if key not in seen:
                seen.add(key)
                ordered_unique.append(key)

        if not ordered_unique:
            return []

        def _fetch_one(candidate: str) -> dict[str, Any]:
            try:
                provider = self.get_provider(candidate)
                return {
                    "npi": provider.get("npi", candidate),
                    "ok": True,
                    "data": provider,
                    "error": None,
                    "error_type": None,
                }
            except (ValueError, NpiDataError) as exc:
                return {
                    "npi": candidate,
                    "ok": False,
                    "data": None,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                }

        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(_fetch_one, ordered_unique))


_default_client = NpiDataClient()


def get_provider(npi: str) -> dict[str, Any]:
    """Convenience wrapper using a shared default :class:`NpiDataClient`."""
    return _default_client.get_provider(npi)


def is_oig_excluded(npi: str) -> bool:
    """Convenience wrapper using a shared default :class:`NpiDataClient`."""
    return _default_client.is_oig_excluded(npi)


def get_pecos_eligibility(npi: str) -> Optional[dict[str, Any]]:
    """Convenience wrapper using a shared default :class:`NpiDataClient`."""
    return _default_client.get_pecos_eligibility(npi)


def batch_lookup(
    npis: Iterable[str],
    max_workers: int = MAX_BATCH_WORKERS,
) -> list[dict[str, Any]]:
    """Convenience wrapper using a shared default :class:`NpiDataClient`."""
    return _default_client.batch_lookup(npis, max_workers=max_workers)
