"""A bounded, platform-aware browse/search view over loaded preservation DATs.

DATs describe verified dumps, not popularity or release dates. This module
keeps that distinction in the result shape and uses an opaque, stable key for
each system/title pair so a consumer never has to pretend it is an IGDB ID.
"""

from __future__ import annotations

import hashlib
import re
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from operator import itemgetter

from .collections import Policy, build_plan
from .dat import Dat, Game, base_title
from .platforms import PLATFORMS, Platform, resolve
from .popular_seed import SeedEntry, load_popular_seed

MAX_LIMIT = 50
MAX_OFFSET = 10000
_VALID_KEY = re.compile(r"^dat-[0-9a-f]{64}$")
_SKIP_LABELS = {"nintendo", "sega", "atari", "playstation", "xbox", "pc"}


def _normalise(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value or "").encode(
        "ascii", "ignore"
    ).decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_value.lower()).strip()


#: Shortest label that may match inside a DAT header. Three characters admits
#: the systems whose real name is an abbreviation ("Microsoft - MSX", "The 3DO
#: Company - 3DO", "Sega - 32X"); two would admit "ds" and "gb", which are
#: too easy to meet by accident. Matches are whole words either way.
_MIN_LABEL = 3
_DEFAULT_REGIONS = ("usa", "world", "europe", "japan")


@lru_cache(maxsize=1)
def _platform_labels() -> tuple[tuple[Platform, frozenset[str]], ...]:
    """Every non-digital platform with the normalised labels it may match by.

    A label is the display name, a declared alias, or the slug when the slug is
    a plain word: "3do" names the 3DO only as its slug. PLATFORMS is a module
    constant, so this is computed once.
    """
    table = []
    for platform in PLATFORMS:
        if platform.media == "digital":
            continue
        labels = {_normalise(label) for label in (platform.name, *platform.aliases)}
        if re.fullmatch(r"[a-z0-9]+", platform.slug):
            labels.add(platform.slug)
        table.append((platform, frozenset(
            label for label in labels
            if len(label) >= _MIN_LABEL and label not in _SKIP_LABELS
        )))
    return tuple(table)


def platform_for_dat_name(name: str) -> Platform | None:
    """Resolve a DAT header to the closest declared ROMarr platform label.

    DAT publishers commonly prefix the system name with its manufacturer
    ("Nintendo - Game Boy Advance"). Exact ROMarr names remain the strongest
    match; otherwise the longest declared whole-label match wins. Ambiguous
    labels stay unmatched and are reported to the operator.
    """
    direct = resolve(name)
    if direct is not None and direct.media != "digital":
        return direct

    haystack = f" {_normalise(name)} "
    matches: dict[str, tuple[int, Platform]] = {}
    for platform, labels in _platform_labels():
        best = max((len(label) for label in labels
                    if f" {label} " in haystack), default=0)
        if best:
            matches[platform.slug] = (best, platform)
    if not matches:
        return None
    longest = max(score for score, _ in matches.values())
    winners = [platform for score, platform in matches.values() if score == longest]
    return winners[0] if len(winners) == 1 else None


@dataclass(frozen=True)
class DatCatalogEntry:
    key: str
    title: str
    platform: Platform
    dat_name: str
    dat_version: str
    entry_name: str
    variants: int

    def as_dict(self) -> dict:
        return {
            "id": self.key,
            "catalogProvider": "dat",
            "catalogId": self.key,
            "title": self.title,
            "summary": f"Listed in {self.dat_name}"
            + (f" · {self.dat_version}" if self.dat_version else ""),
            "coverUrl": "",
            "releaseDate": "",
            "platforms": [self.platform.name],
            "platformOptions": [
                {"key": self.platform.slug, "name": self.platform.name}
            ],
            "genres": [],
            "source": "DAT",
            "dat": {
                "name": self.dat_name,
                "version": self.dat_version,
                "entry": self.entry_name,
                "variants": self.variants,
            },
        }


def _entry_key(platform_slug: str, dat_name: str, group_key: str) -> str:
    payload = "\0".join(
        (_normalise(platform_slug), _normalise(dat_name), _normalise(group_key))
    )
    return "dat-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


# "Legend of Zelda, The - A Link to the Past": the DATs move a leading English
# article behind a comma, before a subtitle, a disc marker or the end.
_TRAILING_ARTICLE = re.compile(r",\s+(?:the|an|a)(?=\s*$|\s+-\s|\s+\()", re.I)
_LEADING_ARTICLE = re.compile(r"^(?:the|an|a) ")


def _match_title(value: str) -> str:
    """`value` normalised for ranking, without its article, as library sort does.

    "Legend of Zelda, The - A Link to the Past", "The Legend of Zelda - A Link
    to the Past" and "Legend of Zelda - A Link to the Past" all give "legend of
    zelda a link to the past". Only a leading article goes (or its trailing
    comma form); "a" or "the" alone is kept, so nothing becomes empty. Titles
    and queries both go through this, so they compare like for like.
    """
    normalized = _normalise(_TRAILING_ARTICLE.sub("", value, count=1))
    return _LEADING_ARTICLE.sub("", normalized, count=1)


def _regions(
    preferred_regions: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...]:
    return tuple(
        str(region).strip().lower()
        for region in (preferred_regions or _DEFAULT_REGIONS)
        if str(region).strip()
    ) or _DEFAULT_REGIONS


# One catalog row: its sort key (normalised title, platform slug, key), the
# entry, the title as search ranks it (`_match_title`), its order within a
# search tier (`_tier_order`) and its place in the Popular list
# (`_popular_order`), both moved forward for a seeded title (`_seeded`). The normalised title doubles as the plain substring
# haystack.
_Row = tuple[str, str, str, DatCatalogEntry, str, int, int]
_sort_key = itemgetter(0, 1, 2)

# A Wii U title the DAT names only by its 16-hex title ID ("000500001f940e00
# (Unknown)") says nothing a person could search for or recognise.
_TITLE_ID = re.compile(r"[0-9a-f]{16}")

# A dump that is not a retail release: a prototype, a beta or alpha, a demo
# (a Japanese "taikenban" is one), a sample or kiosk unit, a debug build, a
# pirate cart, a BIOS or system program, an enhancement chip. No-Intro and
# Redump put these flags in the entry name's brackets.
_NOT_A_RELEASE = re.compile(
    r"\((?:[^()]*\b)?(?:proto(?:type)?|beta|alpha|demo|sample|kiosk|debug)\b[^()]*\)"
    r"|\((?:(?:tentou )?taikenban|pirate|bios|(?:test )?program|enhancement chip)\)"
    r"|^\[bios\]",
    re.I,
)

# Titles that are not one game: a cheat device, an "N in 1" compilation cart,
# and the second and later discs of a multi-disc game (disc 1 stands for it).
_NOT_ONE_GAME = re.compile(
    r"\b(?:action replay|gameshark|game genie|code breaker|xploder)\b"
    r"|\b\d+[ -]in[ -]1\b"
    r"|\(disc (?:[2-9]|\d{2,})\)",
    re.I,
)


def _platform_rows(dats: tuple[Dat, ...], platform: Platform,
                   regions: tuple[str, ...], policy: Policy | None,
                   seed: tuple[SeedEntry, ...] = ()) -> list[_Row]:
    """The catalog rows one platform contributes, sorted.

    `dats` are the DATs that map to `platform`, in catalog order. Titles are
    deduplicated per (platform, title), so DATs of different platforms never
    affect each other: building one platform alone gives exactly the rows the
    whole catalog would hold for it. `seed` is the platform's popularity seed
    entries (`_seeded`).
    """
    rows: list[_Row] = []
    seen: set[str] = set()
    for dat in dats:
        chosen = (dat.one_game_one_rom(list(regions)) if policy is None else
                  {title.name: dat.games[title.name]
                   for title in build_plan(dat, {}, policy).titles})
        group_keys: dict[str, str] = {}
        variant_counts: dict[str, int] = {}
        release_counts: dict[str, int] = {}
        for candidate in dat.games.values():
            group_key = dat.group_key(candidate.name)
            group_keys[candidate.name] = group_key
            variant_counts[group_key] = variant_counts.get(group_key, 0) + 1
            if not _NOT_A_RELEASE.search(candidate.name):
                release_counts[group_key] = release_counts.get(group_key, 0) + 1
        for game in sorted(chosen.values(), key=lambda row: _normalise(row.name)):
            group_key = group_keys[game.name]
            title = base_title(group_key)
            normalized_title = _normalise(title)
            if (not normalized_title or normalized_title in seen
                    or _TITLE_ID.fullmatch(normalized_title)):
                continue
            seen.add(normalized_title)
            key = _entry_key(platform.slug, dat.name, group_key)
            match_title = _match_title(title)
            variants = variant_counts[group_key]
            rows.append((normalized_title, platform.slug, key, DatCatalogEntry(
                key=key,
                title=title,
                platform=platform,
                dat_name=dat.name[:160],
                dat_version=dat.version[:80],
                entry_name=game.name[:512],
                variants=variants,
            ), match_title, _tier_order(variants, match_title),
                _popular_order(release_counts.get(group_key, 0), title,
                               match_title)))
    if seed:
        rows = _seeded(rows, seed)
    rows.sort(key=_sort_key)
    return rows


class _CatalogView:
    """The catalog of one loaded DAT set under one region list and policy.

    Building the catalog runs the collection planner over every title of
    every DAT, which takes seconds with a full No-Intro/Redump set. The view
    builds each platform once, on first use, and keeps it until the DATs or
    the settings change, so a search for three systems never pays for the
    other fifty and a repeated search pays for nothing.

    It holds strong references to the DATs it was built from and compares
    them by identity. A held object cannot be freed, so its identity cannot be
    recycled for a different DAT. A DAT is not edited once the index holds it:
    `reload_dats` builds new `Dat` objects into a new `DatIndex`. The name,
    version and game count are compared as well, as a cheap guard should that
    ever stop being true.
    """

    _SUBSETS = 16

    def __init__(self, dats: list[Dat], regions: tuple[str, ...],
                 policy: Policy | None):
        self.dats = tuple(dats)
        self.fingerprint = _fingerprint(self.dats)
        self.regions = regions
        self.policy = policy
        self.lock = threading.Lock()
        # DATs sort by name then version, so the winner between two versions
        # of one system's DAT is deterministic.
        ordered = sorted(
            self.dats,
            key=lambda dat: (_normalise(dat.name), _normalise(dat.version)),
        )
        by_slug: dict[str, list[Dat]] = {}
        self.platforms: dict[str, Platform] = {}
        unmatched: set[str] = set()
        for dat in ordered:
            platform = platform_for_dat_name(dat.name)
            if platform is None:
                unmatched.add(str(dat.name or "Unnamed DAT")[:160])
                continue
            by_slug.setdefault(platform.slug, []).append(dat)
            self.platforms[platform.slug] = platform
        self.dats_by_slug = {slug: tuple(group) for slug, group in by_slug.items()}
        # Read once per view: a reload or a settings change rereads the file.
        self.seed = load_popular_seed()
        self.unmatched = sorted(unmatched, key=_normalise)
        self._rows: dict[str, list[_Row]] = {}
        self._subsets: OrderedDict[frozenset[str], list[_Row]] = OrderedDict()
        self._all: list[_Row] | None = None
        self._by_key: dict[str, DatCatalogEntry] | None = None

    def matches(self, dats: list[Dat], regions: tuple[str, ...],
                policy: Policy | None) -> bool:
        return (len(dats) == len(self.dats)
                and all(a is b for a, b in zip(dats, self.dats))
                and _fingerprint(dats) == self.fingerprint
                and regions == self.regions and policy == self.policy)

    def _platform(self, slug: str) -> list[_Row]:
        # The lock is held for one platform's build at a time, not for a whole
        # merge: a search for three systems is never stuck behind a warm-up
        # that is planning all of them.
        with self.lock:
            rows = self._rows.get(slug)
            if rows is None:
                rows = _platform_rows(self.dats_by_slug[slug], self.platforms[slug],
                                      self.regions, self.policy,
                                      self.seed.get(slug, ()))
                self._rows[slug] = rows
            return rows

    def rows(self, slugs: set[str] | None = None) -> list[_Row]:
        """Rows for `slugs` (every platform when None), in catalog order."""
        if slugs is None:
            if self._all is None:
                merged = self._merge(self.dats_by_slug)
                with self.lock:
                    if self._all is None:
                        self._all = merged
            return self._all
        wanted = frozenset(slug for slug in slugs if slug in self.dats_by_slug)
        with self.lock:
            everything = self._all
            if everything is not None and len(wanted) == len(self.dats_by_slug):
                return everything
            cached = self._subsets.get(wanted)
            if cached is not None:
                self._subsets.move_to_end(wanted)
                return cached
        if everything is not None:
            rows = [row for row in everything if row[1] in wanted]
        else:
            rows = self._merge(wanted)
        with self.lock:
            self._subsets[wanted] = rows
            if len(self._subsets) > self._SUBSETS:
                self._subsets.popitem(last=False)
        return rows

    def _merge(self, slugs) -> list[_Row]:
        # Each platform's rows are already sorted; one stable sort over their
        # concatenation is the order the whole catalog has always had.
        merged = [row for slug in slugs for row in self._platform(slug)]
        merged.sort(key=_sort_key)
        return merged

    def entry(self, key: str) -> DatCatalogEntry | None:
        rows = self.rows()
        with self.lock:
            if self._by_key is None:
                by_key: dict[str, DatCatalogEntry] = {}
                for row in rows:
                    by_key.setdefault(row[2], row[3])
                self._by_key = by_key
            return self._by_key.get(key)


def _fingerprint(dats) -> tuple:
    return tuple((dat.name, dat.version, len(dat.games)) for dat in dats)


_view_lock = threading.Lock()
_view_cache: _CatalogView | None = None
_dat_load = 0


def _catalog_view(
    dats: list[Dat], preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None,
) -> _CatalogView:
    """The cached view for this DAT set and these settings.

    One view is kept: a service has one loaded DAT set, and a reload or a
    settings change replaces the view rather than adding a second one.
    """
    global _view_cache
    regions = _regions(preferred_regions)
    with _view_lock:
        view = _view_cache
        if view is None or not view.matches(dats, regions, policy):
            view = _CatalogView(dats, regions, policy)
            _view_cache = view
        return view


def begin_dat_load() -> int:
    """Number a DAT load. Call it when the load happens, before its warm-up.

    The newest number is the only one a warm-up may build for: an older
    warm-up that runs late, after a reload or after requests have already
    built the newer catalog, does nothing.
    """
    global _dat_load
    with _view_lock:
        _dat_load += 1
        return _dat_load


def warm_dat_catalog(
    dats: list[Dat], preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None, *, generation: int | None = None,
) -> bool:
    """Build the whole catalog now, so the first search after a reload is fast.

    `generation` is the number `begin_dat_load` gave this load. A warm-up for
    any load but the newest does nothing, so a slow warm-up of DATs a reload
    has replaced never evicts the view of the newer DATs, whether a newer
    warm-up or a request built it. Returns False when it was skipped.

    Readers never see a partly built view: each platform's rows, and each
    merged list, are stored only once complete, under the view's lock. A
    request for a platform the warm-up is building waits for that build.
    """
    global _view_cache
    regions = _regions(preferred_regions)
    with _view_lock:
        if generation is not None and generation != _dat_load:
            return False
        view = _view_cache
        if view is None or not view.matches(dats, regions, policy):
            view = _CatalogView(dats, regions, policy)
            _view_cache = view
    view.rows()
    return True


def _selected_entries(
    dats: list[Dat], preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None,
) -> list[DatCatalogEntry]:
    return [row[3] for row in _catalog_view(dats, preferred_regions, policy).rows()]


def _tier_order(variants: int, match_title: str) -> int:
    """A row's place within a search tier, lowest first, as one int.

    More DAT variants first (a title released in many regions and revisions
    is a bigger release than a one-off), then a shorter title. A title is far
    shorter than _TIER_SPAN, so this orders exactly as (-variants, length)
    would, and the search sorts on a stored int rather than calling a key. A
    title the popularity seed lists goes before these (`_seeded`).
    """
    return len(match_title) - variants * _TIER_SPAN


_TIER_SPAN = 1 << 20
_tier_key = itemgetter(5)


def _popular_order(releases: int, title: str, match_title: str) -> int:
    """A row's place in the Popular list (an empty query), lowest first.

    A title the popularity seed lists goes before these (`_seeded`). The DATs
    carry no popularity data, so Popular uses the search's in-tier
    signal over every row: more variants first, then a shorter title. Only
    retail dumps count as variants here, so a homebrew title with thirty
    numbered prototypes does not outrank Super Mario Bros. 3. A title with no
    retail dump at all, or one that is not a single game (a cheat device, an
    "N in 1" cart, disc 2 of a set), goes after every other row, ordered the
    same way among themselves: Popular still lists the whole catalog, so
    paging through it reaches every row, but none of those open it.
    """
    order = _tier_order(releases, match_title)
    if not releases or _NOT_ONE_GAME.search(title):
        order += _LAST
    return order


_LAST = 1 << 40
# A seeded order is far below any unseeded one, and leaves room under each
# seed place for a row's own order (|_tier_order| < _SEED_STEP): sales-seeded
# titles first, most sales first, then rank-seeded ones, lowest rank first.
_SEED_STEP = 1 << 48
_BY_SALES = -(1 << 100)
_BY_RANK = -(1 << 90)

# Roman numerals as a sequel number; "I", "V" and "X" alone are as often a
# letter ("Mega Man X", "Pokemon X"), so they are left alone.
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8",
          "ix": "9", "xi": "11", "xii": "12", "xiii": "13", "xiv": "14",
          "xv": "15", "xvi": "16", "xvii": "17", "xviii": "18", "xix": "19",
          "xx": "20"}
_SEED_FILLER = frozenset({"and", "version"})
_DISC_ONE = re.compile(r" disc 1$")
_LONG_VOWEL = re.compile(r"ou|uu")
_SUBTITLE = re.compile(r"\s*(?::|\s[-\u2013\u2014]\s).*$")


def _seed_key(match_title: str) -> str:
    """A `_match_title` reduced to what a seed title and a DAT title share.

    Seed lists and DATs spell one game differently: "Street Fighter II: The
    World Warrior" and "Street Fighter II - The World Warrior", "Final Fantasy
    VII" and "Final Fantasy 7", "Pokémon Red" and "Pokemon - Red Version",
    "Sonic & Knuckles" and "Sonic and Knuckles". `_match_title` already drops
    accents, punctuation and a leading article; this also reads a roman
    numeral as its number, drops "and" and "version", and drops the "disc 1"
    a multi-disc game's first disc carries (the later discs are not seeded).
    The words are then joined without spaces, so "Romancing SaGa" meets
    "Romancing Sa-Ga" and "Disney•Pixar" meets "Disney-Pixar", and a long
    vowel is read short, so "Pro Yakyū" (accent dropped: "yakyu") meets the
    DAT's "Pro Yakyuu". Both sides of a match go through this, so it can only
    join spellings, never reorder anything.
    """
    joined = "".join(_ROMAN.get(word, word)
                     for word in _DISC_ONE.sub("", match_title).split()
                     if word not in _SEED_FILLER)
    return _LONG_VOWEL.sub(lambda m: m.group()[0], joined)


def _seeded(rows: list[_Row], seed: tuple[SeedEntry, ...]) -> list[_Row]:
    """`rows` with the titles `seed` lists moved to the head of Popular, and
    ahead of the other titles in their search tier.

    A seed title matches the row with the same `_seed_key`. One with a
    subtitle the DATs leave off ("Street Fighter II: The World Warrior") that
    matches no row matches the row named by its main title ("Street Fighter
    II"). The reverse, a DAT subtitle the seed leaves off, is not guessed:
    "Resident Evil" must not take "Resident Evil - Code - Veronica X". When a
    seed title matches several rows ("Final Fantasy VII" and "Final Fantasy
    VII (Disc 1)" from two DATs), only the one first in the unseeded order (the
    most retail releases) is seeded, so a game appears once at the top. A row
    Popular puts last (no retail dump, not one game) is never seeded. Rows the
    seed places equally keep their unseeded order among themselves. The one
    seed place goes on both stored orders, so a search tier lists seeded titles
    in Popular's seed order and nothing is looked up per query.
    """
    by_key: dict[str, list[int]] = {}
    for index, row in enumerate(rows):
        if row[6] < _LAST // 2:
            by_key.setdefault(_seed_key(row[4]), []).append(index)
    orders: dict[int, int] = {}
    for entry in seed:
        order = (_BY_SALES - entry.sales * _SEED_STEP if entry.sales is not None
                 else _BY_RANK + entry.rank * _SEED_STEP)
        hits = [index for title in entry.titles
                for index in (by_key.get(_seed_key(_match_title(title)))
                              or by_key.get(_seed_key(_match_title(
                                  _SUBTITLE.sub("", title))), ()))]
        if hits:
            best = min(hits, key=lambda index: rows[index][6])
            if order < orders.get(best, 0):
                orders[best] = order
    if not orders:
        return rows
    return [row[:5] + (row[5] + orders[index], row[6] + orders[index])
            if index in orders else row
            for index, row in enumerate(rows)]


_popular_key = itemgetter(6)


def _ranked(rows: list[_Row], needle: str, query: str) -> list[_Row]:
    """The rows that match the query, best match first.

    `needle` is the normalised query, `query` the raw one. Tiers compare the
    query and the title without their articles (`_match_title`), so "zelda",
    "legend of zelda" and "the legend of zelda" all meet "Legend of Zelda,
    The". A row matches when its article-free title holds the article-free
    query, or when its normalised title holds `needle`: every row a plain
    substring search finds is still found.

    Relevance is in three tiers: the title is the query; the query starts a
    word of the title, the first or a later one; it appears only inside a
    word. A title that starts with the query gets no lead over one that has it
    later: series are as often named "Super Mario ..." or "The Legend of
    Zelda" as "Mario ..." or "Zelda ...". Within a tier, titles the popularity seed lists lead, in the order Popular gives
    them (`_seeded`). The DATs carry no popularity data, so for the rest the
    nearest honest signal leads: how many variants (regions, revisions) the
    DAT lists for the title, more first. Then a shorter title
    ("Halo" before "Halo 2 Multiplayer Map Pack"), then catalog order. Titles
    are normalised to lower-case words joined by single spaces, so a word
    boundary is a preceding space.

    `rows` arrive in catalog order and every sort here is stable, so equal
    rows keep that order: the result is a pure function of the rows and the
    query, and offset paging over it is exact.
    """
    exact: list[_Row] = []
    word: list[_Row] = []
    inner: list[_Row] = []
    wanted = _match_title(query) or needle
    boundary = " " + wanted
    for row in rows:
        title = row[4]
        if wanted not in title:
            if needle in row[0]:
                inner.append(row)
            continue
        if title == wanted:
            exact.append(row)
        elif title.startswith(wanted) or boundary in title:
            word.append(row)
        else:
            inner.append(row)
    for tier in (exact, word, inner):
        tier.sort(key=_tier_key)
    return exact + word + inner


def dat_catalog_platforms(
    dats: list[Dat],
    preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None,
) -> dict:
    view = _catalog_view(dats, preferred_regions, policy)
    counts: dict[str, int] = {}
    for row in view.rows():
        slug = row[1]
        counts[slug] = counts.get(slug, 0) + 1
    return {
        "results": [
            {
                "slug": platform.slug,
                "name": platform.name,
                "gameCount": counts[platform.slug],
            }
            for platform in PLATFORMS
            if platform.slug in counts
        ],
        "unmatchedDatNames": view.unmatched[:100],
    }


def dat_catalog_page(
    dats: list[Dat], *, limit: int = 24, offset: int = 0,
    platform_slugs: list[str] | None = None, query: str = "",
    preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None,
) -> tuple[list[dict], int | None]:
    if not 1 <= int(limit) <= MAX_LIMIT:
        raise ValueError("invalid catalog limit")
    if not 0 <= int(offset) <= MAX_OFFSET:
        raise ValueError("invalid catalog offset")
    if len(query) > 200:
        raise ValueError("invalid catalog search query")
    selected_slugs = set(platform_slugs or [])
    known_slugs = {platform.slug for platform in PLATFORMS}
    if len(selected_slugs) > 100 or not selected_slugs <= known_slugs:
        raise ValueError("invalid DAT platform slugs")

    # Filter by platform before anything is built: only the requested
    # platforms' DATs are planned.
    rows = _catalog_view(dats, preferred_regions, policy).rows(
        selected_slugs or None)
    needle = _normalise(query)
    start, stop = int(offset), int(offset) + int(limit)
    if needle:
        rows = _ranked(rows, needle, query)
    else:
        rows = sorted(rows, key=_popular_key)
    page = [row[3].as_dict() for row in rows[start:stop]]
    more = len(rows) > stop
    next_offset = int(offset) + len(page)
    return page, next_offset if more else None


def dat_catalog_game(
    dats: list[Dat], key: str,
    preferred_regions: list[str] | tuple[str, ...] | None = None,
    policy: Policy | None = None,
) -> dict | None:
    if not isinstance(key, str) or not _VALID_KEY.fullmatch(key):
        return None
    entry = _catalog_view(dats, preferred_regions, policy).entry(key)
    return entry.as_dict() if entry is not None else None


def catalog_policy(settings: dict) -> Policy:
    """The same region and translation choices used by Collections."""
    from .collections import normalise_lang
    regions = settings.get("preferred_regions") or ("usa", "world", "europe", "japan")
    languages = settings.get("translation_langs", ["en"])
    if isinstance(languages, str):
        languages = languages.split(",")
    return Policy(regions=tuple(str(r).strip().lower() for r in regions),
                  region_mode=settings.get("region_mode", "prefer"),
                  translation_policy=settings.get("translation_policy", "exclude"),
                  translation_langs=tuple(normalise_lang(str(lang)) for lang in languages))
