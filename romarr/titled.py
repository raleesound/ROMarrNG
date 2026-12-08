"""TitleDB integration for Nintendo Switch validation (issue #23).

Switch is the one platform with no No-Intro or Redump DAT, so the hash
verification every other platform rides does not exist for it. What the
preservation scene uses instead is TitleDB -- blawar's catalogue of every
Switch title ID, published as plain JSON on GitHub:

  https://github.com/blawar/titledb

Two files matter here:

  * ``versions.json`` (1.7MB) -- every title ID that has ever received an
    update, mapped to its full version history (version number -> release
    date). Small enough to fetch at startup and cache, and authoritative
    for the question "is this title ID real". This is what loads by
    default.

  * ``US.en.json`` and its regional siblings (65-95MB each) -- the same
    catalogue keyed by eShop product ID, with title IDs, names, descriptions, sizes and
    publishers. Heavy: loading one costs seconds of parse time and several
    hundred MB of RAM, which in a 512MB container is not a default. Opt in
    with ``TITLED_NAMES=1`` (region via ``TITLED_REGION``, default
    ``US.en``); the download is cached on disk under ROMARR_DATA and only
    re-fetched when missing or older than the TTL.

What neither file is needed for is telling a base game from its DLC and
its updates, or finding the latest version of a title -- that is arithmetic
on the title ID and a max() over the version history:

  * ``xxxxxxxxxxxx000`` -- base title (application)
  * base ID + ``0x1001`` through ``0x1fff`` -- DLC / add-on content
  * ``xxxxxxxxxxxx800`` -- update / patch of the base title
  * IDs below ``0100000000002000`` -- system titles (applets, services)

So a dump named ``[01007EF00011E000]`` is verifiable as a real title, its
kind, and its version history with only the small file loaded -- which is
what "only look for the latest version and see base games, DLC and
updates" from the issue actually requires.

Every network call here is best-effort with a disk cache and a short
timeout. TitleDB being down must never stop ROMarr from starting, and an
unreachable network with no cache degrades to an empty index that answers
"not in database" -- the honest verdict -- rather than a crash.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import requests

log = logging.getLogger(__name__)

#: Where the real TitleDB data lives. The website (titledb.com) is a JS
#: front-end over these files; the GitHub raw endpoint is the source of
#: truth and the one that answers a plain GET.
TITLED_RAW = "https://raw.githubusercontent.com/blawar/titledb/master"

#: How long a cached copy stays fresh. The catalogue grows with every
#: eShop release, but nothing here rots: a week-old index still knows
#: every title that existed a week ago.
CACHE_TTL_SECONDS = 7 * 24 * 3600

#: Seconds to wait on a fetch before giving up and using cache-or-nothing.
FETCH_TIMEOUT = 15

#: The boundary under which a base title ID is a system title rather than a
#: game. System applets and services live below it; the first real game
#: (1-2-Switch, 01000320000CC000) lives above.
SYSTEM_TID_BOUNDARY = 0x0100000000002000


@dataclass(frozen=True)
class SwitchTitle:
    """One entry from TitleDB."""

    title_id: str
    name: str = ""
    #: version number -> release date, straight from versions.json.
    versions: dict = field(default_factory=dict)
    #: Which region file this metadata came from ("" when names not loaded).
    region: str = ""
    size: int = 0
    publisher: str = ""
    description: str = ""
    release_date: str = ""

    @property
    def kind(self) -> str:
        """base | dlc | update | system -- arithmetic on the title ID."""
        return classify_tid(self.title_id)

    @property
    def latest_version(self) -> int:
        """The highest version number this title has ever received."""
        try:
            return max((int(v) for v in self.versions), default=0)
        except (TypeError, ValueError):
            return 0

    @property
    def display_name(self) -> str:
        name = self.name or "Unknown title"
        return f"{name} [{self.title_id}]"


def classify_tid(title_id: str) -> str:
    """What kind of Switch title an ID names, from the ID alone.

    Applications reserve a 0x2000-wide family: base at 0, update at
    0x800 and add-on content at 0x1001..0x1fff.
    """
    tid = str(title_id or "").strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{16}", tid):
        return "invalid"
    value = int(tid, 16)
    if value < SYSTEM_TID_BOUNDARY:
        return "system"
    low = value & 0x1FFF
    if low == 0:
        return "base"
    if low == 0x800:
        return "update"
    if 0x1001 <= low <= 0x1FFF:
        return "dlc"
    return "unknown"


def base_tid_of(title_id: str) -> str:
    """Return the application ID shared by an update and its add-on content."""
    tid = str(title_id or "").strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{16}", tid):
        return ""
    return f"{int(tid, 16) & ~0x1fff:016x}"


def _fetch_json(url: str, timeout: int = FETCH_TIMEOUT):
    """GET a JSON document, or None. Network failure is never an exception
    here: TitleDB being down is an operational fact, not a bug in ROMarr."""
    try:
        # TITLED_RAW is a fixed upstream catalogue host; region/version affect
        # only its path and cannot choose a destination server.
        response = requests.get(
            url, headers={"User-Agent": "romarr", "Accept": "application/json"},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        # Do not include the request URL or exception payload in logs; source
        # URLs can include provider credentials or user search data.
        log.warning("TitleDB fetch failed: %s", exc.__class__.__name__)
        return None


def _cache_path(cache_dir: Optional[str | Path], name: str) -> Optional[Path]:
    if not cache_dir:
        return None
    try:
        path = Path(cache_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path / name
    except OSError as exc:
        log.warning("TitleDB cache dir %s unusable: %s", cache_dir, exc)
        return None


def _load_cached_or_fetch(name: str, url: str,
                          cache_dir: Optional[str | Path]):
    """Fresh cache -> cache -> network -> None, in that order of preference.

    The cache-first order is deliberate: startup should not depend on
    GitHub being reachable, and a week-old catalogue is still a catalogue.
    """
    cached = _cache_path(cache_dir, name)
    if cached and cached.exists():
        age = time.time() - cached.stat().st_mtime
        if age < CACHE_TTL_SECONDS:
            try:
                return json.loads(cached.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.warning("TitleDB cache %s unreadable: %s", cached, exc)
        else:
            log.info("TitleDB cache %s is %dh old; refreshing", name,
                     int(age // 3600))
    data = _fetch_json(url)
    if data is not None and cached:
        try:
            cached.write_text(json.dumps(data), encoding="utf-8")
        except OSError as exc:
            log.warning("could not write TitleDB cache %s: %s", cached, exc)
    if data is None and cached and cached.exists():
        # Stale cache beats no cache: every title in it was real once, and
        # "not in database" for a title the week-old file knows is a worse
        # answer than a slightly old yes.
        try:
            log.warning("TitleDB unreachable; using stale cache %s", name)
            return json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return data


@dataclass
class TitleDBIndex:
    """The Switch catalogue, queryable offline.

    `by_id` always reflects versions.json (the authoritative ID list).
    Names, sizes and publishers appear only when a region file has been
    loaded -- see `load_names`, and the module docstring for why that is
    not the default.
    """

    by_id: dict[str, SwitchTitle] = field(default_factory=dict)
    #: Set when a region file supplied names, so callers can tell "no such
    #: title" from "no names loaded".
    names_loaded: bool = False
    region: str = ""
    _by_name: dict[str, list[str]] = field(default_factory=dict)

    # Backwards-compatible alias: earlier code (and the status page) read
    # `.titles`; one name should win, but breaking the app.py wiring over a
    # rename is not a trade worth making.
    @property
    def titles(self) -> dict[str, SwitchTitle]:
        return self.by_id

    def __len__(self) -> int:
        return len(self.by_id)

    def lookup_by_id(self, title_id: str) -> Optional[SwitchTitle]:
        """A title by ID, tolerating case and a 0x prefix."""
        tid = str(title_id or "").strip().lower().removeprefix("0x")
        return self.by_id.get(tid)

    def search_by_name(self, query: str) -> list[SwitchTitle]:
        """Partial case-insensitive name search. Empty without `load_names`
        -- versions.json carries IDs and dates, not names."""
        text = str(query or "").strip().lower()
        if not text or not self._by_name:
            return []
        seen: set[str] = set()
        out: list[SwitchTitle] = []
        for name, tids in self._by_name.items():
            if text in name:
                for tid in tids:
                    if tid not in seen and tid in self.by_id:
                        seen.add(tid)
                        out.append(self.by_id[tid])
        return out

    def family_of(self, title_id: str) -> dict[str, list[SwitchTitle]]:
        """Base game, its DLC and its updates, grouped by kind.

        Match the application family across the update and DLC ranges.
        """
        base = base_tid_of(title_id)
        if not base:
            return {}
        groups: dict[str, list[SwitchTitle]] = {
            "base": [], "dlc": [], "update": []}
        for tid, title in self.by_id.items():
            if base_tid_of(tid) == base:
                kind = classify_tid(tid)
                if kind in groups:
                    groups[kind].append(title)
        return groups

    def add(self, title: SwitchTitle) -> None:
        old = self.by_id.get(title.title_id)
        if old and old.name:
            self._by_name[old.name.lower()] = [
                tid for tid in self._by_name.get(old.name.lower(), []) if tid != title.title_id]
        self.by_id[title.title_id] = title
        if title.name:
            key = title.name.lower()
            self._by_name.setdefault(key, []).append(title.title_id)

    def load_names(self, region: Optional[str] = None,
                   cache_dir: Optional[str | Path] = None) -> int:
        """Fetch a region file and merge names into this index.

        Returns how many titles gained a name. The file is large (65-95MB);
        the cache makes it a one-time cost per TTL.
        """
        return load_names_into(self, region=region, cache_dir=cache_dir)


def _default_cache_dir() -> str:
    """Beside ROMarr's own store, so the cache lives and dies with the
    install and survives container restarts on a mounted volume."""
    data = os.environ.get("ROMARR_DATA", "/opt/romarr/romarr.json")
    return str(Path(data).parent / "titledb")


def fetch_versions(cache_dir: Optional[str | Path] = None) -> Optional[dict]:
    """versions.json: {title_id: {version_number: release_date}}."""
    return _load_cached_or_fetch(
        "versions.json", f"{TITLED_RAW}/versions.json",
        cache_dir if cache_dir is not None else _default_cache_dir())


def build_index(cache_dir: Optional[str | Path] = None,
                *, with_names: Optional[bool] = None) -> TitleDBIndex:
    """Build the catalogue from versions.json, names optional.

    `with_names` defaults to the TITLED_NAMES environment variable, which
    defaults to off: a 90MB region file is seconds of parse time and
    several hundred MB of RAM, and validation does not need it. ID
    existence, kind, family and version history all come from the small
    file.
    """
    index = TitleDBIndex()
    versions = fetch_versions(cache_dir)
    if versions:
        for tid, history in versions.items():
            tid_norm = str(tid).strip().lower()
            if not re.fullmatch(r"[0-9a-f]{16}", tid_norm):
                continue
            index.add(SwitchTitle(
                title_id=tid_norm,
                versions=history if isinstance(history, dict) else {}))
        # TitleDB records patch histories under application IDs as well as
        # update IDs. Keep the raw application history for lookup and expose
        # their union under the actual patch ID for acquisition.
        for title in list(index.by_id.values()):
            if title.kind != "base":
                continue
            patch_id = f"{int(title.title_id, 16) + 0x800:016x}"
            existing = index.by_id.get(patch_id)
            history = dict(existing.versions) if existing else {}
            history.update({v: date for v, date in title.versions.items()
                            if str(v).isdigit() and int(v) > 0})
            if history:
                index.add(SwitchTitle(title_id=patch_id, versions=history))
        log.info("TitleDB: indexed %d Switch title IDs", len(index))
    else:
        log.warning("TitleDB: versions.json unavailable; Switch validation "
                    "will answer 'not in database' for every title")

    load_names = with_names
    if load_names is None:
        load_names = os.environ.get("TITLED_NAMES", "").lower() in (
            "1", "true", "yes", "on")
    if load_names:
        index.load_names(cache_dir=cache_dir)
    return index


def load_names_into(index: TitleDBIndex,
                    region: Optional[str] = None,
                    cache_dir: Optional[str | Path] = None) -> int:
    """Fetch a region file and merge names into an existing index.

    Returns how many titles gained a name. The file is large (65-95MB);
    the cache makes it a one-time cost per TTL.
    """
    region = (region or os.environ.get("TITLED_REGION", "US.en")).strip()
    data = _load_cached_or_fetch(
        f"{region}.json", f"{TITLED_RAW}/{region}.json",
        cache_dir if cache_dir is not None else _default_cache_dir())
    if not isinstance(data, dict):
        log.warning("TitleDB: region file %s unavailable", region)
        return 0
    named = 0
    seen = set()
    for tid, row in data.items():
        if not isinstance(row, dict):
            continue
        tid_norm = str(row.get("id") or tid).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{16}", tid_norm):
            continue
        if not isinstance(row, dict):
            continue
        if tid_norm in seen:
            continue
        seen.add(tid_norm)
        name = str(row.get("name") or "").strip()
        try:
            size = max(0, int(row.get("size") or 0))
        except (ValueError, TypeError):
            size = 0
        existing = index.by_id.get(tid_norm)
        title = SwitchTitle(
            title_id=tid_norm,
            name=name,
            versions=existing.versions if existing else {},
            region=region,
            size=size,
            publisher=str(row.get("publisher") or ""),
            description=str(row.get("description") or ""),
            release_date=str(row.get("releaseDate") or ""),
        )
        index.add(title)
        if name:
            named += 1
    index.names_loaded = True
    index.region = region
    log.info("TitleDB: %d titles named from %s", named, region)
    return named


def validate_switch_rom(filename: str, title_id: Optional[str] = None,
                        index: Optional[TitleDBIndex] = None) -> dict:
    """Validate a Switch ROM against TitleDB.

    Three identifiers, in order of trust: an explicit title ID, a 16-hex
    ID in the filename (every scene dump carries one in brackets), then a
    name search when the region file is loaded. The verdicts stay honest
    about which was used.

    "not_in_database" is deliberately NOT a failure verdict: a new release
    ahead of the catalogue refresh, or an index built without names, lands
    there, and treating absence as proof of badness is the same mistake
    dat.py's UNKNOWN exists to avoid.
    """
    result = {
        "valid": False,
        "status": "unknown",
        "title": None,
        "kind": "",
        "latest_version": 0,
        "details": "",
    }

    tid = str(title_id or "").strip()
    if not tid:
        # A Switch title ID is exactly 16 hex digits; word-boundary it so a
        # 19-digit serial in a filename cannot masquerade as one.
        matches = re.findall(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{16})(?![0-9A-Fa-f])",
                             str(filename or ""))
        tid = matches[0] if matches else ""

    if tid and classify_tid(tid) == "invalid":
        result["status"] = "invalid_id"
        result["details"] = f"{tid!r} is not a 16-hex-digit title ID"
        return result

    if tid:
        result["kind"] = classify_tid(tid)
        if index is not None:
            title = index.lookup_by_id(tid)
            if title:
                result["status"] = "verified"
                result["title"] = title
                result["valid"] = True
                result["latest_version"] = title.latest_version
                result["details"] = f"Verified: {title.display_name}"
                return result
            result["status"] = "not_in_database"
            result["details"] = (
                f"Title ID {tid.upper()} ({result['kind']}) is not in the "
                f"loaded TitleDB index"
                + ("" if index.names_loaded else
                   " (names not loaded; ID list only)"))
            return result
        # No index: the ID is still classifiable, which is more than nothing.
        result["status"] = "classified_only"
        result["details"] = (f"{tid.upper()} parses as a {result['kind']} "
                             f"title, but no TitleDB index is loaded")
        return result

    if index is not None and index.names_loaded:
        basename = re.sub(r"\.[^.]+$", "", str(filename or ""))
        matches = index.search_by_name(basename)
        if matches:
            result["status"] = "matched_by_name"
            result["title"] = matches[0]
            result["kind"] = matches[0].kind
            result["latest_version"] = matches[0].latest_version
            result["valid"] = True
            result["details"] = f"Found {len(matches)} matching title(s) by name"
            return result

    result["status"] = "no_identifier"
    result["details"] = ("Could not extract a title ID from the filename"
                         + ("" if (index and index.names_loaded) else
                            " and no names are loaded for a name search"))
    return result


def identify_switch_rom(path: str | Path, *, index: Optional[TitleDBIndex] = None,
                        keys_path: str | Path | None = None,
                        filename: str | None = None) -> dict:
    """Identify a package from bounded embedded metadata, then its filename.

    Catalogue existence, embedded identity and checksum verification are
    different facts. Keep each visible, including why binary identification
    was unavailable. An ambiguous or structurally damaged package never
    becomes a confident match merely because its outer filename names a game.
    """
    from .switch_metadata import inspect_switch_file

    name = Path(filename if filename is not None else path).name
    metadata = inspect_switch_file(path, keys_path=keys_path)
    candidates = [asdict(candidate) for candidate in metadata.candidates]
    filename_ids = list(dict.fromkeys(tid.lower() for tid in re.findall(
        r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{16})(?![0-9A-Fa-f])", name)))
    filename_id = filename_ids[0] if filename_ids else ""
    version_tag = _FILE_VERSION_TAG.search(name)
    named_version = int(version_tag[1]) if version_tag else None
    diagnostics = list(metadata.details)
    blocked = metadata.status in ("ambiguous", "invalid")
    version_conflict = False
    binary = metadata.status == "identified" and bool(metadata.title_id)
    raw_id = str(metadata.title_id or "").lower()
    title_id = raw_id
    family = str(metadata.base_title_id or "").lower()
    scope = "content"

    # A game card can carry only the ticket of its bundled update. That
    # ticket identifies a family, not the content type of the whole card.
    # Keep the actual ticket IDs, and never route such a cartridge as an update.
    ticket_family = (binary and metadata.source == "ticket"
                     and Path(name).suffix.lower() in (".xci", ".xcz"))
    if ticket_family:
        title_id = family or base_tid_of(raw_id)
        scope = "family"
        diagnostics.append("The ticket identifies the game family; cartridge "
                           "content type and version need readable NCA metadata.")

    if binary:
        result = validate_switch_rom(name, title_id=title_id, index=index)
        candidate_ids = {str(row.get("title_id") or "").lower()
                         for row in candidates} | {title_id}
        conflict = any(
            (base_tid_of(tid) != family if ticket_family and family else
             tid not in candidate_ids) for tid in filename_ids)
        result.update(
            title_id=title_id, base_title_id=family or base_tid_of(title_id),
            kind="unknown" if ticket_family else str(metadata.kind or result["kind"]),
            source=str(metadata.source or ""),
            file_version=None if ticket_family else metadata.version,
            version_source="cnmt" if metadata.version is not None and not ticket_family else "",
        )
        version_conflict = (not ticket_family and metadata.version is not None
                            and named_version is not None and metadata.version != named_version)
        # Keep a labelled filename version only if it describes this content.
        # The catalogue's latest_version is never an installed-file version.
        if (result["file_version"] is None and not conflict and not ticket_family
                and named_version is not None):
            result.update(file_version=named_version, version_source="filename")
        if conflict:
            diagnostics.append("The filename title ID disagrees with embedded "
                               "metadata; review it before routing or renaming.")
        if version_conflict:
            diagnostics.append("The filename version disagrees with embedded "
                               "CNMT metadata; the embedded version is used.")
    elif blocked:
        result = {
            "valid": False, "status": metadata.status, "title": None,
            "kind": "", "latest_version": 0, "details": "",
            "title_id": "", "base_title_id": "", "source": "",
            "file_version": None, "version_source": "",
        }
        conflict = False
    else:
        result = validate_switch_rom(name, index=index)
        title = result.get("title")
        title_id = str(getattr(title, "title_id", "") or filename_id).lower()
        result.update(
            title_id=title_id, base_title_id=base_tid_of(title_id),
            source="filename" if filename_id else "name" if title else "",
            file_version=named_version if title_id else None,
            version_source="filename" if named_version is not None and title_id else "",
        )
        scope = "name" if result["source"] == "name" else "content"
        conflict = len(filename_ids) > 1
        if conflict:
            diagnostics.append("The filename contains multiple title IDs; "
                               "review the package before routing or renaming.")

    if result.get("status") == "verified":
        result["details"] = "Title ID is in TitleDB; file bytes are not verified."
    if diagnostics:
        result["details"] = " ".join(filter(None, [result.get("details", ""), *diagnostics]))
    result.update(
        metadata_status=metadata.status, metadata_details=diagnostics,
        metadata_complete=getattr(metadata, "complete", True),
        candidates=candidates, raw_title_id=raw_id, identity_scope=scope,
        filename_title_id=filename_id, filename_conflict=conflict,
        filename_version=named_version, filename_version_conflict=version_conflict,
        requires_review=(blocked or conflict or version_conflict
                         or metadata.status == "unavailable"), checksum_verified=False,
    )
    content_ids = {str(row.get("title_id") or "").lower()
                   for row in candidates if row.get("title_id")}
    result["routing_eligible"] = (
        not result["requires_review"] and scope == "content"
        and len(content_ids) <= 1
        and ((result["source"] in ("cnmt", "nca_header") and result["metadata_complete"])
             or result["source"] == "filename"
             or (result["source"] == "ticket" and filename_ids == [title_id])))
    return result


SWITCH_COLLECTION = "TitleDB (Switch)"
_VERSION_TAG = re.compile(r"\[v(\d+)\]", re.I)
_FILE_VERSION_TAG = re.compile(r"(?:\[v|(?<![0-9a-z])v)(\d+)\]?(?=$|[^0-9a-z])", re.I)
_TITLE_TAG = re.compile(r"\[([0-9a-f]{16})\]", re.I)


def collection_plan(index: TitleDBIndex, present, *, query="", kinds="base",
                    latest_only=True) -> dict:
    """Plan catalogue identities; filename presence never proves good bytes."""
    if isinstance(kinds, str):
        kinds = kinds.split(",")
    selected = set(kinds or ())
    if not selected or not selected <= {"base", "dlc", "update"}:
        return {"error": "Select base, dlc and/or update title kinds."}
    query = str(query or "").strip().lower()
    if not query:
        return {"error": "Enter a Switch title name or title ID to limit the set."}
    if not index.by_id:
        return {"error": "TitleDB is empty. Reload DATs to load the catalogue."}
    found = {}
    for name in present:
        tag = _TITLE_TAG.search(name)
        if tag:
            version = _VERSION_TAG.search(name)
            found.setdefault(tag[1].lower(), set()).add(int(version[1]) if version else None)
    titles = []
    for title in sorted(index.by_id.values(), key=lambda t: t.title_id):
        if title.kind not in selected:
            continue
        base = index.lookup_by_id(base_tid_of(title.title_id))
        family_name = base.name if base else ""
        if not any(query in value.lower() for value in (
                title.name, title.title_id, family_name, base_tid_of(title.title_id))):
            continue
        versions = ([0] if title.kind == "base" else
                    sorted({int(v) for v in title.versions if str(v).isdigit()}))
        wanted_versions = ([max(versions)] if latest_only else versions) if versions else [None]
        for version in wanted_versions:
            label = title.name or (family_name if title.kind == "update" else "")
            name = (f"{label} [{title.title_id}]" if label else f"[{title.title_id}]") + (f" [v{version}]" if version is not None else "")
            have = title.title_id in found and (version is None or version in found[title.title_id])
            titles.append({"name": name, "parent": base_tid_of(title.title_id),
                           "title_id": title.title_id, "kind": title.kind,
                           "version": version,
                           "status": "unknown" if have else "missing",
                           "why": f"{title.kind}; " + (f"catalogue version {version}" if version is not None
                                                       else "version history unavailable")
                                  + "; identity and version evidence only, not checksum verification",
                           "discarded": [], "outside_preference": False,
                           "translation": False})
    have = sum(t["status"] != "missing" for t in titles)
    return {"dat": SWITCH_COLLECTION, "dat_version": "cached catalogue",
            "platform": "switch", "titles": titles,
            "policy": {"query": query, "kinds": sorted(selected), "latest_only": latest_only},
            "counts": {"expected": len(titles), "have": have, "missing": len(titles)-have,
                       "unknown": have, "verified": 0, "bad": 0,
                       "excluded": 0, "region_omitted": 0}}
