"""Mod loaders: Fabric, Quilt, Forge and NeoForge."""
import os
import subprocess
import sys
import urllib.parse
from typing import Callable, Optional

from . import versions
from .java import ensure_runtime, java_executable
from .net import Download, Progress, download_file, get_json, needs_download
from .paths import CACHE, ROOT, VERSIONS, read_json, write_json

LOADERS = ["Vanilla", "Fabric", "Quilt", "Forge", "NeoForge"]

FABRIC_META = "https://meta.fabricmc.net/v2/versions/loader/"
QUILT_META = "https://meta.quiltmc.org/v3/versions/loader/"
FORGE_META = "https://files.minecraftforge.net/net/minecraftforge/forge/maven-metadata.json"
FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/forge/"
NEO_META = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"
NEO_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge/"

CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0


def neoforge_prefix(mc: str) -> str:
    """1.21.1 -> '21.1.'   1.21 -> '21.0.'   26.1 -> '26.1.0.'   26.1.2 -> '26.1.2.'"""
    parts = mc.split(".")
    if parts[0] == "1":
        minor = parts[1] if len(parts) > 1 else "0"
        patch = parts[2] if len(parts) > 2 else "0"
        return f"{minor}.{patch}."
    while len(parts) < 3:
        parts.append("0")
    return ".".join(parts[:3]) + "."


def list_loader_versions(loader: str, mc: str) -> list:
    """Loader versions for a Minecraft version, newest first."""
    q = urllib.parse.quote(mc, safe="")
    if loader == "Fabric":
        return [x["loader"]["version"] for x in get_json(FABRIC_META + q)]
    if loader == "Quilt":
        return [x["loader"]["version"] for x in get_json(QUILT_META + q)]
    if loader == "Forge":
        entries = get_json(FORGE_META).get(mc, [])
        return [e[len(mc) + 1:] for e in reversed(entries)]
    if loader == "NeoForge":
        prefix = neoforge_prefix(mc)
        found = [v for v in get_json(NEO_META).get("versions", []) if v.startswith(prefix)]
        return list(reversed(found))
    return []


def _profile_install(meta: str, mc: str, loader_version: str) -> str:
    url = f"{meta}{urllib.parse.quote(mc, safe='')}/{urllib.parse.quote(loader_version, safe='')}/profile/json"
    profile = get_json(url)
    vid = profile["id"]
    write_json(versions.version_json_path(vid), profile)
    return vid


def _run_installer(java, installer, flags, log) -> bool:
    for flag in flags:
        log(f"Running installer with {flag} ...")
        proc = subprocess.Popen(
            [str(java), "-jar", str(installer), flag, str(ROOT)],
            cwd=str(CACHE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
        for line in proc.stdout:
            log(line.rstrip())
        if proc.wait() == 0:
            return True
    return False


def _forge_like_install(loader: str, mc: str, loader_version: str,
                        progress: Progress, log: Callable[[str], None], threads: int) -> str:
    # The installers need the vanilla version, a Java, and a launcher_profiles.json.
    log(f"Installing Minecraft {mc} for {loader} ...")
    vanilla = versions.install_version(mc, progress, threads)
    component = versions.java_component(vanilla)
    ensure_runtime(component, progress, threads)
    java = java_executable(component, console=True)

    profiles = ROOT / "launcher_profiles.json"
    if not profiles.exists():
        write_json(profiles, {"profiles": {}})

    if loader == "Forge":
        full = f"{mc}-{loader_version}"
        url = f"{FORGE_MAVEN}{full}/forge-{full}-installer.jar"
        guess = f"{mc}-forge-{loader_version}"
        flags = ["--installClient"]
    else:
        url = f"{NEO_MAVEN}{loader_version}/neoforge-{loader_version}-installer.jar"
        guess = f"neoforge-{loader_version}"
        flags = ["--installClient", "--install-client"]

    installer = CACHE / "installers" / url.rsplit("/", 1)[1]
    d = Download(url, installer)
    if needs_download(d):
        if progress:
            progress(0, 1, f"Downloading {loader} installer")
        download_file(d)

    before = set(os.listdir(VERSIONS)) if VERSIONS.exists() else set()
    ok = _run_installer(java, installer, flags, log)
    after = set(os.listdir(VERSIONS))
    new = [v for v in after - before if versions.version_json_path(v).is_file()]
    if new:
        return new[0]
    if versions.is_installed(guess):
        return guess
    # Fall back to any version JSON that matches this loader build.
    for v in after:
        data = read_json(versions.version_json_path(v)) or {}
        if data.get("inheritsFrom") == mc and loader_version in v:
            return v
    if not ok:
        raise RuntimeError(f"The {loader} installer failed. See the log for details. "
                           f"(Very old Forge versions can't be installed automatically.)")
    raise RuntimeError(f"{loader} installed, but its version files couldn't be found.")


def install(loader: str, mc: str, loader_version: Optional[str],
            progress: Progress = None, log: Callable[[str], None] = print,
            threads: int = 16) -> str:
    """Install the loader and return the version id to launch."""
    if loader == "Vanilla" or not loader:
        versions.fetch_version_json(mc)
        return mc
    if not loader_version:
        raise RuntimeError(f"Pick a {loader} version first.")
    if loader == "Fabric":
        versions.fetch_version_json(mc)
        return _profile_install(FABRIC_META, mc, loader_version)
    if loader == "Quilt":
        versions.fetch_version_json(mc)
        return _profile_install(QUILT_META, mc, loader_version)
    if loader in ("Forge", "NeoForge"):
        return _forge_like_install(loader, mc, loader_version, progress, log, threads)
    raise RuntimeError(f"Unknown loader: {loader}")
