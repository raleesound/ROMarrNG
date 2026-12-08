"""Game libraries ROMarr can hand a finished ROM to.

ROMarr started against RomM and grew its assumptions: a `/api/roms` shape, a
RomM token, RomM's idea of a platform slug. That made "the *arr for games" true
only for people who had already chosen RomM.

This is the seam. A library is four questions -- is it up, how many games does
it hold, what are they, and please rescan -- and every backend answers those in
its own dialect. Adding one means implementing this protocol and nothing else;
the importer, the indexers and the UI never learn which is in use.

Three are implemented:

  * RomM      -- REST, /api/roms, bearer token from a username/password grant.
  * Gaseous   -- REST, /api/v1.1/Games. Listing is a POST with a mandatory
                 filter body, authenticated by session cookie rather than a
                 bearer token.
  * Retrom    -- grpc-web. Its REST surface fetches one game by id and has no
                 listing at all, so the protobuf wire format is spoken
                 directly.
"""

from __future__ import annotations

from collections import OrderedDict
import logging
import os
import re
import hashlib
import json
import threading
import time
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Protocol, runtime_checkable

import requests

log = logging.getLogger(__name__)


class FolderScanLimit(RuntimeError):
    """A configured traversal budget was reached before a complete snapshot."""

# Short budget for anything a page waits on. A library that is merely slow must
# not read as ROMarr being broken.
HEALTH_TIMEOUT = 5


@dataclass(frozen=True)
class Game:
    """One game, reduced to what a poster grid and an import decision need."""

    id: str
    name: str
    platform: str = ""
    cover: str = ""
    # Which library server this came from. Empty when there is only one, so a
    # single-library install shows no redundant badge on every poster.
    source: str = ""
    # What the library server already knows about this game. Carried because
    # a shelf of 166,578 posters is unusable without axes to cut it on, and
    # asking the server again per filter would be a query per keystroke.
    #
    # Every one of these is optional and frequently absent: a library is
    # mostly UNIDENTIFIED until somebody runs a metadata scan, so the UI has
    # to treat "no genre" as the normal case rather than an error, and say
    # what share of the shelf it can actually filter.
    genres: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()
    year: int = 0
    rating: float = 0.0
    #: The release date in full, `YYYY-MM-DD`, when the server knows it.
    #: `year` alone cannot answer "what came out on this day", which is the
    #: only question a calendar is actually for -- and RomM carries the whole
    #: date, so throwing away the month and day was throwing away the page.
    #: Coarse for a real share of rows: a provider that only knows the year
    #: stores it as January 1st, so day counts are lumpy and the UI says so.
    released: str = ""
    #: When the library server first saw this row, and when it last changed
    #: it. RomM's `created_at`/`updated_at`, as `YYYY-MM-DD`. These are the
    #: dates a ROM library genuinely has a lot of -- every row carries them,
    #: where fewer than half carry a release date.
    added: str = ""
    updated: str = ""
    #: The rest of what the server already identified. Carried for the same
    #: reason genres are: Discover cuts the shelf on these, and asking the
    #: server per facet would be a query per click.
    franchises: tuple[str, ...] = ()
    companies: tuple[str, ...] = ()
    modes: tuple[str, ...] = ()
    #: How many people can play, as the provider phrases it ("1", "1-4").
    players: str = ""
    #: Where the bytes are. "local" is on disk here; a plugin-provided entry
    #: (Archive.org, Vimm's) is "cloud" -- the distinction people actually
    #: want to filter on, because one plays now and one has to be fetched.
    origin: str = "local"
    #: WHICH catalogue a "cloud" entry came from: "flashpoint", "archive", or
    #: "cloud" when it cannot be placed. One level finer than `origin`, and
    #: worth carrying separately because the two catalogues behave nothing
    #: alike -- a Flashpoint entry is a Ruffle target with no hash and no
    #: metadata, an Archive.org entry is a real dump somebody else is hosting.
    #: Always "local" when `origin` is, so the two never disagree.
    provenance: str = "local"
    #: The file's extension, lowercase and with the dot -- `.swf`, `.chd`.
    #:
    #: Carried because the platform does not decide which player can open a
    #: row and the extension mostly does: a `.swf` is Ruffle's, a `.zip` under
    #: `dos` is any of three players', a `.chd` under `arcade` is nobody's.
    #: RomM publishes it as `fs_extension` on every row, with no dot; the
    #: backends normalise it here so `playability.routes_for_file` gets one
    #: shape whichever server the row came from. Empty when the backend does
    #: not say, which is not the same as a file with no extension -- the
    #: player model treats both as "no extension to go on" and answers the
    #: platform question instead of pretending to answer the file one.
    extension: str = ""
    #: The library server's own slug for the platform, where `platform` is its
    #: display name.
    #:
    #: Both, because they are not interchangeable and the display name is the
    #: one that misleads. Resolving RomM's display names rather than its slugs
    #: sends "Nintendo Switch" to `nes`, "PlayStation Vita" to `psx` and
    #: "Turbografx-16/PC Engine CD" to the *cartridge* TurboGrafx -- 4,185
    #: rows answered about the wrong machine on the library this was measured
    #: against, and the last of those is the kind of wrong that looks right.
    #: The slug is unambiguous, so anything asking "what plays this" uses it
    #: and falls back to the display name only when a backend has no slug.
    platform_slug: str = ""
    # Stable identity of the configured library that supplied this row. ROMM
    # IDs are local to an installation, so this is needed when two servers
    # happen to return the same numeric ID.
    library_id: str = ""
    # ROMarr-owned enrichment is kept separate from backend fields: external
    # libraries remain authoritative for their own metadata, while local
    # folder libraries can still show a title, description and artwork.
    summary: str = ""
    metadata_title: str = ""
    metadata_source: str = ""
    matched_by: str = ""
    metadata_status: str = ""
    # A folder item's stable database identity and its private source locator
    # are separate. `id` remains opaque; `path` is populated only by a local
    # filesystem backend and is used for launch/export operations.
    path: str = ""
    locator: str = ""
    media_files: tuple[str, ...] = ()
    media_status: str = ""
    media_missing: tuple[str, ...] = ()
    scan_generation: str = ""
    # Optional local Switch identity evidence; unrelated backends allocate no
    # per-game dictionary, and evidence is not part of a game's hash/equality.
    switch: dict | None = field(default=None, compare=False, hash=False, repr=False)


# Budget for the background shelf fetch. Nothing waits on it, so it is
# generous: RomM's library query takes around three minutes on a large,
# contended library, and a short budget could never succeed.
#
# It belongs here rather than on one backend. It was defined only on Romm, and
# the service reads it off whichever library is attached -- so Gaseous and
# Retrom raised AttributeError on every refresh, which _refresh_counts catches
# and logs as a bare class name. The Library page stayed empty forever with
# nothing to go on.
DEFAULT_BACKGROUND_TIMEOUT = 300


# ------------------------------------------------------------- provenance --
#
# "Cloud" was one bucket and it should never have been. A large library's
# catalogued half is two entirely different things wearing the same badge, and
# the operator's own question -- "where are my Archive.org games, where are my
# Flashpoint games" -- cannot be answered while they are added together.
#
# There is no field on a RomM row that says which. It was looked for: RomM 5.1
# carries `flashpoint_id` and `flashpoint_metadata` columns and they are null
# and empty on all 94,415 catalogued rows of the library this was measured
# against; both catalogues land on the same platform (`browser`), in the same
# `fs_path` (`roms/flash`), with no cover, no hash and no metadata. The
# filename is the only thing that differs -- and it differs reliably, because
# ROMarr's own indexers are what wrote it.

#: Flashpoint's launcher names every GameZip `<guid>-<ms>.zip`, and
#: `build_fp_index.py` keeps the first eight hex of that guid as the suffix on
#: the name RomM ends up serving: `<title>__<8 hex>.swf`.
#:
#: Measured against the 141,055 Flashpoint and 22,720 Archive.org names ROMarr
#: had indexed for that library: it caught 141,055 of 141,055 Flashpoint names
#: and mislabelled 18 Archive.org ones -- items whose own filename happens to
#: end in eight hex digits. 99.98% agreement over 94,415 live rows.
_FLASHPOINT_ID = re.compile(r"__[0-9a-f]{8}\.[A-Za-z0-9]+$")

#: An Archive.org entry is `<item identifier>__<file inside the item>`, which
#: is what `build_index.py` writes. Deliberately weaker than the Flashpoint
#: rule -- it recognises a shape, not an identifier -- so it is consulted only
#: after Flashpoint has had its say and only for entries the library server has
#: already told us are not on disk.
_ARCHIVE_MEMBER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]*__[A-Za-z0-9._ ()-]+$")


def classify_provenance(name: str, origin: str = "local") -> str:
    """Which catalogue a shelf entry came from.

    One of "local", "flashpoint", "archive" or "cloud". `origin` decides the
    first of those and nothing overrides it: a file on disk is local whatever
    it is called, because the library server counted the bytes and that beats
    any guess made from a filename.

    Everything else is a guess, and the point of the last bucket is that it
    stays a guess. An entry that matches neither pattern is reported as plain
    "cloud" rather than assigned to whichever catalogue is larger -- the
    numbers on this page exist because somebody could not trust the ones that
    came before them, and inventing a source to make a breakdown add up
    tidily is exactly how that happened.
    """
    if str(origin or "local").lower() != "cloud":
        return "local"
    text = str(name or "")
    if _FLASHPOINT_ID.search(text):
        return "flashpoint"
    if _ARCHIVE_MEMBER.match(text):
        return "archive"
    return "cloud"


def library_counts(backend) -> dict:
    """`{"total", "on_disk", "catalogued"}` from whichever a backend can answer.

    `count()` is the whole protocol here, and on a library that catalogues
    entries it does not hold, it answers with the two categories added
    together. That is how one number came to mean "72,120 files you have" and
    "94,428 things you would have to fetch" at the same time, on the nav badge
    and on the Stats page, with nothing anywhere saying which.

    A backend that can separate them implements `counts()`. One that cannot
    reports everything as on disk, which is not a shrug: the other backends
    index files they actually hold, so for them the two numbers really are the
    same one. `on_disk` comes back None only when a backend tried to split and
    could not trust the answer -- see Romm.counts.
    """
    split = getattr(backend, "counts", None)
    if callable(split):
        got = split()
        if isinstance(got, dict) and "total" in got:
            return got
    total = int(backend.count())
    return {"total": total, "on_disk": total, "catalogued": 0}


@runtime_checkable
class Library(Protocol):
    """What ROMarr needs from a game library, and nothing more.

    `counts()` is deliberately absent from this list even though the service
    calls it. It is an optional refinement of `count()`, reached through
    `library_counts` above, and requiring it here would make every existing
    backend -- including out-of-tree drivers -- stop satisfying an isinstance
    check they satisfied yesterday.
    """

    name: str

    # Every backend carries this, so the service can ask any of them for a
    # slow background read without knowing which one it has.
    BACKGROUND_TIMEOUT: int

    @property
    def configured(self) -> bool: ...

    def reachable(self) -> bool: ...

    def count(self) -> int: ...

    def games(self, limit: int = 60, offset: int = 0,
              timeout: int | None = None) -> list[Game]: ...

    def rescan(self, platform_slug: str | None = None) -> bool: ...


def _absolute(base: str, url: str) -> str:
    """Make a cover URL absolute, since backends return both forms."""
    if not url:
        return ""
    if url.startswith(("http://", "https://")):
        return url
    return f"{base.rstrip('/')}/{url.lstrip('/')}"


# ------------------------------------------------------------------ Gaseous --

@dataclass(frozen=True)
class GaseousConfig:
    base_url: str
    api_key: str = ""
    username: str = ""
    password: str = ""
    timeout: int = 30


class GaseousLibrary:
    """gaseous-server: https://github.com/gaseous-project/gaseous-server

    Three things about its API are worth stating, because all three were only
    discovered by running one:

      * Listing games is a POST with a JSON body, not a query string. A GET
        returns a redirect to the login page, which reads as a wrong path
        rather than a wrong method.
      * It authenticates with a session cookie, not a bearer token. An
        unauthenticated call does not return 401 -- it 302s to
        /Identity/Account/Login, which then 404s under /api, so the failure
        arrives looking like a missing endpoint.
      * The filter body is not optional. Name, Genre, Theme, GameMode,
        Platform and PlayerPerspective are all required even when empty, and
        omitting them is a 400 listing every one of them.
    """

    name = "Gaseous"
    BACKGROUND_TIMEOUT = DEFAULT_BACKGROUND_TIMEOUT

    def __init__(self, config: GaseousConfig, session: requests.Session | None = None):
        self._config = config
        self._session = session or requests.Session()
        self._logged_in = False

    @property
    def configured(self) -> bool:
        return bool(self._config.base_url)

    def _url(self, path: str) -> str:
        return f"{self._config.base_url.rstrip('/')}/api/v1.1/{path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        # An API key is honoured if one is configured, but Gaseous itself
        # issues session cookies, so this is the exception rather than the
        # rule.
        if self._config.api_key:
            return {"Authorization": f"Bearer {self._config.api_key}"}
        return {}

    def _login(self) -> bool:
        """Establish a session, once, if credentials were supplied.

        The cookie lives on the requests.Session, so every later call carries
        it without any explicit token handling.
        """
        if self._logged_in or not self._config.username:
            return self._logged_in
        try:
            r = self._session.post(
                self._url("Account/Login"),
                json={
                    "Email": self._config.username,
                    "Password": self._config.password,
                    "RememberMe": True,
                },
                timeout=self._config.timeout,
            )
        except requests.RequestException as err:
            log.warning("gaseous login failed: %s", err.__class__.__name__)
            return False
        if not r.ok:
            # Never echo the body: a failed auth response can repeat the
            # submitted credentials back at you.
            log.warning("gaseous login rejected with status %s", r.status_code)
            return False
        self._logged_in = True
        return True

    def reachable(self) -> bool:
        try:
            r = self._session.get(self._url("HealthCheck"), headers=self._headers(),
                                  timeout=HEALTH_TIMEOUT)
            return r.ok
        except requests.RequestException as err:
            log.warning("gaseous unreachable: %s", err.__class__.__name__)
            return False

    # Every field here is required by the server even when empty. Kept as one
    # constant so the requirement is stated once rather than repeated.
    _EMPTY_FILTER = {
        "Name": "",
        "Genre": [],
        "Theme": [],
        "GameMode": [],
        "Platform": [],
        "PlayerPerspective": [],
    }

    def _search(self, limit: int, offset: int, timeout: int | None):
        self._login()
        body = dict(self._EMPTY_FILTER)
        body.update({
            "pageNumber": (offset // max(limit, 1)) + 1,
            "pageSize": limit,
        })
        r = self._session.post(self._url("Games"), json=body, headers=self._headers(),
                               timeout=timeout or self._config.timeout)
        r.raise_for_status()
        return r.json()

    def count(self) -> int:
        payload = self._search(limit=1, offset=0, timeout=HEALTH_TIMEOUT)
        if isinstance(payload, dict):
            for key in ("count", "totalCount", "total"):
                if isinstance(payload.get(key), int):
                    return payload[key]
            return len(payload.get("games") or payload.get("items") or [])
        return len(payload or [])

    def games(self, limit: int = 60, offset: int = 0,
              timeout: int | None = None) -> list[Game]:
        payload = self._search(limit, offset, timeout)
        rows = payload if isinstance(payload, list) else (
            payload.get("games") or payload.get("items") or []
        )
        base = self._config.base_url
        out: list[Game] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            gid = str(row.get("id") or row.get("metadataMapId") or "")
            if not gid:
                continue
            out.append(Game(
                id=gid,
                name=str(row.get("name") or row.get("nameThe") or "Unknown"),
                platform=str(row.get("platformName") or row.get("platform") or ""),
                # Cover art is served from the game id rather than a path in
                # the payload.
                cover=_absolute(base, f"/api/v1.1/Games/{gid}/cover/image"),
            ))
        return out

    def rescan(self, platform_slug: str | None = None) -> bool:
        """Nothing to ask. Gaseous has no scan trigger, so this is a no-op.

        It used to POST ContentManager/Rescan, which does not exist -- every
        import logged a 404 for a call that was never going to work. Enumerated
        from the server's own OpenAPI documents: 89 paths under /api/v1 and 93
        under /api/v1.1, and not one of them starts a scan. Gaseous picks up
        files only on its own schedule, via two background tasks:

          * TitleIngestor, every 1 minute, which processes whatever is in
            Gaseous's *Import* directory.
          * LibraryScan, every 1440 minutes -- once a day -- which walks the
            configured library paths.

        So a ROM filed into a Gaseous library path can take up to a day to
        appear, and that is a property of Gaseous rather than something ROMarr
        can fix from out here. Two ways to make it prompt, both in the README:
        point this library's path at Gaseous's Import directory, or lower
        LibraryScan's interval in Gaseous itself.

        Returns True because there is nothing to do and nothing failed. A False
        here would mark every successful import as partly broken over a call
        that does not exist.
        """
        return True


# ------------------------------------------------------------------- Retrom --

@dataclass(frozen=True)
class RetromConfig:
    base_url: str
    api_key: str = ""
    timeout: int = 30


class RetromLibrary:
    """retrom: https://github.com/jmberesford/retrom

    Retrom's REST surface fetches a single game by id and nothing else -- there
    is no list endpoint there at all. Listing is a gRPC call, exposed over
    grpc-web on the same port, so that is what this speaks.

    Rather than pull in protobuf tooling for two messages, the wire format is
    written and read directly. It is small and stable, and the alternative is a
    code-generation step in a project that otherwise has none.
    """

    name = "Retrom"
    BACKGROUND_TIMEOUT = DEFAULT_BACKGROUND_TIMEOUT

    # From packages/codegen/protos. Field numbers are part of the contract and
    # can only change in a breaking release, so pinning them is as safe as a
    # generated stub and far less machinery.
    _F_GAMES, _F_METADATA = 1, 2                              # GetGamesResponse
    _F_GAME_ID, _F_GAME_PATH, _F_GAME_PLATFORM = 1, 3, 4      # Game
    _F_META_GAME_ID, _F_META_NAME, _F_META_COVER = 1, 2, 4    # GameMetadata

    def __init__(self, config: RetromConfig, session: requests.Session | None = None):
        self._config = config
        self._session = session or requests.Session()

    @property
    def configured(self) -> bool:
        return bool(self._config.base_url)

    def _rpc(self, method: str, body: bytes, timeout: int | None) -> bytes:
        """One grpc-web call, returning the raw framed response."""
        url = f"{self._config.base_url.rstrip('/')}/retrom.{method}"
        headers = {"content-type": "application/grpc-web+proto"}
        if self._config.api_key:
            headers["authorization"] = f"Bearer {self._config.api_key}"
        # grpc-web frames a message as one flag byte, four big-endian length
        # bytes, then the payload.
        framed = b"\x00" + len(body).to_bytes(4, "big") + body
        r = self._session.post(url, data=framed, headers=headers,
                               timeout=timeout or self._config.timeout)
        r.raise_for_status()
        return r.content

    @staticmethod
    def _frames(raw: bytes):
        """Yield message payloads, skipping the trailer.

        The final frame sets the high bit in its flag byte and carries trailing
        headers rather than a message; decoding it as protobuf yields nonsense.
        """
        i = 0
        while i + 5 <= len(raw):
            flag = raw[i]
            length = int.from_bytes(raw[i + 1:i + 5], "big")
            payload = raw[i + 5:i + 5 + length]
            i += 5 + length
            if flag & 0x80:
                continue
            yield payload

    @staticmethod
    def _varint(buf: bytes, i: int) -> tuple[int, int]:
        value = shift = 0
        while i < len(buf):
            byte = buf[i]
            i += 1
            value |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
            shift += 7
        return value, i

    @staticmethod
    def _fields(buf: bytes):
        """Walk a protobuf message, yielding (field_number, value).

        Handles the wire types these messages actually use: varint for numbers
        and length-delimited for strings and nested messages. Fixed-width types
        are skipped rather than misread.
        """
        i = 0
        while i < len(buf):
            tag, i = RetromLibrary._varint(buf, i)
            if tag == 0:
                break
            field, wire = tag >> 3, tag & 7
            if wire == 0:
                value, i = RetromLibrary._varint(buf, i)
                yield field, value
            elif wire == 2:
                length, i = RetromLibrary._varint(buf, i)
                yield field, buf[i:i + length]
                i += length
            elif wire == 5:
                i += 4
            elif wire == 1:
                i += 8
            else:
                break

    def _get_games(self, timeout: int | None) -> list[Game]:
        # with_metadata is field 3, a varint set to true. Without it the
        # response carries paths but no names, and every tile reads as a
        # filename.
        body = bytes([(3 << 3) | 0, 1])
        raw = self._rpc("GameService/GetGames", body, timeout)

        paths: dict[int, str] = {}
        platforms: dict[int, str] = {}
        names: dict[int, str] = {}
        covers: dict[int, str] = {}

        for payload in self._frames(raw):
            for field, value in self._fields(payload):
                if field == self._F_GAMES and isinstance(value, bytes):
                    gid, path, platform = 0, "", ""
                    for f, v in self._fields(value):
                        if f == self._F_GAME_ID and isinstance(v, int):
                            gid = v
                        elif f == self._F_GAME_PATH and isinstance(v, bytes):
                            path = v.decode("utf-8", "replace")
                        elif f == self._F_GAME_PLATFORM and isinstance(v, int):
                            platform = str(v)
                    if gid:
                        paths[gid] = path
                        platforms[gid] = platform
                elif field == self._F_METADATA and isinstance(value, bytes):
                    gid, name, cover = 0, "", ""
                    for f, v in self._fields(value):
                        if f == self._F_META_GAME_ID and isinstance(v, int):
                            gid = v
                        elif f == self._F_META_NAME and isinstance(v, bytes):
                            name = v.decode("utf-8", "replace")
                        elif f == self._F_META_COVER and isinstance(v, bytes):
                            cover = v.decode("utf-8", "replace")
                    if gid:
                        names[gid] = name
                        covers[gid] = cover

        out: list[Game] = []
        for gid, path in paths.items():
            name = names.get(gid) or ""
            if not name:
                # Without metadata, show the filename rather than somebody's
                # entire filesystem path.
                name = path.replace("\\", "/").rstrip("/").split("/")[-1] or str(gid)
            out.append(Game(
                id=str(gid),
                name=name,
                platform=platforms.get(gid, ""),
                cover=_absolute(self._config.base_url, covers.get(gid, "")),
            ))
        return out

    def reachable(self) -> bool:
        try:
            # The service redirects / to its web UI, which is a cheap and
            # honest liveness check.
            r = self._session.get(f"{self._config.base_url.rstrip('/')}/",
                                  timeout=HEALTH_TIMEOUT, allow_redirects=False)
            return r.status_code < 500
        except requests.RequestException as err:
            log.warning("retrom unreachable: %s", err.__class__.__name__)
            return False

    def count(self) -> int:
        return len(self._get_games(HEALTH_TIMEOUT))

    def games(self, limit: int = 60, offset: int = 0,
              timeout: int | None = None) -> list[Game]:
        # GetGames has no paging of its own, so the window is applied here.
        return self._get_games(timeout)[offset:offset + limit]

    def rescan(self, platform_slug: str | None = None) -> bool:
        try:
            self._rpc("LibraryService/UpdateLibrary", b"", self._config.timeout)
            return True
        except requests.RequestException as err:
            log.warning("retrom rescan failed: %s", err)
            return False


# ----------------------------------------------------------------- registry --

# What an operator may put in LIBRARY_KIND. Unknown values are refused rather
# than defaulting: silently importing into the wrong library, or into none at
# all, is worse than starting with a clear error.
LIBRARY_KINDS = ("romm", "gaseous", "retrom", "folder")


def build_library(kind: str, env: dict[str, str]):
    """Construct the configured library backend.

    Reads the same generic variables for every backend -- LIBRARY_URL and
    friends -- so switching is a one-line change rather than a rewrite, while
    still honouring the original ROMM_* names so existing installs keep
    working untouched.
    """
    from .clients import Romm, RommConfig  # local import: avoids a cycle

    kind = (kind or "romm").strip().lower()
    if kind not in LIBRARY_KINDS:
        raise ValueError(
            f"unknown library kind {kind!r}; expected one of {', '.join(LIBRARY_KINDS)}"
        )

    url = env.get("LIBRARY_URL") or env.get("ROMM_URL", "")
    key = env.get("LIBRARY_API_KEY") or env.get("ROMM_API_TOKEN", "")
    user = env.get("LIBRARY_USERNAME") or env.get("ROMM_USERNAME", "")
    pw = env.get("LIBRARY_PASSWORD") or env.get("ROMM_PASSWORD", "")

    if kind == "gaseous":
        return GaseousLibrary(GaseousConfig(base_url=url, api_key=key,
                                            username=user, password=pw))
    if kind == "retrom":
        return RetromLibrary(RetromConfig(base_url=url, api_key=key))
    if kind == "folder":
        # No server, so the path is the whole configuration.
        return FolderLibrary(FolderConfig(
            root=env.get("LIBRARY_PATH") or env.get("ROMM_LIBRARY", "")))
    return Romm(RommConfig(base_url=url, username=user, password=pw, api_token=key))


# -------------------------------------------------------------------- Folder --

@dataclass(frozen=True)
class FolderConfig:
    root: str
    # Optional explicit meaning for a single-system root whose directory name
    # is not a known alias (for example /games/console-a). Empty keeps the
    # conventional platform/subfolder layout and inference from the root name.
    scan_platform: str = ""


class FolderLibrary:
    """A directory, which is what most of the emulation world actually uses.

    RomM, Gaseous and Retrom are servers with APIs. Almost everything else is
    not: Batocera, RetroPie, Recalbox, EmulationStation and ES-DE, EmuDeck,
    Pegasus, Lakka, muOS, ArkOS, LaunchBox, Playnite and Steam ROM Manager all
    read ROMs from a folder laid out by platform. Supporting "a folder" supports
    every one of them at once, and it is also the honest answer for somebody who
    just wants the file in the right place.

    There is no server to talk to, so three of the four questions are answered
    from the filesystem and the fourth is a no-op: nothing needs telling, the
    frontend picks the file up the next time it scans. That is not a limitation
    being papered over -- it is what those frontends do.
    """

    name = "Folder"
    BACKGROUND_TIMEOUT = DEFAULT_BACKGROUND_TIMEOUT

    # Archives count: a zipped ROM is the normal shipping form, and every
    # frontend listed above reads them.
    ARCHIVES = (".zip", ".7z", ".rar")

    # Walking a library of tens of thousands of files on every refresh is not
    # worth it for a number on a badge, so the walk stops here and the count is
    # reported as at-least. An honest ceiling beats a slow exact answer.
    MAX_SCAN = 500_000
    SCAN_TTL = 600
    SCAN_SLICE_SECONDS = 1.5
    SCAN_BATCH_ENTRIES = 5000
    MAX_DIRECTORY_ENTRIES = 100_000
    MAX_DIRECTORIES = 100_000

    # The tree is walked at most once per interval; count() and every
    # shelf page then read the same snapshot instead of re-walking the
    # tree, which is quadratic in the number of pages on a hard drive.
    SNAP_TTL = 600.0

    def __init__(self, config: FolderConfig):
        self._config = config
        self._snap = None
        self._snap_ts = 0.0
        self._snapshot_lock = threading.RLock()
        self._catalog = None
        self._source_id = ""
        self._config_revision = ""
        self._scan_lock = threading.Lock()
        self._force_scan = False
        self._switch_identifier = None
        self._switch_revision = None
        self._switch_cache = OrderedDict()

    def bind_switch_identification(self, identifier, *, revision=None) -> None:
        """Use the service's shared catalogue/keys without storing either here."""
        with self._snapshot_lock:
            self._switch_identifier = identifier
            self._switch_revision = revision
            self._switch_cache.clear()

    def _switch_fields(self, path: Path, platform) -> tuple[str, dict | None]:
        if (self._switch_identifier is None or platform is None
                or platform.slug != "switch"
                or path.suffix.lower() not in {".nsp", ".nsz", ".xci", ".xcz"}):
            return "", None
        try:
            stamp = path.stat()
            key = (str(path), stamp.st_dev, stamp.st_ino, stamp.st_size,
                   stamp.st_mtime_ns, stamp.st_ctime_ns,
                   self._switch_revision() if self._switch_revision else None)
            with self._snapshot_lock:
                if key in self._switch_cache:
                    cached_at, value = self._switch_cache[key]
                    if time.monotonic() - cached_at < self.SNAP_TTL:
                        self._switch_cache.move_to_end(key)
                        return value
                    del self._switch_cache[key]
                result = self._switch_identifier(path)
                evidence = {name: result.get(name) for name in (
                    "title_id", "base_title_id", "kind", "source", "identity_scope",
                    "metadata_status", "metadata_complete", "requires_review",
                    "filename_conflict", "file_version", "version_source",
                    "checksum_verified", "details")}
                title = result.get("title")
                name = (str(getattr(title, "name", "") or "")
                        if not result.get("requires_review") and result.get("source")
                        in {"ticket", "nca_header", "cnmt", "filename"} else "")
                value = (name, evidence)
                self._switch_cache[key] = (time.monotonic(), value)
                while len(self._switch_cache) > 512:
                    self._switch_cache.popitem(last=False)
                return value
        except (OSError, ValueError):
            # The inventory survives a disappeared/unreadable file; the next
            # scan can retry it. Do not cache failures or expose private paths.
            return "", None

    def bind_catalog(self, catalog, source_id: str, config_revision: str) -> None:
        """Opt this source into durable scan generations."""
        self._catalog = catalog
        self._source_id = str(source_id)
        self._config_revision = str(config_revision)
        catalog.register_source(self._source_id, "folder", self._source_id,
                                self._config_revision)

    @property
    def durable_scan(self) -> bool:
        return self._catalog is not None and bool(self._source_id)

    def scan_status(self) -> dict:
        if not self.durable_scan:
            return {"status": "unmanaged", "complete": False, "count": 0}
        return self._catalog.scan_status(self._source_id)

    def scan_slice(self, seconds: float | None = None) -> dict:
        """Advance a resumable directory walk for a bounded amount of time.

        Each directory has a persisted name cursor and each emitted batch is
        committed before that cursor advances. A restart can safely repeat the
        current directory; item keys are idempotent and the last complete
        generation remains authoritative until the new one is complete.
        """
        if not self.durable_scan:
            return {"status": "unmanaged", "complete": False, "count": 0}
        if not self._scan_lock.acquire(blocking=False):
            return self.scan_status()
        try:
            import datetime
            status = self.scan_status()
            now = datetime.datetime.now(datetime.timezone.utc)
            updated = status.get("updated_at") or status.get("finished_at") or ""
            age = None
            if updated:
                try:
                    stamp = datetime.datetime.fromisoformat(updated)
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=datetime.timezone.utc)
                    age = (now - stamp).total_seconds()
                except ValueError:
                    pass
            if not self._force_scan:
                if status.get("status") == "running":
                    pass
                elif status.get("status") in ("failed", "partial", "superseded") \
                        and status.get("run_config_revision") == self._config_revision \
                        and age is not None and age < 300:
                    return status
                elif status.get("active_current") and age is not None \
                        and age < self.SCAN_TTL:
                    return status
            self._force_scan = False
            if not self.reachable():
                run_id = self._catalog.ensure_scan(self._source_id,
                                                   self._config_revision)
                self._catalog.finish_scan(
                    run_id, complete=False,
                    error="Configured folder root is unavailable; the previous complete generation was kept.")
                return self.scan_status()
            run_id = self._catalog.ensure_scan(self._source_id,
                                               self._config_revision)
            started = time.monotonic()
            budget = max(0.1, min(float(seconds or self.SCAN_SLICE_SECONDS), 15.0))
            visited_in_slice = 0
            while time.monotonic() - started < budget:
                work = self._catalog.next_scan_directory(run_id)
                if work is None:
                    self._catalog.finish_scan(run_id, complete=True)
                    return self.scan_status()
                relative = str(work["relative_path"] or "")
                directory = self._root.joinpath(*relative.split("/")) if relative else self._root
                try:
                    if (relative and directory.is_symlink()) or not directory.is_dir():
                        self._catalog.finish_scan_directory(
                            run_id, relative, [], cursor_name=None, entry_count=0)
                        continue
                    with os.scandir(directory) as iterator:
                        entries = sorted(iterator, key=lambda entry: entry.name)
                except OSError as err:
                    self._catalog.finish_scan(
                        run_id, complete=False,
                        error=f"Could not read a configured library directory ({err.__class__.__name__}); the previous complete generation was kept.")
                    return self.scan_status()
                if len(entries) > self.MAX_DIRECTORY_ENTRIES:
                    self._catalog.finish_scan(
                        run_id, complete=False,
                        truncation_reason=(
                            f"A directory exceeds the {self.MAX_DIRECTORY_ENTRIES:,}-entry safety limit; "
                            "the previous complete generation was kept."))
                    return self.scan_status()
                cursor = str(work.get("cursor_name") or "")
                remaining = [entry for entry in entries if entry.name > cursor]
                selected = remaining[:self.SCAN_BATCH_ENTRIES]
                next_cursor = (selected[-1].name if len(remaining) > len(selected)
                               and selected else None)
                try:
                    games, children, skipped = self._scan_directory_entries(
                        relative, selected, entries, run_id)
                    self._catalog.record_scan_batch(
                        run_id, self._source_id, games,
                        visited_entries=len(selected), skipped_entries=skipped)
                    self._catalog.finish_scan_directory(
                        run_id, relative, children, cursor_name=next_cursor,
                        entry_count=len(selected))
                except FolderScanLimit as err:
                    self._catalog.finish_scan(
                        run_id, complete=False, truncation_reason=str(err))
                    return self.scan_status()
                except OSError as err:
                    self._catalog.finish_scan(
                        run_id, complete=False,
                        error=f"Could not inspect a configured library item ({err.__class__.__name__}); the previous complete generation was kept.")
                    return self.scan_status()
                visited_in_slice += len(selected)
                current = self.scan_status()
                if int(current.get("visited_entries") or 0) >= self.MAX_SCAN:
                    if self._catalog.next_scan_directory(run_id) is not None:
                        self._catalog.finish_scan(
                            run_id, complete=False,
                            truncation_reason=(
                                f"The configured scan safety limit of {self.MAX_SCAN:,} entries was reached; "
                                "the previous complete generation was kept."))
                    else:
                        self._catalog.finish_scan(run_id, complete=True)
                    return self.scan_status()
                if visited_in_slice >= self.SCAN_BATCH_ENTRIES:
                    break
            work = self._catalog.next_scan_directory(run_id)
            if work is None:
                self._catalog.finish_scan(run_id, complete=True)
            return self.scan_status()
        finally:
            self._scan_lock.release()

    def _scan_directory_entries(self, relative: str, selected, all_entries,
                                run_id: str):
        from .catalog_store import stable_item_id
        from .platforms import resolve

        entries_by_name = {entry.name: entry for entry in all_entries}
        referenced: dict[str, str] = {}
        groups: dict[str, tuple[list[str], bool, list[str]]] = {}

        def cue_tracks(entry) -> tuple[list[str], list[str]]:
            try:
                if entry.stat().st_size > 256_000:
                    return [], [entry.name]
                cue = Path(entry.path).read_text(
                    encoding="utf-8-sig", errors="replace")
            except OSError:
                return [], [entry.name]
            raw_members = re.findall(
                r"(?im)^\s*FILE\s+\"([^\"]+)\"|^\s*FILE\s+([^\s]+)", cue)
            members = [first or second for first, second in raw_members]
            if not members:
                return [], [entry.name]
            missing = []
            for member in members:
                name = member.replace("\\", "/").strip()
                candidate = entries_by_name.get(name) if "/" not in name else None
                if (not name or candidate is None or candidate.is_symlink()
                        or not candidate.is_file()):
                    missing.append(name[:1024] or entry.name)
            return [name.replace("\\", "/").strip() for name in members
                    if name.replace("\\", "/").strip() and "/" not in name], missing

        for entry in all_entries:
            suffix = Path(entry.name).suffix.lower()
            if suffix not in (".m3u", ".cue") or entry.is_symlink() or not entry.is_file():
                continue
            members = []
            media_members = []
            try:
                if entry.stat().st_size > 256_000:
                    continue
                text = Path(entry.path).read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            if suffix == ".m3u":
                raw_members = [line.strip() for line in text.splitlines()
                               if line.strip() and not line.lstrip().startswith("#")]
            else:
                raw_members = re.findall(
                    r"(?im)^\s*FILE\s+\"([^\"]+)\"|^\s*FILE\s+([^\s]+)", text)
                raw_members = [first or second for first, second in raw_members]
            valid = bool(raw_members)
            missing = []
            for member in raw_members:
                name = member.replace("\\", "/").strip()
                # Media sets are grouped only when their members are sibling
                # files. Nested or escaping paths remain visible as separate
                # items instead of being guessed into a set.
                if not name or "/" in name or name in (".", ".."):
                    valid = False
                    missing.append(name[:1024] or entry.name)
                    continue
                candidate = entries_by_name.get(name)
                if candidate is None or candidate.is_symlink() or not candidate.is_file():
                    valid = False
                    missing.append(name[:1024])
                    continue
                nested_tracks = []
                nested_missing = []
                if Path(name).suffix.lower() == ".cue":
                    nested_tracks, nested_missing = cue_tracks(candidate)
                    if nested_missing:
                        valid = False
                        missing.extend(nested_missing)
                members.append(name)
                media_members.append(name)
                if Path(name).suffix.lower() == ".cue" and not nested_missing:
                    media_members.extend(nested_tracks)
                    for track in nested_tracks:
                        referenced.setdefault(track, entry.name)
            if members or not valid:
                groups[entry.name] = (media_members, valid, missing)
                for name in members:
                    referenced.setdefault(name, entry.name)

        declared = resolve(self._config.scan_platform)
        root_platform = declared or resolve(self._root.name)
        exts = self._extensions()
        games = []
        children = []
        skipped = 0
        directory_count = self._catalog.scan_directory_count(run_id)
        for entry in selected:
            name = entry.name
            if name.startswith(".") or name.startswith(".romarr-import-"):
                skipped += 1
                continue
            if entry.is_symlink():
                skipped += 1
                continue
            locator = f"{relative}/{name}" if relative else name
            path = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                rel_parts = locator.split("/")
                platform = (declared or root_platform
                            or (resolve(rel_parts[0]) if rel_parts else None))
                if (platform and platform.directory_layout
                        and all(self._layout_file(path, layout)
                                for layout in platform.directory_layout)):
                    games.append(self._folder_game(
                        stable_item_id(self._source_id, locator), path, locator,
                        platform, run_id, media_files=(), media_status="directory"))
                elif directory_count + len(children) < self.MAX_DIRECTORIES:
                    children.append(locator)
                else:
                    raise FolderScanLimit(
                        f"The scan directory frontier exceeded the safety limit of "
                        f"{self.MAX_DIRECTORIES:,}; the previous complete generation was kept.")
                continue
            if not entry.is_file(follow_symlinks=False):
                skipped += 1
                continue
            suffix = path.suffix.lower()
            rel_parts = locator.split("/")
            platform = (declared or root_platform
                        or (resolve(rel_parts[0]) if len(rel_parts) > 1 else None))
            allowed = (set(platform.extensions) | set(self.ARCHIVES)
                       if platform else exts)
            if name in groups:
                allowed.update((".cue", ".m3u"))
            if suffix not in allowed:
                skipped += 1
                continue
            owner = referenced.get(name)
            if owner:
                skipped += 1
                continue
            media_files: tuple[str, ...] = ()
            media_status = "single"
            media_missing: tuple[str, ...] = ()
            if name in groups:
                members, complete, missing = groups[name]
                media_files = tuple(
                    f"{relative}/{member}" if relative else member
                    for member in members)
                media_status = "complete" if complete else "incomplete"
                media_missing = tuple(missing)
            games.append(self._folder_game(
                stable_item_id(self._source_id, locator), path, locator,
                platform, run_id, media_files=media_files,
                media_status=media_status, media_missing=media_missing))
        return games, children, skipped

    def _folder_game(self, item_id: str, path: Path, locator: str,
                     platform, run_id: str, *, media_files=(), media_status="",
                     media_missing=()) -> dict:
        switch_name, switch = self._switch_fields(path, platform)
        return {
            "id": item_id,
            "name": switch_name or (path.stem if path.is_file() else path.name),
            "switch": switch,
            "platform": platform.name if platform else "",
            "platform_slug": platform.slug if platform else "",
            "extension": path.suffix.lower() if path.is_file() else "",
            "path": str(path),
            "locator": locator,
            "library_id": self._source_id,
            "origin": "local",
            "provenance": "local",
            "media_files": list(media_files),
            "media_status": media_status,
            "media_missing": list(media_missing),
            "scan_generation": run_id,
        }

    def _entries_as_games(self, rows: list[dict]) -> list[Game]:
        allowed = {field.name for field in fields(Game)}
        tuple_fields = {"genres", "regions", "franchises", "companies", "modes",
                        "media_files", "media_missing"}
        out = []
        for row in rows:
            value = {key: item for key, item in row.items() if key in allowed}
            for key in tuple_fields:
                if key in value and isinstance(value[key], list):
                    value[key] = tuple(value[key])
            out.append(Game(**value))
        return out

    @property
    def configured(self) -> bool:
        return bool(self._config.root)

    @property
    def _root(self):
        from pathlib import Path
        return Path(self._config.root)

    def _extensions(self) -> set[str]:
        from .platforms import PLATFORMS
        known = {ext for p in PLATFORMS for ext in p.extensions}
        return known | set(self.ARCHIVES)

    def _walk(self, limit: int):
        """Bounded traversal; a complete folder dump is one library entry."""
        from pathlib import Path
        from .platforms import resolve
        if not self.configured:
            return
        declared = resolve(self._config.scan_platform)
        root_platform = declared or resolve(self._root.name)
        exts = self._extensions()
        seen = 0
        visited = 0
        for current, dirs, files in os.walk(self._root, followlinks=False):
            if seen >= limit:
                return
            visited += 1
            if visited > self.MAX_SCAN:
                return
            directory = Path(current)
            dirs[:] = sorted(name for name in dirs
                             if not (directory / name).is_symlink()
                             and not name.startswith(".romarr-import-"))
            relative = directory.relative_to(self._root)
            # An explicit choice applies to the whole root. Otherwise a root
            # named after a platform is a single-system library; only a mixed
            # root such as /roms infers from the first directory below it.
            platform = (declared or root_platform
                        or (resolve(relative.parts[0]) if relative.parts else None))
            if (platform and platform.directory_layout and len(relative.parts) >= 2
                    and all(self._layout_file(directory, name)
                            for name in platform.directory_layout)):
                dirs[:] = []
                seen += 1
                yield directory
                continue
            allowed = set(platform.extensions) | set(self.ARCHIVES) if platform else exts
            for name in sorted(files):
                if seen >= limit:
                    return
                path = directory / name
                if path.is_symlink() or not path.is_file() or path.suffix.lower() not in allowed:
                    continue
                seen += 1
                yield path

    @staticmethod
    def _layout_file(directory, name):
        path = directory
        for part in name.split("/"):
            path = next((child for child in path.iterdir()
                         if child.name.casefold() == part.casefold()
                         and not child.is_symlink()), None) if path.is_dir() else None
            if path is None:
                return False
        return path.is_file()

    def reachable(self) -> bool:
        """Whether the directory is there. Cheap, because a page waits on it."""
        try:
            return self.configured and self._root.is_dir()
        except OSError as err:
            log.warning("folder library unreachable: %s", err.__class__.__name__)
            return False

    def _snapshot(self, force: bool = False) -> list:
        """One complete walk, cached for SNAP_TTL seconds.

        Without this, count() plus every shelf page each re-walk the
        whole tree, and the walk is the expensive part -- a 20,000-file
        library on a hard drive takes minutes per page. rescan() drops
        the snapshot so freshly imported files are picked up next read.
        """
        with self._snapshot_lock:
            now = time.monotonic()
            if (self._snap is not None and not force
                    and now - self._snap_ts < self.SNAP_TTL):
                return self._snap
            try:
                self._snap = list(self._walk(self.MAX_SCAN))
            except OSError as err:
                log.warning("folder library snapshot failed: %s",
                            err.__class__.__name__)
                if self._snap is None:
                    self._snap = []
            self._snap_ts = time.monotonic()
            return self._snap

    def count(self) -> int:
        if self.durable_scan:
            return int(self.scan_status().get("count") or 0)
        try:
            return len(self._snapshot())
        except OSError as err:
            log.warning("folder library count failed: %s", err.__class__.__name__)
            return 0

    def games(self, limit: int = 60, offset: int = 0,
              timeout: int | None = None) -> list[Game]:
        """One game per ROM file.

        The platform is the containing directory, because that is the layout
        every one of these frontends imposes -- and it is the same layout the
        importer writes, so a ROM filed by ROMarr lands where it will be found.
        """
        if self.durable_scan:
            return self._entries_as_games(self._catalog.scan_page(
                self._source_id, limit=limit, offset=offset))
        out: list[Game] = []
        try:
            from .platforms import resolve
            declared = resolve(self._config.scan_platform)
            root_platform = declared or resolve(self._root.name)
            for path in self._snapshot()[offset:offset + limit]:
                relative = path.relative_to(self._root)
                inferred = (declared or root_platform
                            or (resolve(relative.parts[0]) if relative.parts else None))
                fallback = (relative.parts[0] if relative.parts
                            else self._root.name)
                display_platform = (inferred.name
                                   if inferred and (declared or root_platform)
                                   else fallback)
                switch_name, switch = self._switch_fields(path, inferred)
                out.append(Game(
                    id=str(path),
                    name=switch_name or (path.name if path.is_dir() else path.stem),
                    switch=switch,
                    platform=display_platform,
                    # Free here, where every other backend has to be asked
                    # for it: the walk is over real files.
                    extension=path.suffix.lower(),
                    platform_slug=inferred.slug if inferred else "",
                ))
        except OSError as err:
            log.warning("folder library read failed: %s", err.__class__.__name__)
        return out

    def rescan(self, platform_slug: str | None = None) -> bool:
        """Drop the snapshot so a just-imported file is in the next walk.

        True rather than False for the same reason as Gaseous: nothing failed,
        and reporting failure would mark every successful import as half-broken.
        """
        with self._snapshot_lock:
            self._switch_cache.clear()
        if self.durable_scan:
            self._catalog.invalidate_scan(self._source_id)
            self._force_scan = True
        with self._snapshot_lock:
            self._snap = None
            self._snap_ts = 0.0
        return True


class GameyfinLibrary(FolderLibrary):
    """Gameyfin, integrated the only way its architecture allows.

    Gameyfin v2 is a Vaadin server-side application with no public REST API to
    query or to trigger a scan through -- and it does not need one: it watches
    its library directories and picks up new files itself. So the durable
    integration is the same one every folder frontend gets: file the ROM into
    a directory Gameyfin watches, and its own watcher does the rest. Listed as
    its own type rather than hidden behind "Folder" so the Libraries page can
    say Gameyfin plainly and this docstring has somewhere to live.
    """

    name = "Gameyfin"


# ------------------------------------------------------- many servers, one arr --
#
# One library was a fair simplification until it wasn't. People run more than
# one: a RomM for the household and a second for a child's device, a Retrom
# next to a RomM, or a spare instance on a NAS. Radarr and Sonarr solved the
# same shape with multiple root folders, and Overseerr with multiple downstream
# servers and per-request routing, which is the model borrowed here.
#
# Each server carries its own filesystem path, because they are separate
# applications with separate library roots. Sharing one path between two
# libraries is allowed -- some people do point RomM and Retrom at the same tree
# -- but it is not assumed.

SECRET_PLACEHOLDER = "********"

_FIELD = lambda name, label, kind="text", default="", **kw: {  # noqa: E731
    "name": name, "label": label, "type": kind, "default": default, **kw
}

_COMMON_LIBRARY_FIELDS = [
    _FIELD("name", "Name"),
    _FIELD("enable", "Enable", "bool", True),
    _FIELD("url", "URL", default="http://localhost:8080"),
    _FIELD("path", "Library path", help="Where ROMs are filed for THIS server, "
                                       "as ROMarr sees it"),
    _FIELD("layout", "Folder structure", "select", "",
           options=[["", "Use the global default"],
                    ["flat", "Structure A — platform/rom"],
                    ["nested", "Structure B — platform/roms/rom"]],
           help="RomM's Structure A or B, for this server. Empty follows the "
                "Media Management default."),
    _FIELD("is_default", "Default", "bool", False,
           help="Requests with no matching platform rule are filed here"),
    _FIELD("platforms", "Platforms", "list",
           help="Route only these platforms here. Empty means any platform."),
]

LIBRARY_TYPES = {
    "romm": {
        "label": "RomM",
        "default_port": 8080,
        "fields": _COMMON_LIBRARY_FIELDS + [
            _FIELD("username", "Username"),
            _FIELD("password", "Password", "secret"),
            _FIELD("api_key", "API Token", "secret"),
        ],
    },
    "gaseous": {
        "label": "Gaseous",
        "default_port": 80,
        "fields": _COMMON_LIBRARY_FIELDS + [
            _FIELD("username", "Email", help="Gaseous logs in with an email address"),
            _FIELD("password", "Password", "secret"),
            _FIELD("api_key", "API Key", "secret"),
        ],
    },
    "retrom": {
        "label": "Retrom",
        "default_port": 5101,
        "fields": _COMMON_LIBRARY_FIELDS + [
            _FIELD("api_key", "API Key", "secret"),
        ],
    },
    "folder": {
        "label": "Folder",
        "default_port": 0,
        # No URL and no credentials: there is no server. Offering an address
        # field would invite somebody to fill it in and then wonder why nothing
        # connects.
        "fields": [f for f in _COMMON_LIBRARY_FIELDS if f["name"] != "url"] + [
            _FIELD("scan_platform", "System in this folder",
                   help="Optional canonical slug or platform name for a single-system root, such as psx or PlayStation. Leave empty to infer a system root from its folder name or a mixed root from its platform subfolders. This affects scanning only; import routing stays in Platforms."),
        ],
    },
    "gameyfin": {
        "label": "Gameyfin",
        "default_port": 0,
        # Same shape as Folder on purpose: Gameyfin watches its library
        # directories itself, so the path IS the integration. See
        # GameyfinLibrary for why there is no URL to give it.
        "fields": [f if f["name"] != "path" else
                   {**f, "help": "A directory Gameyfin watches as a library; "
                                 "its own watcher picks up what ROMarr files"}
                   for f in _COMMON_LIBRARY_FIELDS if f["name"] != "url"] + [
            _FIELD("scan_platform", "System in this folder",
                   help="Optional canonical slug or platform name for a single-system root, such as psx or PlayStation. Leave empty to infer a system root from its folder name or a mixed root from its platform subfolders."),
        ],
    },
}


# --------------------------------------------------- out-of-tree backends --
#
# The four backends above are compiled in, and for a long time that was the
# whole list -- `build_library_from_config` was an if-chain, so the only way to
# teach ROMarr a new library server was to edit this file and ship a release.
# That is the wrong shape for the long tail. New self-hosted library servers
# appear faster than any one project can absorb them, some are private or
# pre-release and cannot be named in a public tree at all, and a house with an
# in-development server should not have to fork ROMarr to file into it.
#
# So a backend is registrable. A driver is a module that calls
# `register_library_backend` with a label, a field list and a builder; ROMarr
# then treats it exactly like a compiled-in one -- it appears in the Libraries
# page schema, routes by platform, redacts its secrets and imports into it,
# with no further wiring. Registration mutates LIBRARY_TYPES rather than
# shadowing it so every existing reader picks it up without knowing this
# mechanism exists.

#: kind -> callable(cfg) -> Library, for backends registered at runtime.
_REGISTERED: dict[str, callable] = {}


def register_library_backend(kind: str, *, label: str, build,
                             fields: list | None = None,
                             default_port: int = 0,
                             common_fields: bool = True) -> None:
    """Teach ROMarr a library backend defined outside this file.

    `build` takes the stored config dict and returns something satisfying the
    Library protocol. `fields` are added to the standard name/enable/url/path
    set unless `common_fields` is False, in which case they are the whole form.

    Re-registering a kind replaces it, so a driver can be reloaded in place;
    the compiled-in four are refused, because silently swapping the meaning of
    "romm" underneath an existing configuration would be a data-loss bug rather
    than an extension.
    """
    kind = (kind or "").strip().lower()
    if not kind:
        raise ValueError("a backend kind cannot be empty")
    if kind in LIBRARY_KINDS:
        raise ValueError(f"{kind!r} is a built-in backend and cannot be replaced")
    if not callable(build):
        raise TypeError("build must be callable")

    base = list(_COMMON_LIBRARY_FIELDS) if common_fields else []
    LIBRARY_TYPES[kind] = {
        "label": label,
        "default_port": default_port,
        "fields": base + list(fields or []),
        # Marks the row as not shipped with ROMarr, so the UI can say where it
        # came from instead of implying the project supports it.
        "external": True,
    }
    _REGISTERED[kind] = build
    log.info("registered library backend %r (%s)", kind, label)


def registered_backends() -> tuple[str, ...]:
    """Kinds added at runtime, in registration order."""
    return tuple(_REGISTERED)


def load_backend_plugins(directory: str | None = None) -> list[str]:
    """Import every driver in the backends directory.

    Drop-in rather than packaged: a driver is one file in a directory ROMarr
    is pointed at, which is the lowest-ceremony thing that works for a private
    or site-local backend -- no build, no publish, no entry point.

    A driver that raises is logged and skipped. One bad file must not stop the
    service, for the same reason one bad row in the settings file does not:
    the fix would then be locked behind the UI it prevented from starting.
    """
    import importlib.util

    from pathlib import Path

    root = Path(directory or os.environ.get("ROMARR_BACKENDS_DIR", "")
                or "/opt/romarr/backends")
    loaded: list[str] = []
    if not root.is_dir():
        return loaded

    for path in sorted(root.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                f"romarr_backend_{path.stem}", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as err:  # noqa: BLE001 - a driver may fail any way
            log.warning("library backend %s failed to load: %s: %s",
                        path.name, err.__class__.__name__, err)
            continue
        loaded.append(path.stem)
    return loaded


def redact_library(cfg: dict) -> dict:
    """A library configuration safe to send to a browser."""
    spec = LIBRARY_TYPES.get(str(cfg.get("type") or "").lower(), {})
    secrets = {f["name"] for f in spec.get("fields", []) if f["type"] == "secret"}
    return {
        k: (SECRET_PLACEHOLDER if k in secrets and v else v)
        for k, v in cfg.items()
    }


def merge_library_secrets(new: dict, old: dict | None) -> dict:
    """Keep the stored secret when the form sends back the placeholder."""
    if not old:
        return new
    spec = LIBRARY_TYPES.get(str(new.get("type") or "").lower(), {})
    for field in spec.get("fields", []):
        if field["type"] != "secret":
            continue
        name = field["name"]
        if new.get(name) in (SECRET_PLACEHOLDER, "", None):
            new[name] = old.get(name, "")
    return new


def build_library_from_config(cfg: dict):
    """Construct one backend from a stored library entry.

    Returns None for an unknown kind rather than raising: one bad row in the
    settings file must not stop the service from starting, or a typo in the
    Libraries page becomes an outage that cannot be fixed through the UI that
    caused it.
    """
    from .clients import Romm, RommConfig  # local import: avoids a cycle

    kind = str(cfg.get("type") or "").strip().lower()
    url = cfg.get("url", "")
    key = cfg.get("api_key", "")
    user = cfg.get("username", "")
    pw = cfg.get("password", "")

    if kind == "gaseous":
        return GaseousLibrary(GaseousConfig(base_url=url, api_key=key,
                                            username=user, password=pw))
    if kind == "retrom":
        return RetromLibrary(RetromConfig(base_url=url, api_key=key))
    if kind == "folder":
        return FolderLibrary(FolderConfig(root=cfg.get("path", ""),
                                          scan_platform=cfg.get("scan_platform", "")))
    if kind == "gameyfin":
        return GameyfinLibrary(FolderConfig(root=cfg.get("path", ""),
                                            scan_platform=cfg.get("scan_platform", "")))
    if kind == "romm":
        return Romm(RommConfig(base_url=url, username=user, password=pw,
                               api_token=key))
    # A registered driver is consulted after the built-ins, never before, so
    # no out-of-tree file can take over a shipped backend.
    builder = _REGISTERED.get(kind)
    if builder is not None:
        try:
            return builder(cfg)
        except Exception as err:  # noqa: BLE001 - a driver may fail any way
            log.warning("library backend %r failed to build: %s: %s",
                        kind, err.__class__.__name__, err)
            return None
    log.warning("ignoring library of unknown kind %r", kind)
    return None


def route_library(configs: list[dict], platform_slug: str) -> dict | None:
    """Which library entry a request for this platform belongs to.

    A platform rule wins over the default, because naming a platform is the more
    specific statement -- the same precedence a longest-prefix path mapping uses.
    With no rule and no default marked, the first enabled entry is used rather
    than none: an install with exactly one library must not have to know that
    "default" was a box it needed to tick.
    """
    enabled = [c for c in configs if c.get("enable", True)]
    if not enabled:
        return None
    if platform_slug:
        for cfg in enabled:
            platforms = cfg.get("platforms") or []
            if isinstance(platforms, str):
                platforms = [p.strip() for p in platforms.split(",") if p.strip()]
            if platform_slug in platforms:
                return cfg
    for cfg in enabled:
        if cfg.get("is_default"):
            return cfg
    return enabled[0]
