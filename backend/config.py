"""YAML configuration with environment substitution."""

import os
import re
from functools import lru_cache
from typing import Any, Optional

import yaml

CONFIG_YAML_PATH = "config.yaml"
CONFIG_YAML_ENV = "PH_CONFIG"
DEFAULT_ENV_FILES = (".env.default", ".env.secret")


def _default_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for path in DEFAULT_ENV_FILES:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        key, value = line.split("=", 1)
                        env[key.strip()] = value.strip().strip('"').strip("'")
            except OSError:
                pass
    env.update(os.environ)
    return env


_ENV_SUB_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


def _substitute(value: str, env: dict[str, str]) -> str:
    """Replace ${VAR} and ${VAR:-default} in a string."""

    def repl(match: re.Match) -> str:
        var = match.group(1)
        default = match.group(2)
        if var in env and env[var] != "":
            return env[var]
        if default is not None:
            return default
        return match.group(0)

    return _ENV_SUB_RE.sub(repl, value)


def _substitute_obj(obj: Any, env: dict[str, str]) -> Any:
    if isinstance(obj, str):
        return _substitute(obj, env)
    if isinstance(obj, list):
        return [_substitute_obj(item, env) for item in obj]
    if isinstance(obj, dict):
        return {key: _substitute_obj(value, env) for key, value in obj.items()}
    return obj


@lru_cache(maxsize=4)
def load_config(path: Optional[str] = None) -> dict[str, Any]:
    cfg_path = path or os.environ.get(CONFIG_YAML_ENV) or CONFIG_YAML_PATH
    with open(cfg_path, "r", encoding="utf8") as fh:
        raw = yaml.safe_load(fh) or {}
    return _substitute_obj(raw, _default_env())


def get_config(path: Optional[str] = None, default: Any = None) -> Any:
    """Return a value from the loaded YAML config using slash-separated paths."""
    data = load_config()
    if path is None:
        return data
    node: Any = data
    try:
        for key in path.split("/"):
            node = node[key]
    except (KeyError, TypeError):
        return default
    return node if node is not None else default


def as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def as_csv(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return []
