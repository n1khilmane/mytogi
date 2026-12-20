"""HubSpot Contacts lookup for Pass 1 Rule 1h fallback.

Used only when the local `contacts` mirror does not contain a contact on the
sender's domain. Hits POST /crm/v3/objects/contacts/search filtered by email
CONTAINS_TOKEN @{domain}, limit=1. Result is cached in-process for 24h to keep
us inside HubSpot's burst quota.
"""
import hashlib
import time
from typing import Dict, Optional, Tuple

import requests

from app.config import settings
from app.utils import get_logger

logger = get_logger()

_CACHE_TTL_SECONDS = 24 * 60 * 60  # 24h

# (api_key_fingerprint, domain) -> (has_contact, expires_at_epoch)
_domain_cache: Dict[Tuple[str, str], Tuple[bool, float]] = {}


def _fingerprint_api_key(api_key: str) -> str:
    """Short, non-reversible fingerprint so the cache key isn't the raw secret."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def _cache_get(key: Tuple[str, str]) -> Optional[bool]:
    entry = _domain_cache.get(key)
    if entry is None:
        return None
    value, expires_at = entry
    if time.time() >= expires_at:
        _domain_cache.pop(key, None)
        return None
    return value


def _cache_put(key: Tuple[str, str], value: bool) -> None:
    _domain_cache[key] = (value, time.time() + _CACHE_TTL_SECONDS)


def hubspot_domain_has_contact(domain: str, api_key: Optional[str]) -> bool:
    """Return True iff the user's HubSpot has at least one contact on ``domain``.

    Returns False when ``api_key`` is missing or the API call fails — the caller
    should treat a False result as "no CRM match", which leads to KILL in Rule 1h.
    Cached per (api_key_fingerprint, domain) for 24h.
    """
    if not api_key or not domain:
        return False

    cache_key = (_fingerprint_api_key(api_key), domain.lower())
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    url = f"{settings.HUBSPOT_API_URL}/crm/v3/objects/contacts/search"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "filterGroups": [
            {
                "filters": [
                    {
                        "propertyName": "email",
                        "operator": "CONTAINS_TOKEN",
                        # CONTAINS_TOKEN matches whole tokens; "@domain.com"
                        # selects contacts whose email ends with that domain.
                        "value": f"*@{domain.lower()}",
                    }
                ]
            }
        ],
        "limit": 1,
        "properties": ["email"],
    }

    try:
        resp = requests.post(url, headers=headers, json=body, timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            has_match = (data.get("total") or 0) > 0 or bool(data.get("results"))
            _cache_put(cache_key, has_match)
            return has_match
        logger.warning(
            "hubspot_contacts_lookup_non_200",
            status=resp.status_code,
            domain=domain,
        )
    except requests.RequestException as e:
        logger.warning("hubspot_contacts_lookup_error", error=str(e), domain=domain)

    # Don't cache failures — let the next call retry.
    return False


def clear_cache() -> None:
    """Test hook — drop the in-process cache."""
    _domain_cache.clear()
