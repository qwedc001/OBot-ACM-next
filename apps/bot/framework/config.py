from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr


class Settings(BaseModel):
    """NoneBot loads these OBOT_* settings alongside native adapter configs."""

    obot_data_dir: Path = Path("data")
    obot_platforms: tuple[str, ...] = ("qq",)
    obot_qq_transport: Literal["configured", "webhook", "websocket"] = "configured"
    obot_http_timeout: float = Field(default=15, gt=0, le=120)
    obot_http_concurrency: int = Field(default=4, ge=1, le=32)
    obot_uptime_page_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    obot_uptime_labels: dict[str, Annotated[str, Field(min_length=1, max_length=48)]] = Field(
        default_factory=dict
    )
    obot_job_workers: int = Field(default=4, ge=1, le=16)
    obot_job_capacity: int = Field(default=32, ge=1, le=1024)
    obot_job_timeout: float = Field(default=60, gt=0, le=1800)
    obot_shutdown_timeout: float = Field(default=15, gt=0, le=120)
    obot_superusers: frozenset[str] = frozenset()
    obot_internal_token: SecretStr | None = None
    obot_artifact_ttl: float = Field(default=3600, gt=0)
    obot_artifact_max_bytes: int = Field(default=16 * 1024 * 1024, gt=0)
    obot_public_base_url: str | None = None
    obot_board_bind_ttl: int = Field(default=900, ge=60, le=3600)
    obot_board_timezone: str = "Asia/Shanghai"

    obot_frontend_dist: Path | None = None
    obot_web_login_ttl: int = Field(default=300, ge=60, le=900)
    obot_web_session_ttl: int = Field(default=43200, ge=300, le=604800)
    obot_web_group_ttl: int = Field(default=900, ge=60, le=3600)
    obot_ocr_enabled: bool = False
    obot_ocr_gpu: bool = False
