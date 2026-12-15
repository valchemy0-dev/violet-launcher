"""Downloads the same Java runtimes the official launcher uses, so nobody
has to install Java by hand."""
import sys
from pathlib import Path

from .net import Download, Progress, download_all, get_json
from .paths import RUNTIMES
from .versions import IS_64BIT, IS_ARM

RUNTIME_INDEX = ("https://launchermeta.mojang.com/v1/products/java-runtime/"
                 "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json")


def platform_key() -> str:
    if sys.platform.startswith("win"):
        if IS_ARM:
            return "windows-arm64"
        return "windows-x64" if IS_64BIT else "windows-x86"
    if sys.platform == "darwin":
        return "mac-os-arm64" if IS_ARM else "mac-os"
    return "linux" if IS_64BIT else "linux-i386"


def _find_java(root: Path, console: bool) -> Path:
    if sys.platform.startswith("win"):
        name = "java.exe" if console else "javaw.exe"
    else:
        name = "java"
    for candidate in (root / "bin" / name,
                      root / "jre.bundle" / "Contents" / "Home" / "bin" / name):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"No {name} in {root}")


def ensure_runtime(component: str, progress: Progress = None, threads: int = 16) -> Path:
    """Make sure the runtime is installed; return its folder."""
    root = RUNTIMES / component
    marker = root / ".installed"
    if marker.is_file():
        return root

    index = get_json(RUNTIME_INDEX)
    entries = index.get(platform_key(), {}).get(component) or []
    if not entries:
        raise RuntimeError(f"Mojang offers no '{component}' Java runtime for {platform_key()}.")
    manifest = get_json(entries[0]["manifest"]["url"])

    downloads = []
    for rel, info in manifest["files"].items():
        target = root / rel
        if info["type"] == "directory":
            target.mkdir(parents=True, exist_ok=True)
        elif info["type"] == "file":
            raw = info["downloads"]["raw"]
            downloads.append(Download(raw["url"], target, raw.get("sha1"), raw.get("size")))
    download_all(downloads, progress, f"Downloading Java ({component})", threads)

    if not sys.platform.startswith("win"):  # restore executable bits
        for rel, info in manifest["files"].items():
            if info.get("executable"):
                p = root / rel
                if p.exists():
                    p.chmod(p.stat().st_mode | 0o111)

    marker.write_text(entries[0].get("version", {}).get("name", "ok"), encoding="utf-8")
    return root


def java_executable(component: str, console: bool = False) -> Path:
    return _find_java(RUNTIMES / component, console)
