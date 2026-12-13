"""Official zero-dependency Python SDK for the NPIData.net REST API."""

from .client import (
    DEFAULT_BASE_URL,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    NpiApiError,
    NpiDataClient,
    NpiDataError,
    NpiNotFoundError,
    batch_lookup,
    get_pecos_eligibility,
    get_provider,
    is_oig_excluded,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DEFAULT_BASE_URL",
    "DEFAULT_TIMEOUT",
    "DEFAULT_USER_AGENT",
    "NpiDataClient",
    "NpiDataError",
    "NpiNotFoundError",
    "NpiApiError",
    "get_provider",
    "is_oig_excluded",
    "get_pecos_eligibility",
    "batch_lookup",
]
