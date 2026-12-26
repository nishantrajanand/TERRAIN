"""Environmental noise provider (strictly honest UNAVAILABLE state for calibrated dB).

No universal free keyless global calibrated decibel (dB) sensor API exists across
Pune, Mumbai, and New York. NYC 311 exposes complaint events — NOT sound-pressure
decibel measurements — so complaints are intentionally NOT presented as dB levels.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.environment.providers.base import NoiseProvider
from app.schemas.environment import NoiseResponse


class DefaultNoiseProvider(NoiseProvider):
    async def fetch_noise(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> NoiseResponse:
        retrieved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        return NoiseResponse(
            available=False,
            location_name=location_name,
            lat=lat,
            lon=lon,
            provider="None (no calibrated dB sensor feed configured)",
            provenance="unavailable",
            freshness="unavailable",
            retrieved_at=retrieved_at,
            stations=[],
            note=(
                "Calibrated decibel (dB) noise measurements are UNAVAILABLE for this location. "
                "TERRAIN does not fabricate dB readings from traffic or label 311 noise complaints as measured sound levels."
            ),
        )
