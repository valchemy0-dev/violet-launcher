"""Instances: separate game folders, each with its own version, mods and settings."""
import re
import shutil
import time
from pathlib import Path
from typing import Optional

from .paths import INSTANCES, read_json, write_json

FIELDS = {
    "name": "",
    "mc_version": "",
    "loader": "Vanilla",
    "loader_version": None,
    "version_id": None,      # set once the version/loader is installed
    "memory_mb": 4096,
    "jvm_args": "",
    "width": None,
    "height": None,
    "created": 0,
    "last_played": 0,
}


def _folder_name(name: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "instance"
    candidate, n = safe, 2
    while (INSTANCES / candidate).exists():
        candidate = f"{safe} ({n})"
        n += 1
    return candidate


def game_dir(inst: dict) -> Path:
    return Path(inst["dir"]) / "minecraft"


def list_instances() -> list:
    out = []
    if not INSTANCES.exists():
        return out
    for d in INSTANCES.iterdir():
        data = read_json(d / "instance.json")
        if isinstance(data, dict):
            inst = dict(FIELDS)
            inst.update(data)
            inst["dir"] = str(d)
            out.append(inst)
    out.sort(key=lambda i: (-(i.get("last_played") or 0), i["name"].lower()))
    return out


def save_instance(inst: dict) -> None:
    data = {k: inst.get(k, v) for k, v in FIELDS.items()}
    write_json(Path(inst["dir"]) / "instance.json", data)


def create_instance(name: str, mc_version: str, loader: str, loader_version: Optional[str],
                    memory_mb: int, jvm_args: str = "") -> dict:
    folder = INSTANCES / _folder_name(name)
    inst = dict(FIELDS)
    inst.update(name=name, mc_version=mc_version, loader=loader,
                loader_version=loader_version if loader != "Vanilla" else None,
                memory_mb=int(memory_mb), jvm_args=jvm_args, created=time.time(),
                dir=str(folder))
    game_dir(inst).mkdir(parents=True, exist_ok=True)
    (game_dir(inst) / "mods").mkdir(exist_ok=True)
    save_instance(inst)
    return inst


def delete_instance(inst: dict) -> None:
    shutil.rmtree(inst["dir"], ignore_errors=True)
