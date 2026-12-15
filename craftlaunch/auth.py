"""Microsoft -> Xbox Live -> Minecraft sign-in, using the device-code flow.

You need your own Azure app registration (see README.md). Mojang must also
approve new app IDs before they can reach the Minecraft API.
"""
import threading
import time
from typing import Callable, Optional

from .net import HttpError, get_json, post_form, post_json
from .paths import ACCOUNTS_FILE, read_json, write_json

MS_DEVICE_CODE = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
MS_TOKEN = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
XBL_AUTH = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_AUTH = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE = "https://api.minecraftservices.com/minecraft/profile"
SCOPE = "XboxLive.signin offline_access"

XSTS_ERRORS = {
    2148916233: "This Microsoft account has no Xbox profile yet. Sign in once at xbox.com, then try again.",
    2148916235: "Xbox Live isn't available in this account's country.",
    2148916236: "This account needs adult verification on xbox.com (South Korea).",
    2148916237: "This account needs adult verification on xbox.com (South Korea).",
    2148916238: "This is a child account. An adult must add it to a Microsoft Family group first.",
}

_lock = threading.Lock()


class AuthError(Exception):
    pass


# --------------------------------------------------------------------------- #
# Microsoft OAuth
# --------------------------------------------------------------------------- #
def start_device_code(client_id: str) -> dict:
    try:
        return post_form(MS_DEVICE_CODE, {"client_id": client_id, "scope": SCOPE})
    except HttpError as e:
        detail = (e.json() or {}).get("error_description", e.body[:300])
        raise AuthError(f"Microsoft rejected the sign-in request. Check the Azure client ID.\n\n{detail}")


def poll_device_code(client_id: str, dc: dict, cancel: Optional[threading.Event] = None) -> dict:
    interval = int(dc.get("interval", 5))
    deadline = time.time() + int(dc.get("expires_in", 900))
    while time.time() < deadline:
        if cancel is not None:
            if cancel.wait(interval):
                raise AuthError("Sign-in cancelled.")
        else:
            time.sleep(interval)
        try:
            return post_form(MS_TOKEN, {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": client_id,
                "device_code": dc["device_code"],
            })
        except HttpError as e:
            err = (e.json() or {}).get("error")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 5
                continue
            if err == "authorization_declined":
                raise AuthError("Sign-in was declined.")
            if err in ("expired_token", "bad_verification_code"):
                break
            raise AuthError(f"Microsoft sign-in failed: {e.body[:300]}")
    raise AuthError("The sign-in code expired. Please try again.")


def refresh_ms(client_id: str, refresh_token: str) -> dict:
    return post_form(MS_TOKEN, {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": refresh_token,
        "scope": SCOPE,
    })


# --------------------------------------------------------------------------- #
# Xbox Live + Minecraft
# --------------------------------------------------------------------------- #
def ms_to_minecraft(ms_access_token: str) -> dict:
    xbl = post_json(XBL_AUTH, {
        "Properties": {
            "AuthMethod": "RPS",
            "SiteName": "user.auth.xboxlive.com",
            "RpsTicket": f"d={ms_access_token}",
        },
        "RelyingParty": "http://auth.xboxlive.com",
        "TokenType": "JWT",
    })
    uhs = xbl["DisplayClaims"]["xui"][0]["uhs"]

    try:
        xsts = post_json(XSTS_AUTH, {
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl["Token"]]},
            "RelyingParty": "rp://api.minecraftservices.com/",
            "TokenType": "JWT",
        })
    except HttpError as e:
        code = (e.json() or {}).get("XErr")
        raise AuthError(XSTS_ERRORS.get(code, f"Xbox Live sign-in failed (XErr {code})."))

    try:
        mc = post_json(MC_LOGIN, {"identityToken": f"XBL3.0 x={uhs};{xsts['Token']}"})
    except HttpError as e:
        if e.status == 403:
            raise AuthError(
                "Minecraft refused this Azure app. New app IDs have to be approved by Mojang "
                "before they can sign in. Apply at https://aka.ms/mce-reviewappid and try "
                "again once it's approved.")
        raise AuthError(f"Minecraft sign-in failed ({e.status}).")

    try:
        profile = get_json(MC_PROFILE, headers={"Authorization": f"Bearer {mc['access_token']}"})
    except HttpError as e:
        if e.status == 404:
            raise AuthError("This Microsoft account doesn't own Minecraft: Java Edition "
                            "(or hasn't picked a username yet at minecraft.net).")
        raise AuthError(f"Couldn't load the Minecraft profile ({e.status}).")

    return {
        "uuid": profile["id"],
        "name": profile["name"],
        "mc_access_token": mc["access_token"],
        "mc_expires_at": time.time() + int(mc.get("expires_in", 86400)),
    }


# --------------------------------------------------------------------------- #
# Account storage
# --------------------------------------------------------------------------- #
def load_store() -> dict:
    store = read_json(ACCOUNTS_FILE) or {}
    store.setdefault("active", None)
    store.setdefault("accounts", {})
    return store


def save_store(store: dict) -> None:
    write_json(ACCOUNTS_FILE, store)


def list_accounts() -> list:
    return list(load_store()["accounts"].values())


def get_active() -> Optional[dict]:
    store = load_store()
    return store["accounts"].get(store.get("active") or "")


def set_active(uuid: str) -> None:
    with _lock:
        store = load_store()
        if uuid in store["accounts"]:
            store["active"] = uuid
            save_store(store)


def remove_account(uuid: str) -> None:
    with _lock:
        store = load_store()
        store["accounts"].pop(uuid, None)
        if store.get("active") == uuid:
            store["active"] = next(iter(store["accounts"]), None)
        save_store(store)


def _store_account(account: dict) -> dict:
    with _lock:
        store = load_store()
        store["accounts"][account["uuid"]] = account
        store["active"] = account["uuid"]
        save_store(store)
    return account


def sign_in(client_id: str, on_code: Callable[[dict], None],
            cancel: Optional[threading.Event] = None) -> dict:
    """Full interactive sign-in. on_code receives the device-code response
    (user_code, verification_uri) so the UI can show it."""
    if not client_id:
        raise AuthError("Set your Azure client ID in Settings first.")
    dc = start_device_code(client_id)
    on_code(dc)
    ms = poll_device_code(client_id, dc, cancel)
    account = ms_to_minecraft(ms["access_token"])
    account["ms_refresh_token"] = ms.get("refresh_token")
    return _store_account(account)


def ensure_fresh(client_id: str, account: dict) -> dict:
    """Return the account with a valid Minecraft token, refreshing silently if needed."""
    if account.get("mc_expires_at", 0) - 300 > time.time():
        return account
    if not account.get("ms_refresh_token") or not client_id:
        raise AuthError("Your sign-in has expired. Please sign in again.")
    try:
        ms = refresh_ms(client_id, account["ms_refresh_token"])
    except HttpError:
        raise AuthError("Your sign-in has expired. Please sign in again.")
    fresh = ms_to_minecraft(ms["access_token"])
    fresh["ms_refresh_token"] = ms.get("refresh_token") or account["ms_refresh_token"]
    return _store_account(fresh)
