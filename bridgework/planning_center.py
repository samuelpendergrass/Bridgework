"""Read service plans from Planning Center Services.

Sign-in: each person signs in with their own Planning Center account (OAuth 2 with PKCE).
Bridgework is registered with Planning Center as a *public* OAuth application: it runs on the
Mac with no server of its own, so it has no client secret, only the Client ID below (which
isn't secret). Each sign-in proves itself with a one-time PKCE code instead, as Planning
Center requires for public apps. The access and refresh tokens are kept in that Mac's
Keychain (service "Bridgework Planning Center sign-in"); access tokens last 2 hours and are
refreshed by themselves, and a refresh token is honoured for up to 90 days.

Tokens are never written to the repo, the library or the shared drive.

READ ONLY: Bridgework never changes anything in Planning Center. This
client can only send GET requests to api.planningcenteronline.com; anything
else is refused before it leaves the Mac (see _send). The one exception is
signing in itself: a POST to the OAuth token address, which reads nothing
and changes nothing in the church's data (see _token_post).
Only Python's standard library is used.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import html
import json
import time
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

API = "https://api.planningcenteronline.com/services/v2"
KEYCHAIN_SERVICE = "Bridgework Planning Center"         # an old Personal Access Token; only ever removed now
KEYCHAIN_OAUTH = "Bridgework Planning Center sign-in"
# names before the renames, newest first: an item saved under one is still found
OLD_KEYCHAIN = {KEYCHAIN_SERVICE: ("StemBridge Planning Center", "Tracks Builder Planning Center"),
                KEYCHAIN_OAUTH: ("StemBridge Planning Center sign-in", "Tracks Builder Planning Center sign-in")}
OAUTH_AUTHORIZE = "https://api.planningcenteronline.com/oauth/authorize"
OAUTH_TOKEN = "https://api.planningcenteronline.com/oauth/token"
SCOPE = "services"
# Bridgework's public OAuth application in Planning Center. A Client ID isn't a secret.
CLIENT_ID = "9a241bafcaf8968042625e8e42e8013d190f04f5d130235d95c7fe527e7a1cb7"
USER_AGENT = "Bridgework (https://github.com/samuelpendergrass/bridgework)"


class NotSignedIn(Exception):
    pass


class WriteRefused(Exception):
    """Raised if any code tries to change something in Planning Center."""


# --- credentials --------------------------------------------------------------

def _keychain(*args: str) -> subprocess.CompletedProcess:
    r = subprocess.run(["security", *args], capture_output=True, text=True)
    # an item saved before the app was renamed is found under its old name too
    if r.returncode != 0 and args and args[0] == "find-generic-password" and "-s" in args:
        i = list(args).index("-s") + 1
        olds = OLD_KEYCHAIN.get(args[i], ()) if i < len(args) else ()
        for old in ((olds,) if isinstance(olds, str) else olds):
            r = subprocess.run(["security", *args[:i], old, *args[i + 1:]], capture_output=True, text=True)
            if r.returncode == 0:
                break
    return r


# --- signing in with a Planning Center account (OAuth 2) -----------------------------

def load_oauth() -> Optional[dict]:
    """This Mac's sign-in: {access_token, refresh_token, expires_at, name, org}, or None."""
    try:
        r = _keychain("find-generic-password", "-s", KEYCHAIN_OAUTH, "-w")
    except FileNotFoundError:   # not a Mac
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    try:
        d = json.loads(r.stdout.strip())
        return d if isinstance(d, dict) and d.get("access_token") else None
    except ValueError:
        return None


def save_oauth(tok: dict) -> None:
    _keychain("delete-generic-password", "-s", KEYCHAIN_OAUTH)
    r = _keychain("add-generic-password", "-s", KEYCHAIN_OAUTH, "-a", "oauth", "-w", json.dumps(tok), "-U")
    if r.returncode != 0:
        raise RuntimeError(f"couldn't save to the Keychain: {r.stderr.strip()}")


def clear_oauth() -> None:
    try:
        _keychain("delete-generic-password", "-s", KEYCHAIN_OAUTH)
    except FileNotFoundError:
        pass


def pkce_pair() -> Tuple[str, str]:
    """A one-time (code_verifier, code_challenge) for one sign-in (RFC 7636, S256).
    The verifier is 86 unreserved URL characters; the challenge is its SHA-256, base64url without padding."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")
    return verifier, challenge


def authorize_url(redirect_uri: str, state: str, challenge: str) -> str:
    return OAUTH_AUTHORIZE + "?" + urllib.parse.urlencode(
        {"client_id": CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
         "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})


def _token_post(fields: dict, opener=None) -> dict:
    """The only request that isn't a GET: to Planning Center's token address, nowhere else."""
    req = urllib.request.Request(OAUTH_TOKEN, method="POST", data=urllib.parse.urlencode(fields).encode(),
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    if req.full_url != OAUTH_TOKEN or req.get_method() != "POST":
        raise WriteRefused("refused: not Planning Center's sign-in address")
    if opener is None:
        context = _ssl_context()
        opener = lambda r: urllib.request.urlopen(r, context=context, timeout=30)  # noqa: E731
    try:
        with opener(req) as resp:
            got = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise NotSignedIn(f"Planning Center didn't accept the sign-in ({e.code}). Sign in again.") from e
    except urllib.error.URLError as e:
        raise ConnectionError(f"couldn't reach Planning Center: {e.reason}") from e
    if not got.get("access_token"):
        raise NotSignedIn("Planning Center didn't send a sign-in token. Sign in again.")
    got["expires_at"] = time.time() + float(got.get("expires_in") or 7200)
    return got


def exchange_code(code: str, redirect_uri: str, verifier: str, opener=None) -> dict:
    """The code from the callback, plus this sign-in's PKCE verifier, for tokens. No client secret."""
    return _token_post({"grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID,
                        "code_verifier": verifier, "redirect_uri": redirect_uri}, opener)


def refresh_oauth(tok: dict, opener=None) -> dict:
    """A new access token from the refresh token; saved to the Keychain."""
    if not tok.get("refresh_token"):
        raise NotSignedIn("Your Planning Center sign-in has run out. Sign in again in Settings > Profile.")
    new = _token_post({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                       "client_id": CLIENT_ID}, opener)
    keep = {k: tok[k] for k in ("name", "org", "person_id") if k in tok}
    new = dict(keep, **{k: new[k] for k in ("access_token", "refresh_token", "expires_at") if k in new})
    new.setdefault("refresh_token", tok.get("refresh_token"))
    save_oauth(new)
    return new


def forget_old_token() -> None:
    """Remove a Personal Access Token saved by an older Bridgework (no longer used)."""
    try:
        _keychain("delete-generic-password", "-s", KEYCHAIN_SERVICE)
    except FileNotFoundError:
        pass


# --- HTTP ----------------------------------------------------------------------

def _ssl_context() -> ssl.SSLContext:
    """Python from python.org on a Mac ships without trusted certificates until
    "Install Certificates.command" is run. Fall back to the Mac's own root
    certificates so sign-in works either way."""
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0) == 0 and sys.platform == "darwin":
        roots = subprocess.run(["security", "find-certificate", "-a", "-p",
                                "/System/Library/Keychains/SystemRootCertificates.keychain"],
                               capture_output=True, text=True).stdout
        if roots:
            ctx.load_verify_locations(cadata=roots)
    return ctx


class Client:
    def __init__(self, opener=None, oauth: dict = None):
        self._tok = oauth or load_oauth()
        if not self._tok:
            raise NotSignedIn("Not signed in to Planning Center. Sign in in Settings > Profile.")
        if opener is None:
            context = _ssl_context()
            opener = lambda req: urllib.request.urlopen(req, context=context, timeout=30)  # noqa: E731
        self._open = opener

    def _authorization(self, renew: bool = False) -> str:
        if renew or float(self._tok.get("expires_at") or 0) < time.time() + 60:
            self._tok = refresh_oauth(self._tok)
        return "Bearer " + self._tok["access_token"]

    def get(self, path_or_url: str, **params) -> dict:
        url = path_or_url if path_or_url.startswith("http") else API + path_or_url
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        for attempt in (0, 1):
            req = urllib.request.Request(url, method="GET",
                                         headers={"Authorization": self._authorization(renew=attempt == 1),
                                                  "User-Agent": USER_AGENT, "Accept": "application/json"})
            try:
                with self._send(req) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    continue                  # the access token ran out early: refresh once and try again
                if e.code == 401:
                    raise NotSignedIn("Planning Center didn't accept your sign-in. Sign in again in "
                                      "Settings > Profile.") from e
                return self._raise_http(e)
            except urllib.error.URLError as e:
                raise ConnectionError(f"couldn't reach Planning Center: {e.reason}") from e

    def _raise_http(self, e):
        if e.code == 401:
            raise NotSignedIn("Planning Center didn't accept your sign-in. Sign in again in "
                              "Settings > Profile.") from e
        raise e

    def me(self) -> dict:
        """Who is signed in, and to which church: {"name", "person_id", "org"}."""
        person = self.get("/me").get("data") or {}
        a = person.get("attributes") or {}
        name = a.get("full_name") or " ".join(x for x in (a.get("first_name"), a.get("last_name")) if x)
        try:
            org = ((self.get(API).get("data") or {}).get("attributes") or {}).get("name") or ""
        except Exception:                   # the church's name is only for showing
            org = ""
        return {"name": name or "Someone", "person_id": str(person.get("id") or ""), "org": org}

    def _send(self, req: urllib.request.Request):
        # The one place requests leave the Mac: reads only, and only to Planning Center.
        if req.get_method() != "GET" or req.data is not None:
            raise WriteRefused(f"refused {req.get_method()} {req.full_url}: Bridgework is read-only "
                               "in Planning Center")
        if urllib.parse.urlsplit(req.full_url).hostname != "api.planningcenteronline.com":
            raise WriteRefused(f"refused request to {req.full_url}: not Planning Center")
        return self._open(req)

    def all(self, path: str, **params) -> Iterator[Tuple[dict, Dict[Tuple[str, str], dict]]]:
        """Every record across pages, with the `included` records indexed by (type, id)."""
        page = self.get(path, per_page=100, **params)
        while True:
            included = {(r["type"], r["id"]): r for r in page.get("included", [])}
            for record in page.get("data", []):
                yield record, included
            nxt = page.get("links", {}).get("next")
            if not nxt:
                return
            page = self.get(nxt)


# --- the parts of a plan Bridgework uses ------------------------------------

@dataclass
class ServiceType:
    id: str
    name: str
    folder_id: str = ""           # the Planning Center folder it sits in ("" = top level)


@dataclass
class Folder:
    id: str
    name: str
    parent_id: str = ""


_MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
                "october", "november", "december"]


def short_dates(dates: str, iso: str = "") -> str:
    """Planning Center's dates text ("November 21 & 22, 2026", "Sat Nov 21", "Nov 21–22") as
    month (3 letters) and day or day–day: "Nov 21–22". Days that don't run on are listed
    ("Nov 21, 28"). Falls back to the plan's sort date, then to the text as it was."""
    month, found = None, []
    for tok in re.findall(r"[A-Za-z]{3,9}|\d+", dates or ""):
        if tok.isalpha():
            hit = [i for i, n in enumerate(_MONTH_NAMES, 1) if n.startswith(tok.lower())]
            if hit:
                month = hit[0]
        elif month and 1 <= int(tok) <= 31:
            found.append((month, int(tok)))
    if not found:
        m = re.match(r"(\d{4})-(\d\d)-(\d\d)", iso or "")
        if not m:
            return dates or ""
        found = [(int(m.group(2)), int(m.group(3)))]
    groups: dict = {}
    for mo, d in found:
        groups.setdefault(mo, set()).add(d)
    names = [n[:3].title() for n in _MONTH_NAMES]
    parts = []
    for mo, days in groups.items():
        days = sorted(days)
        run = days[-1] - days[0] == len(days) - 1
        parts.append((mo, f"{names[mo - 1]} {days[0]}" + (f"–{days[-1]}" if len(days) > 1 and run else
                                                           "".join(f", {d}" for d in days[1:]))))
    keys = list(groups)
    if len(keys) == 2 and (keys[1] - keys[0]) % 12 == 1 and max(groups[keys[0]]) >= 28 and min(groups[keys[1]]) <= 3:
        return f"{names[keys[0] - 1]} {max(groups[keys[0]])}–{names[keys[1] - 1]} {min(groups[keys[1]])}"
    return ", ".join(t for _, t in parts)


def plan_days(dates: str, iso: str = "") -> List[str]:
    """Every day a plan runs, as ISO dates, from its dates text ("November 21 & 22, 2026", "Nov 21–22",
    "Nov 21, 28", "Dec 31–Jan 1") and its sort date (the year, and the day when the text has none). A Saturday
    and Sunday plan gives both days, so a Sunday-only plan can be matched with it."""
    import datetime as _dt
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", iso or "")
    first = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    month, out, last = None, [], None
    for tok in re.findall(r"[A-Za-z]{3,9}|\d+|[–-]", dates or ""):
        if tok in "–-":
            last = ("range", last)
            continue
        if tok.isalpha():
            hit = [i for i, n in enumerate(_MONTH_NAMES, 1) if n.startswith(tok.lower())]
            if hit:
                month = hit[0]
            continue
        if not month or not 1 <= int(tok) <= 31 or len(tok) == 4:
            continue
        day = (month, int(tok))
        if isinstance(last, tuple) and last[0] == "range" and last[1]:
            out.append(("to", day))
        else:
            out.append(day)
        last = day
    if first is None:
        return []
    days, prev = [], None

    def at(mo, d):
        y = first.year + (1 if mo < first.month else 0)
        try:
            return _dt.date(y, mo, d)
        except ValueError:
            return None
    for x in out:
        if x[0] == "to" and prev:
            end = at(*x[1])
            while end and prev < end:
                prev = prev + _dt.timedelta(days=1)
                days.append(prev)
            continue
        prev = at(*x)
        if prev:
            days.append(prev)
    days = sorted(set(days) | {first})
    return [d.isoformat() for d in days]


@dataclass
class Plan:
    id: str
    service_type_id: str
    title: str
    dates: str
    sort_date: str
    series: str = ""


@dataclass
class Item:
    id: str
    position: int                 # 1, 2, 3 ... in service order
    kind: str                     # song, header, media, item
    title: str
    length: int = 0               # seconds
    song_id: str = ""
    arrangement_id: str = ""
    arrangement: str = ""
    sequence: List[str] = field(default_factory=list)   # the arrangement's section order
    bpm: Optional[float] = None
    meter: str = ""
    key: str = ""                 # key chosen for this service (e.g. "Ab")
    service_position: str = ""    # Planning Center's "pre", "during" or "post" (service); "" when not known

    @property
    def is_song(self) -> bool:
        return self.kind == "song"


def _parent_id(record: dict) -> str:
    data = (record.get("relationships", {}).get("parent", {}) or {}).get("data")
    return data["id"] if data and data.get("type") == "Folder" else ""


def service_types(client: Client) -> List[ServiceType]:
    return [ServiceType(r["id"], r["attributes"]["name"], _parent_id(r)) for r, _ in client.all("/service_types")]


_FOLDERS: Dict[str, Tuple[float, List["Folder"]]] = {}
FOLDERS_FOR = 120.0        # seconds a fetched folder list is reused (plans, auto-add)


def forget_folders() -> None:
    _FOLDERS.clear()


FOLDER_ERRORS: List[str] = []       # what went wrong asking for subfolders last time (shown in the Library's + list)


def folders(client: Client, fresh: bool = False) -> List[Folder]:
    """The folders service types are organized in, in Planning Center, subfolders included.
    /folders may list only the top level, so each folder's own subfolders are asked for too
    (/folders/<id>/folders, one at a time). Kept for a couple of minutes."""
    import logging
    import time
    log = logging.getLogger("bridgework")
    key = "folders"
    got = _FOLDERS.get(key)
    if got and not fresh and time.time() - got[0] < FOLDERS_FOR:
        return list(got[1])
    found = {}
    for r, _ in client.all("/folders"):
        found[r["id"]] = Folder(r["id"], r["attributes"].get("name") or "", _parent_id(r))
    top = len(found)
    errors: List[str] = []
    todo, asked = list(found), set()
    while todo:
        fid = todo.pop(0)
        if fid in asked:
            continue
        asked.add(fid)
        try:
            sub = [Folder(r["id"], r["attributes"].get("name") or "", _parent_id(r) or fid)
                   for r, _ in client.all(f"/folders/{fid}/folders")]
        except NotSignedIn:
            raise
        except Exception as e:            # leave this folder's subfolders out rather than fail the list
            code = getattr(e, "code", None)
            errors.append(f"{found[fid].name} ({('HTTP ' + str(code)) if code else e})")
            continue
        for f in sub:
            if f.id not in found:
                found[f.id] = f
                todo.append(f.id)
            elif not found[f.id].parent_id:
                found[f.id].parent_id = fid
    log.info("Planning Center folders: %d listed, %d more found inside them%s", top, len(found) - top,
             ("; couldn't read subfolders of " + "; ".join(errors)) if errors else "")
    FOLDER_ERRORS[:] = errors
    out = list(found.values())
    _FOLDERS.clear()
    _FOLDERS[key] = (time.time(), out)
    return list(out)


def folder_paths(found: List[Folder]) -> Dict[str, str]:
    """Folder id -> its full name, parents first ("Campus A / Weekend")."""
    by_id = {f.id: f for f in found}
    out = {}
    for f in found:
        names, cur, seen = [], f, set()
        while cur and cur.id not in seen:
            seen.add(cur.id)
            names.append(cur.name)
            cur = by_id.get(cur.parent_id)
        out[f.id] = " / ".join(reversed(names))
    return out


def plans(client: Client, service_type_id: str, when: str = "future") -> List[Plan]:
    out = []
    for r, inc in client.all(f"/service_types/{service_type_id}/plans", filter=when, include="series"):
        a = r["attributes"]
        s = (r.get("relationships", {}).get("series", {}) or {}).get("data")
        series = inc.get(("Series", s["id"]), {}).get("attributes", {}).get("title", "") if s else ""
        out.append(Plan(r["id"], service_type_id, a.get("title") or "", a.get("dates") or "",
                        a.get("sort_date") or "", series or a.get("series_title") or ""))
    return out


def past_plans(client: Client, service_type_id: str, limit: int = 40) -> List[Plan]:
    """The most recent past plans of a service type, newest first (one page: no need to read years of them)."""
    page = client.get(f"/service_types/{service_type_id}/plans", filter="past", order="-sort_date",
                      per_page=max(1, min(int(limit), 100)), include="series")
    included = {(r["type"], r["id"]): r for r in page.get("included", [])}
    out = []
    for r in page.get("data", []):
        a = r["attributes"]
        s = (r.get("relationships", {}).get("series", {}) or {}).get("data")
        series = included.get(("Series", s["id"]), {}).get("attributes", {}).get("title", "") if s else ""
        out.append(Plan(r["id"], service_type_id, a.get("title") or "", a.get("dates") or "",
                        a.get("sort_date") or "", series or a.get("series_title") or ""))
    return sorted(out, key=lambda p: p.sort_date, reverse=True)


def _related(record: dict, name: str, included: dict) -> Optional[dict]:
    data = (record.get("relationships", {}).get(name, {}) or {}).get("data")
    return included.get((data["type"], data["id"])) if data else None


def plan_items(client: Client, service_type_id: str, plan_id: str) -> List[Item]:
    items = []
    path = f"/service_types/{service_type_id}/plans/{plan_id}/items"
    for r, inc in client.all(path, include="song,arrangement,key", order="sequence"):
        a = r["attributes"]
        it = Item(r["id"], len(items) + 1, a.get("item_type") or "item", a.get("title") or "",
                  a.get("length") or 0)
        it.service_position = a.get("service_position") or ""
        song = _related(r, "song", inc)
        arr = _related(r, "arrangement", inc)
        key = _related(r, "key", inc)
        if song:
            it.song_id = song["id"]
            it.title = song["attributes"].get("title") or it.title
        if arr:
            aa = arr["attributes"]
            it.arrangement_id, it.arrangement = arr["id"], aa.get("name") or ""
            it.sequence = list(aa.get("sequence") or [])
            it.bpm = aa.get("bpm")
            it.meter = aa.get("meter") or ""
        if key:
            ka = key["attributes"]
            it.key = ka.get("starting_key") or ka.get("name") or ""
        it.key = a.get("key_name") or it.key
        items.append(it)
    return items


def plan_info(client: Client, service_type_id: str, plan_id: str) -> Tuple[str, Plan]:
    """(service type name, plan)."""
    st = client.get(f"/service_types/{service_type_id}")["data"]["attributes"].get("name", "")
    r = client.get(f"/service_types/{service_type_id}/plans/{plan_id}")["data"]
    a = r["attributes"]
    return st, Plan(r["id"], service_type_id, a.get("title") or "", a.get("dates") or "",
                    a.get("sort_date") or "", a.get("series_title") or "")


def arrangement_text(client: Client, song_id: str, arrangement_id: str) -> Dict[str, str]:
    """The text attributes Planning Center has for an arrangement (lyrics, chord chart ...)."""
    a = client.get(f"/songs/{song_id}/arrangements/{arrangement_id}")["data"]["attributes"]
    return {k: v for k, v in a.items() if isinstance(v, str) and len(v) > 40}


def song_arrangements(client: Client, song_id: str) -> List[dict]:
    """Every arrangement Planning Center has for a song: id, name, sequence, bpm."""
    out = []
    for r, _ in client.all(f"/songs/{song_id}/arrangements"):
        a = r["attributes"]
        out.append({"id": r["id"], "name": a.get("name") or "", "sequence": list(a.get("sequence") or []),
                    "bpm": a.get("bpm")})
    return out


def songs(client: Client) -> List[dict]:
    """Every song in the church's Planning Center: id, title, and when it was last in a plan, past or to come ("" when not said)."""
    return [{"id": r["id"], "title": r["attributes"].get("title") or "", "last": r["attributes"].get("last_scheduled_at") or ""} for r, _ in client.all("/songs")]


def _rel_id(record: dict, name: str) -> str:
    return str((((record.get("relationships") or {}).get(name) or {}).get("data") or {}).get("id") or "")


def plans_before(client: Client, service_type_id: str, before: str) -> List[Plan]:
    """A service type's plans up to a time, latest first (one page). A song's own song_schedules are only the ones to come."""
    page = lambda **how: [Plan(r["id"], str(service_type_id), r["attributes"].get("title") or "", r["attributes"].get("dates") or "", r["attributes"].get("sort_date") or "")
                          for r in client.get(f"/service_types/{service_type_id}/plans", order="-sort_date", per_page=100, **how).get("data", [])]
    try:
        out = page(filter="before", before=before)
    except urllib.error.HTTPError as e:
        if e.code not in (400, 422):
            raise
        out = []
    out = out or page(filter="past")
    return [p for p in out if p.sort_date and p.sort_date <= before]


def _plain_text(page: str) -> str:
    """What an item's Details say, a line to each line."""
    page = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|h\d|tr)>", "\n", page)
    lines = (" ".join(x.split()) for x in html.unescape(re.sub(r"<[^>]*>", "", page)).splitlines())
    return "\n".join(lines).strip()


def plan_songs(client: Client, service_type_id: str, plan_id: str) -> List[dict]:
    """The songs in a plan as they were done: id (the item's), song_id, title, the item's own name, arrangement, key, and notes as [(category, text)], the
    description and details among them."""
    out = []
    for r, inc in client.all(f"/service_types/{service_type_id}/plans/{plan_id}/items", include="song,arrangement,item_notes"):
        a = r["attributes"]
        if a.get("item_type") != "song" and not _rel_id(r, "song"):
            continue
        mine = {str(d["id"]) for d in ((r.get("relationships") or {}).get("item_notes") or {}).get("data") or []}
        notes = [(n["attributes"].get("category_name") or "", n["attributes"]["content"].strip()) for (kind, id_), n in inc.items()
                 if kind == "ItemNote" and (id_ in mine or _rel_id(n, "item") == r["id"]) and (n["attributes"].get("content") or "").strip()]
        if (a.get("description") or "").strip():
            notes.append(("", a["description"].strip()))
        details = _plain_text(a.get("html_details") or "")
        if details and details not in [t for _, t in notes]:
            notes.append(("", details))
        song = _related(r, "song", inc)
        out.append({"id": str(r["id"]), "song_id": _rel_id(r, "song"), "title": (song or {}).get("attributes", {}).get("title") or a.get("title") or "",
                    "item": a.get("title") or "", "arrangement": (_related(r, "arrangement", inc) or {}).get("attributes", {}).get("name") or "",
                    "key": a.get("key_name") or "", "notes": notes})
    return out


def team_status(attributes: dict) -> str:
    """"confirmed", "unconfirmed" or "declined", from what Planning Center gives (a letter, or the word)."""
    return {"C": "confirmed", "U": "unconfirmed", "D": "declined"}.get(str(attributes.get("status") or "")[:1].upper(), "")


def plan_team(client: Client, service_type_id: str, plan_id: str) -> List[dict]:
    """Who's scheduled for a plan, without the ones who declined: name, position and status ("confirmed", or "unconfirmed" when they never answered)."""
    return [{"name": a.get("name") or "", "position": a.get("team_position_name") or "", "status": team_status(a)}
            for a in (r.get("attributes") or {} for r, _ in client.all(f"/service_types/{service_type_id}/plans/{plan_id}/team_members"))
            if team_status(a) != "declined"]


def section_headings(text: str) -> List[str]:
    """Section labels in a Lyrics & Chords chart: lines like VERSE 1, CHORUS, BRIDGE 2."""
    out = []
    for line in text.splitlines():
        t = re.sub(r"\{[^}]*\}|\[[^\]]*\]", "", line).strip().rstrip(":")
        if t and t.upper() == t and re.fullmatch(r"[A-Z][A-Z0-9 \-/()']{1,30}", t):
            out.append(t)
    return out
