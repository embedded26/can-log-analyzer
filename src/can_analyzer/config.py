"""Application settings loaded from environment variables (12-factor style)."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: str = "development"
    log_level: str = "INFO"
    # Required. There is no usable default, so the service cannot start with a known key.
    api_key: str = Field(default="", validate_default=True)
    database_url: str = "sqlite:///./dev.db"

    # Nominal bus bitrate used for bus-load calculations unless a run overrides it.
    bus_bitrate_bps: int = Field(default=500_000, gt=0)
    # Bitrate of the data phase of CAN FD frames that switch to it.
    bus_data_bitrate_bps: int = Field(default=2_000_000, gt=0)
    # A periodic message is flagged "missing" once its silence exceeds
    # factor * nominal_cycle_time without a new frame.
    missing_msg_timeout_factor: float = Field(default=3.0, gt=1.0)
    # Width of the sliding window used for bus-load time-series samples.
    bus_load_window_s: float = Field(default=1.0, ge=0.001, allow_inf_nan=False)
    # Largest accepted DBC or log file. The worker needs about 15 times the size of a log in
    # memory.
    max_upload_mb: int = Field(default=50, gt=0)

    # How often the worker looks for a new run, and the file it touches to show it is alive.
    worker_poll_interval_s: float = Field(default=1.0, gt=0)
    worker_heartbeat_file: str = "/tmp/can-analyzer-worker"  # noqa: S108

    @field_validator("api_key")
    @classmethod
    def reject_missing_or_placeholder_key(cls, v: str) -> str:
        if len(v) < 8 or v == "dev-insecure-key" or v.startswith("change-me"):
            raise ValueError(
                "set API_KEY to a long random value, for example from: openssl rand -hex 32"
            )
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
