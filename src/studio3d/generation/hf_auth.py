"""Local vault-only Hugging Face token storage (never saved inside workspace Git repo)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from studio3d.core.models import StudioConfig


def _token_file(config: StudioConfig) -> Path:
    return Path(config.vault_root) / "staging" / "hf_token.json"


def resolve_hf_token(config: Optional[StudioConfig] = None) -> Optional[str]:
    """Return HF token from HF_TOKEN env var or local vault token file (never exposed to Git)."""
    env_tok = os.environ.get("HF_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if config is not None:
        tf = _token_file(config)
        if tf.is_file():
            try:
                tok = str(json.loads(tf.read_text(encoding="utf-8")).get("hf_token", "")).strip()
                if tok:
                    return tok
            except (OSError, json.JSONDecodeError):
                pass
    return None


def save_hf_token(config: StudioConfig, token: str) -> bool:
    """Persist or clear HF token in <vault_root>/staging/hf_token.json; return whether token is active."""
    clean = token.strip()
    tf = _token_file(config)
    if not clean:
        if tf.is_file():
            tf.unlink()
        return bool(os.environ.get("HF_TOKEN", "").strip())
    tf.parent.mkdir(parents=True, exist_ok=True)
    tf.write_text(json.dumps({"hf_token": clean}, indent=2), encoding="utf-8")
    return True
