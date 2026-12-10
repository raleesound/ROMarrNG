"""An optional popularity seed for the DAT catalog's Popular list.

The DATs carry no popularity data, so Popular (a catalog browse with no query)
orders titles by how widely they were released. An operator can do better by
naming the titles that sold best on each system: a seed file. ROMarrNG ships
none. When `ROMARR_POPULAR_SEED` names a file, or a `popular_seed.json` sits
next to this module (an image may bake one in), Popular lists the titles it
names first, and search lists them first within each match tier.
`ROMARR_POPULAR_SEED=off` ignores a bundled file.

The file is JSON::

    {
      "platforms": {
        "nes": [
          {"title": "Super Mario Bros.", "sales": 40240000},
          {"title": "Duck Hunt", "sales": 28310000}
        ],
        "sms": [{"title": "Phantasy Star", "rank": 1}]
      },
      "aliases": {
        "gb": {"Pokémon Red": ["Pokemon - Red Version"]}
      }
    }

`platforms` maps a ROMarr platform slug to its titles. A title with `sales`
(units, a positive integer) is ordered by sales, highest first; one with `rank`
(a positive integer) by rank, after every title with sales; one with neither
takes its place in the list as its rank. `aliases` (optional) gives other
spellings a DAT may use for a listed title on that platform. Every other key is
ignored, so a file may carry its own attribution and sources.

A missing file means no seed. A file that cannot be read or does not have this
shape means no seed and one warning in the log: Popular then keeps its
release-breadth order. Nothing here fetches anything.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SEED_ENV = "ROMARR_POPULAR_SEED"
BUNDLED_SEED = Path(__file__).with_name("popular_seed.json")
#: A seed is a short list per system; a file far larger than any honest one is
#: refused rather than read into memory.
MAX_SEED_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class SeedEntry:
    """One listed title: the spellings it may appear under, and its place."""

    titles: tuple[str, ...]
    sales: int | None
    rank: int | None


def seed_path() -> Path | None:
    """The seed file to read: `ROMARR_POPULAR_SEED`, else the bundled one.

    `ROMARR_POPULAR_SEED=off` turns a bundled seed off.
    """
    configured = os.environ.get(SEED_ENV, "").strip()
    if configured.lower() == "off":
        return None
    if configured:
        return Path(configured)
    return BUNDLED_SEED if BUNDLED_SEED.is_file() else None


def _positive(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"not a positive integer: {value!r}")
    return value


def parse_seed(document) -> dict[str, tuple[SeedEntry, ...]]:
    """The seed in a parsed JSON document, by platform slug. Raises ValueError."""
    if not isinstance(document, dict) or not isinstance(document.get("platforms"), dict):
        raise ValueError("no \"platforms\" object")
    aliases = document.get("aliases", {})
    if not isinstance(aliases, dict):
        raise ValueError("\"aliases\" is not an object")
    seed: dict[str, tuple[SeedEntry, ...]] = {}
    for slug, listed in document["platforms"].items():
        if not isinstance(listed, list):
            raise ValueError(f"platform {slug!r} is not a list")
        spelled = aliases.get(slug, {})
        if not isinstance(spelled, dict):
            raise ValueError(f"aliases for {slug!r} are not an object")
        entries = []
        for position, item in enumerate(listed, start=1):
            if not isinstance(item, dict) or not isinstance(item.get("title"), str) \
                    or not item["title"].strip():
                raise ValueError(f"entry {position} of {slug!r} has no title")
            sales = _positive(item.get("sales"))
            rank = _positive(item.get("rank"))
            if sales is None and rank is None:
                rank = position
            others = spelled.get(item["title"], [])
            if not isinstance(others, list) or not all(isinstance(o, str) for o in others):
                raise ValueError(f"aliases of {item['title']!r} are not a list of titles")
            entries.append(SeedEntry((item["title"], *others), sales, rank))
        seed[str(slug)] = tuple(entries)
    return seed


def load_popular_seed(path: Path | None = None) -> dict[str, tuple[SeedEntry, ...]]:
    """The configured seed, or {} when there is none or it is unusable."""
    path = path if path is not None else seed_path()
    if path is None:
        return {}
    try:
        if path.stat().st_size > MAX_SEED_BYTES:
            raise ValueError(f"larger than {MAX_SEED_BYTES} bytes")
        return parse_seed(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        log.warning("Popular seed %s does not exist; Popular keeps its "
                    "release-breadth order", path)
    except (OSError, ValueError) as exc:
        log.warning("Popular seed %s is unusable (%s); Popular keeps its "
                    "release-breadth order", path, exc)
    return {}
