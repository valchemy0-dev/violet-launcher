"""Where Violet Launcher keeps its files, plus small JSON helpers."""
import json
import os
import threading
from pathlib import Path

APP_NAME = "Violet Launcher"
LAUNCHER_VERSION = "0.1.0"


def _default_root() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / ".violetlauncher"


# Set VIOLET_LAUNCHER_HOME to keep everything somewhere else (e.g. a USB stick).
ROOT = Path(os.environ.get("VIOLET_LAUNCHER_HOME") or _default_root())

# Shared files use the same layout as .minecraft, so Forge/NeoForge
# installers can write straight into it.
VERSIONS = ROOT / "versions"
LIBRARIES = ROOT / "libraries"
ASSETS = ROOT / "assets"
RUNTIMES = ROOT / "runtimes"
INSTANCES = ROOT / "instances"
CACHE = ROOT / "cache"

CONFIG_FILE = ROOT / "config.json"
ACCOUNTS_FILE = ROOT / "accounts.json"

DEFAULT_CONFIG = {
    # Application (client) ID of your Azure app registration. See README.md.
    "azure_client_id": "",
    "download_threads": 16,
    "default_memory_mb": 4096,
}

_write_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in (ROOT, VERSIONS, LIBRARIES, ASSETS, RUNTIMES, INSTANCES, CACHE):
        d.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError:
        return default


def write_json(path: Path, data) -> None:
    """Write atomically so a crash never leaves a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with _write_lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(read_json(CONFIG_FILE, {}) or {})
    return cfg


def save_config(cfg: dict) -> None:
    write_json(CONFIG_FILE, cfg)
