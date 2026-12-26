"""Centralized application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ROOT_ENV = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Typed, validated runtime configuration for TERRAIN backend."""

    model_config = SettingsConfigDict(
        env_file=(_ROOT_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "MIRROR"  # API identifier, kept for compatibility
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_v1_prefix: str = "/api/v1"

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"

    # Database (PostgreSQL + PostGIS)
    postgres_host: str = ""
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = ""
    postgres_user: str = ""
    postgres_password: str = ""
    database_url: str = ""
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # Local AI (Ollama)
    ollama_enabled: bool = True
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    ollama_fallback_model: str = "qwen3:4b"
    ollama_embedding_model: str = "nomic-embed-text"
    ollama_context_length: int = Field(default=4096, ge=256, le=131072)
    ollama_timeout_seconds: float = Field(default=30.0, gt=0.5, le=300.0)
    ollama_chat_timeout_seconds: float = Field(default=120.0, gt=1.0, le=600.0)
    ollama_max_loaded_llms: int = Field(default=1, ge=1, le=4)
    ollama_keep_alive: str = "5m"

    # Geography
    default_crs_epsg: int = Field(default=4326, ge=1)
    geocoding_provider: Literal["nominatim"] = "nominatim"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    nominatim_user_agent: str = "TERRAIN-DigitalTwin/0.2 (local-development)"
    nominatim_min_interval_seconds: float = Field(default=1.0, ge=0.1, le=10.0)
    nominatim_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)

    overpass_base_url: str = "https://overpass.private.coffee/api/interpreter"
    overpass_fallback_urls: str = (
        "https://overpass-api.de/api/interpreter,"
        "https://lz4.overpass-api.de/api/interpreter,"
        "https://overpass.kumi.systems/api/interpreter"
    )
    overpass_timeout_seconds: float = Field(default=25.0, ge=5.0, le=90.0)
    overpass_max_retries: int = Field(default=2, ge=0, le=4)
    overpass_retry_backoff_seconds: float = Field(default=0.8, ge=0.1, le=10.0)
    max_overpass_area_km2: float = Field(default=16.0, ge=0.5, le=100.0)

    geo_cache_dir: str = str(_REPO_ROOT / "data" / "cache")
    geo_cache_ttl_seconds: int = Field(default=86400, ge=60, le=604800)
    geo_state_file: str = str(_REPO_ROOT / "data" / "app_state.json")

    imagery_provider: Literal["osm", "satellite_xyz", "custom_xyz"] = "osm"
    osm_tile_url: str = "https://tile.openstreetmap.org/"
    osm_attribution: str = "OpenStreetMap contributors"
    satellite_tile_url: str = ""
    satellite_attribution: str = ""

    terrain_provider: Literal["ellipsoid", "cesium_ion", "quantized_mesh"] = "ellipsoid"
    terrain_url: str = ""
    cesium_ion_token: str = ""

    google_maps_3d_tiles_api_key: str = ""
    google_3d_tiles_enabled: bool = False

    # Step 5: Environment (optional OpenAQ v3 API key; Open-Meteo is keyless)
    openaq_api_key: str = ""
    openaq_base_url: str = "https://api.openaq.org/v3"
    open_meteo_weather_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_aq_url: str = "https://air-quality-api.open-meteo.com/v1/air-quality"
    env_timeout_seconds: float = Field(default=12.0, ge=2.0, le=45.0)
    env_weather_cache_ttl_seconds: int = Field(default=900, ge=60, le=86400)
    env_aq_cache_ttl_seconds: int = Field(default=1800, ge=60, le=86400)

    # Step 6.1: Disaster Simulation Foundation resource limits (16 GB RAM / RTX 5060 8 GB)
    disaster_max_duration_s: float = Field(default=86400.0, ge=10.0, le=604800.0)
    disaster_max_area_km2: float = Field(default=100.0, ge=0.1, le=500.0)
    disaster_max_objects: int = Field(default=5000, ge=1, le=50000)
    disaster_max_concurrent_scenarios: int = Field(default=4, ge=1, le=16)
    disaster_max_event_history: int = Field(default=500, ge=20, le=5000)
    disaster_max_update_hz: float = Field(default=20.0, ge=0.5, le=60.0)
    disaster_min_time_step_s: float = Field(default=0.1, ge=0.05, le=10.0)
    disaster_max_time_step_s: float = Field(default=300.0, ge=1.0, le=3600.0)

    @field_validator("ollama_base_url")
    @classmethod
    def normalize_ollama_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("OLLAMA_BASE_URL must start with http:// or https://")
        return cleaned

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_prefix(cls, value: str) -> str:
        cleaned = "/" + value.strip().strip("/")
        return cleaned

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def overpass_endpoint_list(self) -> list[str]:
        candidates = [self.overpass_base_url.strip()]
        candidates.extend(
            u.strip() for u in self.overpass_fallback_urls.split(",") if u.strip()
        )
        deduped: list[str] = []
        for url in candidates:
            if url and url not in deduped:
                deduped.append(url)
        return deduped

    @property
    def is_database_configured(self) -> bool:
        if self.database_url.strip():
            return True
        return bool(self.postgres_host.strip() and self.postgres_db.strip() and self.postgres_user.strip())

    def get_database_url(self) -> URL | str | None:
        """Return SQLAlchemy connection URL without logging credentials."""
        if self.database_url.strip():
            return self.database_url.strip()
        if not self.is_database_configured:
            return None
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user.strip(),
            password=self.postgres_password or None,
            host=self.postgres_host.strip(),
            port=self.postgres_port,
            database=self.postgres_db.strip(),
        )

    @property
    def masked_database_target(self) -> str | None:
        """Return non-sensitive DB target summary for diagnostics."""
        if self.database_url.strip():
            from sqlalchemy.engine import make_url

            try:
                parsed = make_url(self.database_url.strip())
                return parsed.render_as_string(hide_password=True)
            except Exception:
                return "invalid_database_url"
        if not self.is_database_configured:
            return None
        return f"postgresql+psycopg://{self.postgres_user}:***@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings singleton."""
    return Settings()
