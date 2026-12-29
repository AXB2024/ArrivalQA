"""Turn a raw vehicle identifier (for example a VIN) into the id stored in the database.

HMAC-SHA256 with VEHICLE_ID_HMAC_SECRET, so the same vehicle always maps to the same id,
but nobody without the secret can recompute it from a list of known VINs. The raw value is
never stored or logged.
"""

import hashlib
import hmac

from app.core.config import get_settings

# 32 hex characters = 128 bits, the width of vehicles.anonymized_vehicle_id.
ANONYMIZED_ID_LENGTH = 32


def normalize_vehicle_identifier(raw: str) -> str:
    """VINs are case-insensitive and often copied with spaces around them."""
    return raw.strip().upper()


def anonymize_vehicle_identifier(raw: str) -> str:
    secret = get_settings().vehicle_id_hmac_secret.get_secret_value().encode("utf-8")
    message = normalize_vehicle_identifier(raw).encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()[:ANONYMIZED_ID_LENGTH]
