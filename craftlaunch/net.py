"""HTTP helpers and a parallel, checksum-verified downloader (stdlib only)."""
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from .paths import APP_NAME, LAUNCHER_VERSION

USER_AGENT = f"{APP_NAME.replace(' ', '')}/{LAUNCHER_VERSION}"

Progress = Optional[Callable[[int, int, str], None]]


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str):
        super().__init__(f"HTTP {status} from {url}")
        self.status = status
        self.url = url
        self.body = body

    def json(self):
        try:
            return json.loads(self.body)
        except ValueError:
            return None


def request(url, data=None, headers=None, method=None, timeout=30) -> bytes:
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise HttpError(e.code, url, body) from None


def get_json(url, headers=None):
    return json.loads(request(url, headers=headers))


def post_json(url, payload, headers=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    h.update(headers or {})
    return json.loads(request(url, data=json.dumps(payload).encode(), headers=h, method="POST"))


def post_form(url, fields: dict):
    h = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    data = urllib.parse.urlencode(fields).encode()
    return json.loads(request(url, data=data, headers=h, method="POST"))


@dataclass
class Download:
    url: str
    path: Path
    sha1: Optional[str] = None
    size: Optional[int] = None


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def needs_download(d: Download) -> bool:
    """Cheap check: missing or wrong size. Hashes are verified while downloading."""
    p = Path(d.path)
    if not p.is_file():
        return True
    if d.size is not None and p.stat().st_size != d.size:
        return True
    return False


def download_file(d: Download, retries: int = 3) -> None:
    path = Path(d.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    last_error = None
    for attempt in range(retries):
        try:
            h = hashlib.sha1()
            req = urllib.request.Request(d.url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as out:
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
            if d.sha1 and h.hexdigest() != d.sha1.lower():
                raise IOError("checksum mismatch")
            os.replace(tmp, path)
            return
        except Exception as e:  # network hiccup, bad hash, etc.
            last_error = e
            time.sleep(1 + attempt)
    try:
        tmp.unlink()
    except OSError:
        pass
    raise IOError(f"Could not download {d.url}: {last_error}")


def download_all(downloads: Iterable[Download], progress: Progress = None,
                 label: str = "Downloading", threads: int = 16) -> None:
    seen = set()
    todo = []
    for d in downloads:
        key = str(Path(d.path)).lower()
        if key in seen:
            continue
        seen.add(key)
        if needs_download(d):
            todo.append(d)
    total = len(todo)
    if not total:
        return
    if progress:
        progress(0, total, f"{label} (0/{total})")
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, threads)) as ex:
        futures = [ex.submit(download_file, d) for d in todo]
        try:
            for f in as_completed(futures):
                f.result()
                done += 1
                if progress:
                    progress(done, total, f"{label} ({done}/{total})")
        except BaseException:
            for f in futures:
                f.cancel()
            raise
