"""Mojang version metadata: manifest, rules, inheritance, libraries, assets."""
import platform
import re
import shutil
import struct
import sys
from pathlib import Path
from typing import Optional

from .net import Download, Progress, download_all, download_file, get_json, needs_download
from .paths import ASSETS, CACHE, LIBRARIES, VERSIONS, read_json, write_json

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
RESOURCES_URL = "https://resources.download.minecraft.net/"
MOJANG_LIBS = "https://libraries.minecraft.net/"

_manifest: Optional[dict] = None


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #
def get_manifest(refresh: bool = False) -> dict:
    """Fetch the version list, falling back to the cached copy when offline."""
    global _manifest
    if _manifest is not None and not refresh:
        return _manifest
    cache = CACHE / "version_manifest_v2.json"
    try:
        _manifest = get_json(MANIFEST_URL)
        write_json(cache, _manifest)
    except Exception:
        _manifest = read_json(cache)
        if _manifest is None:
            raise
    return _manifest


def list_versions(show_all: bool = False) -> list:
    """Version ids, newest first. Releases only unless show_all."""
    out = []
    for v in get_manifest()["versions"]:
        if show_all or v["type"] == "release":
            out.append(v["id"])
    return out


def _manifest_entry(vid: str) -> Optional[dict]:
    try:
        for v in get_manifest()["versions"]:
            if v["id"] == vid:
                return v
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------- #
# Rules
# --------------------------------------------------------------------------- #
def current_os() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "osx"
    return "linux"


IS_64BIT = struct.calcsize("P") == 8
IS_ARM = platform.machine().lower() in ("arm64", "aarch64")


def _rule_matches(rule: dict, features: Optional[dict]) -> bool:
    os_rule = rule.get("os")
    if os_rule:
        if "name" in os_rule and os_rule["name"] != current_os():
            return False
        arch = os_rule.get("arch")
        if arch == "x86" and IS_64BIT:
            return False
        if arch == "arm64" and not IS_ARM:
            return False
        if "version" in os_rule:
            try:
                if not re.search(os_rule["version"], platform.version()):
                    return False
            except re.error:
                pass
    wanted = rule.get("features")
    if wanted:
        have = features or {}
        for key, value in wanted.items():
            if bool(have.get(key, False)) != bool(value):
                return False
    return True


def rule_allows(rules, features: Optional[dict] = None) -> bool:
    if not rules:
        return True
    allowed = False
    for rule in rules:
        if _rule_matches(rule, features):
            allowed = rule.get("action") == "allow"
    return allowed


# --------------------------------------------------------------------------- #
# Version JSON + inheritance (used by Fabric / Quilt / Forge / NeoForge)
# --------------------------------------------------------------------------- #
def version_json_path(vid: str) -> Path:
    return VERSIONS / vid / f"{vid}.json"


def is_installed(vid: str) -> bool:
    return version_json_path(vid).is_file()


def fetch_version_json(vid: str) -> dict:
    path = version_json_path(vid)
    entry = _manifest_entry(vid)
    if entry:
        d = Download(entry["url"], path, entry.get("sha1"))
        if needs_download(d):
            download_file(d)
    data = read_json(path)
    if data is None:
        raise RuntimeError(f"Unknown Minecraft version: {vid}")
    return data


def _lib_key(name: str) -> str:
    """group:artifact[:classifier] - the version is ignored so newer ones win."""
    parts = name.split("@")[0].split(":")
    if len(parts) >= 4:
        return f"{parts[0]}:{parts[1]}:{parts[3]}"
    return ":".join(parts[:2])


def _dedupe_libs(libs: list) -> list:
    seen, out = set(), []
    for lib in libs:
        key = _lib_key(lib.get("name", ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(lib)
    return out


def merge_versions(parent: dict, child: dict) -> dict:
    merged = dict(parent)
    for k, v in child.items():
        if k in ("libraries", "arguments", "inheritsFrom"):
            continue
        merged[k] = v
    merged["libraries"] = _dedupe_libs(child.get("libraries", []) + parent.get("libraries", []))
    pa, ca = parent.get("arguments") or {}, child.get("arguments") or {}
    if pa or ca:
        merged["arguments"] = {
            "game": pa.get("game", []) + ca.get("game", []),
            "jvm": pa.get("jvm", []) + ca.get("jvm", []),
        }
    merged["jar"] = child.get("jar") or parent.get("jar") or parent["id"]
    merged.pop("inheritsFrom", None)
    return merged


def load_version(vid: str) -> dict:
    """Load a version JSON, fetching it if needed and resolving inheritsFrom."""
    data = read_json(version_json_path(vid))
    if data is None:
        data = fetch_version_json(vid)
    if data.get("inheritsFrom"):
        parent = load_version(data["inheritsFrom"])
        return merge_versions(parent, data)
    data = dict(data)
    data.setdefault("jar", data["id"])
    return data


def java_component(version: dict) -> str:
    return (version.get("javaVersion") or {}).get("component", "jre-legacy")


# --------------------------------------------------------------------------- #
# Libraries
# --------------------------------------------------------------------------- #
def maven_path(name: str) -> str:
    ext = "jar"
    if "@" in name:
        name, ext = name.split("@", 1)
    parts = name.split(":")
    group, artifact, version = parts[0], parts[1], parts[2]
    classifier = parts[3] if len(parts) > 3 else None
    fname = f"{artifact}-{version}" + (f"-{classifier}" if classifier else "") + f".{ext}"
    return "/".join(group.split(".") + [artifact, version, fname])


def _base(url: Optional[str]) -> str:
    url = url or MOJANG_LIBS
    return url if url.endswith("/") else url + "/"


def resolve_libraries(version: dict):
    """Returns (classpath jars, native jars to extract, downloads)."""
    classpath, natives, downloads = [], [], []
    arch_bits = "64" if IS_64BIT else "32"
    for lib in version.get("libraries", []):
        if not rule_allows(lib.get("rules")):
            continue
        name = lib.get("name", "")
        dl = lib.get("downloads") or {}
        artifact = dl.get("artifact")

        native_key = None
        if "natives" in lib:  # pre-1.19 style natives
            native_key = (lib["natives"].get(current_os()) or "").replace("${arch}", arch_bits) or None

        if artifact:
            p = LIBRARIES / (artifact.get("path") or maven_path(name))
            if artifact.get("url"):
                downloads.append(Download(artifact["url"], p, artifact.get("sha1"), artifact.get("size")))
            classpath.append(p)
            if ":natives-" in name:  # 1.19+ natives are normal libraries
                natives.append(p)
        elif not native_key and name:
            # Maven-style entry (Fabric, Quilt, old Forge)
            rel = maven_path(name)
            p = LIBRARIES / rel
            downloads.append(Download(_base(lib.get("url")) + rel, p, lib.get("sha1"), lib.get("size")))
            classpath.append(p)

        if native_key:
            cls = (dl.get("classifiers") or {}).get(native_key)
            if cls:
                p = LIBRARIES / cls["path"]
                downloads.append(Download(cls["url"], p, cls.get("sha1"), cls.get("size")))
            else:
                rel = maven_path(f"{name}:{native_key}")
                p = LIBRARIES / rel
                downloads.append(Download(_base(lib.get("url")) + rel, p))
            natives.append(p)
    # keep order, drop duplicates
    seen, cp = set(), []
    for p in classpath:
        if str(p) not in seen:
            seen.add(str(p))
            cp.append(p)
    return cp, natives, downloads


def client_downloads(version: dict):
    """Returns (client jar path, downloads for the jar + log4j config)."""
    jar_id = version.get("jar") or version["id"]
    jar = VERSIONS / jar_id / f"{jar_id}.jar"
    downloads = []
    client = (version.get("downloads") or {}).get("client")
    if client:
        downloads.append(Download(client["url"], jar, client.get("sha1"), client.get("size")))
    log = (version.get("logging") or {}).get("client")
    if log and log.get("file"):
        f = log["file"]
        downloads.append(Download(f["url"], ASSETS / "log_configs" / f["id"], f.get("sha1"), f.get("size")))
    return jar, downloads


def logging_argument(version: dict) -> Optional[str]:
    log = (version.get("logging") or {}).get("client")
    if not log or not log.get("file"):
        return None
    path = ASSETS / "log_configs" / log["file"]["id"]
    return log["argument"].replace("${path}", str(path))


# --------------------------------------------------------------------------- #
# Assets
# --------------------------------------------------------------------------- #
def asset_index(version: dict) -> dict:
    idx = version["assetIndex"]
    path = ASSETS / "indexes" / f"{idx['id']}.json"
    d = Download(idx["url"], path, idx.get("sha1"), idx.get("size"))
    if needs_download(d):
        download_file(d)
    return read_json(path)


def asset_downloads(index: dict) -> list:
    out = []
    for obj in index.get("objects", {}).values():
        h = obj["hash"]
        out.append(Download(f"{RESOURCES_URL}{h[:2]}/{h}", ASSETS / "objects" / h[:2] / h, h, obj["size"]))
    return out


def legacy_assets_dir(version: dict, index: dict, game_dir: Path) -> Path:
    """Very old versions want assets copied to readable names. Returns game_assets path."""
    target = None
    if index.get("map_to_resources"):
        target = game_dir / "resources"
    elif index.get("virtual"):
        target = ASSETS / "virtual" / version["assetIndex"]["id"]
    if target is None:
        return ASSETS
    for name, obj in index.get("objects", {}).items():
        dest = target / name
        if dest.exists():
            continue
        src = ASSETS / "objects" / obj["hash"][:2] / obj["hash"]
        if src.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    return target


def install_version(vid: str, progress: Progress = None, threads: int = 16) -> dict:
    """Download everything a version needs except the Java runtime."""
    version = load_version(vid)
    _, dls = client_downloads(version)
    _, _, lib_dls = resolve_libraries(version)
    download_all(dls + lib_dls, progress, "Downloading game files", threads)
    index = asset_index(version)
    download_all(asset_downloads(index), progress, "Downloading assets", threads)
    return version
