"""Turns an instance + account into a running Minecraft process."""
import os
import re
import shlex
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, List

from . import instances, loaders, versions
from .java import ensure_runtime, java_executable
from .net import Progress, download_all
from .paths import APP_NAME, ASSETS, LAUNCHER_VERSION, LIBRARIES, VERSIONS

CREATE_NO_WINDOW = 0x08000000 if sys.platform.startswith("win") else 0
_PLACEHOLDER = re.compile(r"\$\{(\w+)\}")


def extract_natives(jars: List[Path], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for jar in jars:
        if not jar.is_file():
            continue
        with zipfile.ZipFile(jar) as z:
            for info in z.infolist():
                n = info.filename
                if info.is_dir() or n.startswith("META-INF/"):
                    continue
                if not n.lower().endswith((".dll", ".so", ".dylib", ".jnilib")):
                    continue
                target = dest / Path(n).name  # flatten; also blocks zip-slip paths
                if target.exists():
                    continue
                with z.open(info) as src, open(target, "wb") as out:
                    out.write(src.read())


def _expand(args, features) -> list:
    out = []
    for a in args:
        if isinstance(a, str):
            out.append(a)
        elif versions.rule_allows(a.get("rules"), features):
            v = a.get("value")
            out.extend(v if isinstance(v, list) else [v])
    return out


def build_command(inst: dict, version: dict, account: dict, client_id: str,
                  java: Path, classpath: List[Path], natives_dir: Path, game_assets: Path) -> list:
    width, height = inst.get("width"), inst.get("height")
    features = {"is_demo_user": False, "has_custom_resolution": bool(width and height)}

    if "arguments" in version:
        jvm = _expand(version["arguments"].get("jvm", []), features)
        game = _expand(version["arguments"].get("game", []), features)
    else:  # pre-1.13
        jvm = ["-Djava.library.path=${natives_directory}", "-cp", "${classpath}"]
        game = version.get("minecraftArguments", "").split()
        if width and height:
            game += ["--width", "${resolution_width}", "--height", "${resolution_height}"]

    values = {
        "auth_player_name": account["name"],
        "auth_uuid": account["uuid"],
        "auth_access_token": account["mc_access_token"],
        "auth_session": f"token:{account['mc_access_token']}:{account['uuid']}",
        "auth_xuid": "0",
        "clientid": client_id or "",
        "user_type": "msa",
        "user_properties": "{}",
        "version_name": version["id"],
        "version_type": version.get("type", "release"),
        "game_directory": str(instances.game_dir(inst)),
        "assets_root": str(ASSETS),
        "game_assets": str(game_assets),
        "assets_index_name": version["assetIndex"]["id"],
        "natives_directory": str(natives_dir),
        "library_directory": str(LIBRARIES),
        "classpath": os.pathsep.join(str(p) for p in classpath),
        "classpath_separator": os.pathsep,
        "launcher_name": APP_NAME,
        "launcher_version": LAUNCHER_VERSION,
        "resolution_width": str(width or ""),
        "resolution_height": str(height or ""),
    }

    def sub(s: str) -> str:
        return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), s)

    cmd = [str(java), f"-Xmx{int(inst.get('memory_mb') or 4096)}M", "-Xms512M"]
    if inst.get("jvm_args"):
        # posix=False keeps Windows backslashes; then drop the wrapping quotes.
        cmd += [t[1:-1] if len(t) > 1 and t[0] == t[-1] == '"' else t
                for t in shlex.split(inst["jvm_args"], posix=False)]
    cmd += [sub(a) for a in jvm]
    log_arg = versions.logging_argument(version)
    if log_arg:
        cmd.append(log_arg)
    cmd.append(version["mainClass"])
    cmd += [sub(a) for a in game]
    return cmd


def prepare_and_launch(inst: dict, account: dict, client_id: str, progress: Progress,
                       log: Callable[[str], None], threads: int = 16) -> subprocess.Popen:
    # 1. Version / loader
    vid = inst.get("version_id")
    if not vid or not versions.is_installed(vid):
        vid = loaders.install(inst["loader"], inst["mc_version"], inst.get("loader_version"),
                              progress, log, threads)
        inst["version_id"] = vid
        instances.save_instance(inst)
    version = versions.load_version(vid)
    gdir = instances.game_dir(inst)
    gdir.mkdir(parents=True, exist_ok=True)

    # 2. Game files
    jar, dls = versions.client_downloads(version)
    classpath, native_jars, lib_dls = versions.resolve_libraries(version)
    download_all(dls + lib_dls, progress, "Downloading game files", threads)
    index = versions.asset_index(version)
    download_all(versions.asset_downloads(index), progress, "Downloading assets", threads)
    game_assets = versions.legacy_assets_dir(version, index, gdir)

    # 3. Java
    component = versions.java_component(version)
    ensure_runtime(component, progress, threads)
    java = java_executable(component, console=False)

    # 4. Natives
    natives_dir = VERSIONS / vid / "natives"
    extract_natives(native_jars, natives_dir)

    if jar.is_file() and jar not in classpath:
        classpath.append(jar)

    cmd = build_command(inst, version, account, client_id, java, classpath, natives_dir, game_assets)
    shown = " ".join(cmd).replace(account["mc_access_token"], "********")
    log(f"Launching: {shown[:600]}{' ...' if len(shown) > 600 else ''}")
    if progress:
        progress(1, 1, f"Starting Minecraft {inst['mc_version']}")

    inst["last_played"] = time.time()
    instances.save_instance(inst)
    return subprocess.Popen(cmd, cwd=str(gdir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace",
                            creationflags=CREATE_NO_WINDOW)


# --------------------------------------------------------------------------- #
# Mojang's log4j config prints XML to the console; turn it back into text.
# --------------------------------------------------------------------------- #
_ATTR = re.compile(r'(\w+)="([^"]*)"')


class LogParser:
    def __init__(self):
        self.in_event = False
        self.in_cdata = False
        self.meta = ""
        self.buf: List[str] = []

    def feed(self, line: str) -> List[str]:
        s = line.rstrip("\r\n")
        if not self.in_event:
            if s.lstrip().startswith("<log4j:Event"):
                attrs = dict(_ATTR.findall(s))
                ts = attrs.get("timestamp", "")
                t = time.strftime("%H:%M:%S", time.localtime(int(ts) / 1000)) if ts.isdigit() else ""
                self.meta = f"[{t}] [{attrs.get('thread', '?')}/{attrs.get('level', '?')}]"
                self.in_event, self.buf = True, []
                return []
            return [s]
        if s.strip() == "</log4j:Event>":
            self.in_event = self.in_cdata = False
            return [f"{self.meta}: " + "\n".join(self.buf).strip("\n")]
        if "<![CDATA[" in s:
            s = s.split("<![CDATA[", 1)[1]
            self.in_cdata = True
        if self.in_cdata:
            if "]]>" in s:
                s = s.split("]]>", 1)[0]
                self.in_cdata = False
            self.buf.append(s)
        return []
