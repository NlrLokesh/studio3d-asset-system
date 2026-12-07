"""Configuration loading and path resolution for Studio3D."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from studio3d.core.exceptions import ConfigurationError
from studio3d.core.models import StudioConfig

DEFAULT_CONFIG_REL_PATH = Path("config") / "default_config.json"


def find_repo_root(start: Optional[Path] = None) -> Path:
    """Locate the repository root containing pyproject.toml or config/default_config.json."""
    candidate = (start or Path.cwd()).resolve()
    for path in (candidate, *candidate.parents):
        if (path / "pyproject.toml").is_file() or (path / DEFAULT_CONFIG_REL_PATH).is_file():
            return path
    return candidate


def load_config(
    config_path: Optional[Path] = None,
    overrides: Optional[dict[str, Any]] = None,
) -> StudioConfig:
    """Load StudioConfig from JSON, applying optional environment and dict overrides."""
    repo_root = find_repo_root()
    resolved_path = Path(config_path) if config_path else (repo_root / DEFAULT_CONFIG_REL_PATH)

    if not resolved_path.is_file():
        raise ConfigurationError(f"Configuration file not found: {resolved_path}")

    try:
        raw_data = json.loads(resolved_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"Invalid JSON in config file {resolved_path}: {exc}") from exc

    env_vault = os.environ.get("STUDIO3D_VAULT_ROOT")
    if env_vault:
        raw_data["vault_root"] = env_vault

    env_log_dir = os.environ.get("STUDIO3D_LOG_DIR")
    if env_log_dir:
        raw_data["log_dir"] = env_log_dir

    if overrides:
        raw_data.update(overrides)

    try:
        cfg = StudioConfig.model_validate(raw_data)
    except ValidationError as exc:
        raise ConfigurationError(f"Invalid configuration values: {exc}") from exc

    if not cfg.log_dir.is_absolute():
        cfg.log_dir = (repo_root / cfg.log_dir).resolve()

    return cfg
