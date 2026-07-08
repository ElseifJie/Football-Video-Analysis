"""Application configuration loaded from environment variables.

All tuning knobs live here so the rest of the codebase imports a single
``settings`` object. Values map 1:1 to ``.env.example``.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> str:
    """Find .env file, checking current dir and parent dir (for local dev from backend/)."""
    candidates = [
        os.path.join(os.getcwd(), ".env"),
        os.path.join(os.getcwd(), "..", ".env"),
        os.path.join(os.path.dirname(__file__), "..", "..", "..", ".env"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return os.path.abspath(path)
    return ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file.

    Every tuning knob lives here so the rest of the codebase imports a single
    ``settings`` object. Field names map 1:1 to uppercase env vars.
    """

    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_env: Literal["development", "production", "test"] = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    database_url: str = "sqlite:////data/app.db"
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = ""
    celery_result_backend: str = ""
    worker_concurrency: int = 2
    task_max_retries: int = 3
    task_stale_timeout_seconds: int = 3600
    upload_max_file_size_bytes: int = 20 * 1024 * 1024 * 1024  # 20 GB
    upload_max_total_size_bytes: int = 50 * 1024 * 1024 * 1024  # 50 GB
    upload_max_file_count: int = 20

    # Ark
    ark_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    ark_api_key: str = ""
    ark_model_id: str = "doubao-seed-2-1-pro-260628"
    # 可选模型列表（JSON 数组，形如 [{"id":"...","name":"..."}]）。
    # 为空或解析失败时回退为单项 [{id: ark_model_id, name: ark_model_id}]。
    ark_model_options: str = ""
    ark_file_storage_prefix: str = "ark-files/"
    ark_video_preprocess_mode: Literal["token_budget", "fps"] = "token_budget"
    ark_video_fps: float = 2.0
    ark_max_video_tokens: int = 200000
    ark_min_frames: int = 16
    ark_max_concurrency: int = 2
    ark_file_ttl_days: int = 7

    # TOS
    tos_access_key: str = ""
    tos_secret_key: str = ""
    tos_region: str = "cn-beijing"
    tos_endpoint: str = "tos-cn-beijing.volces.com"
    tos_bucket: str = ""  # TOS bucket name for all storage (uploads + derived objects)
    tos_prefix: str = ""  # TOS prefix path, e.g. "football-analysis-derived/"

    # Video
    video_filename_pattern: str = (
        r"^(?P<match_id>.+)_part_(?P<sequence>\d{3,})\.(?P<extension>mp4|avi)$"
    )
    transcode_max_concurrency: int = 1
    transcode_tmp_dir: str = "/tmp/fva_transcode"
    video_max_size_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GB
    event_dedup_iou_threshold: float = 0.6
    event_dedup_point_window_ms: int = 2000

    # Frontend
    frontend_port: int = 3000

    @field_validator("ark_video_fps")
    @classmethod
    def _validate_fps(cls, v: float) -> float:
        if not 0.2 <= v <= 5.0:
            raise ValueError("ARK_VIDEO_FPS must be in [0.2, 5]")
        return v

    @field_validator("ark_file_ttl_days")
    @classmethod
    def _validate_ttl(cls, v: int) -> int:
        if not 1 <= v <= 30:
            raise ValueError("ARK_FILE_TTL_DAYS must be in [1, 30]")
        return v

    @property
    def filename_regex(self) -> re.Pattern[str]:
        return re.compile(self.video_filename_pattern, re.IGNORECASE)

    @property
    def model_options(self) -> list[dict[str, str]]:
        """解析 ARK_MODEL_OPTIONS JSON 为模型列表 [{id, name}]。

        空字符串或解析失败时回退为 [{id: ark_model_id, name: ark_model_id}]，
        保证向后兼容。
        """
        raw = self.ark_model_options.strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                parsed = None
            if isinstance(parsed, list) and parsed:
                out: list[dict[str, str]] = []
                for item in parsed:
                    if isinstance(item, dict) and item.get("id"):
                        out.append({
                            "id": str(item["id"]),
                            "name": str(item.get("name") or item["id"]),
                        })
                if out:
                    return out
        return [{"id": self.ark_model_id, "name": self.ark_model_id}]

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url.replace("/0", "/1")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Return the cached singleton Settings instance."""
    return Settings()


settings = get_settings()
