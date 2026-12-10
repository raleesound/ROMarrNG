import re

from romarr.dat import base_title, parse_dat
from romarr.dat_catalog import (
    dat_catalog_game,
    dat_catalog_page,
    dat_catalog_platforms,
    platform_for_dat_name,
)


def test_dat_platform_name_uses_the_longest_declared_system_match():
    assert platform_for_dat_name(
        "Nintendo - Game Boy Advance (2024-01-01)"
    ).slug == "gba"
    assert platform_for_dat_name("Nintendo") is not None


def test_dat_catalog_collapses_regions_and_uses_stable_provider_keys():
    dat = parse_dat(
        '''<datafile><header><name>Nintendo - Super Nintendo Entertainment System</name><version>2025</version></header>
        <game name="Chrono Trigger (Europe)"><rom name="ct-eu.sfc"/></game>
        <game name="Chrono Trigger (USA)"><rom name="ct-us.sfc"/></game>
        <game name="Super Metroid (USA)"><rom name="sm.sfc"/></game>
        </datafile>'''
    )

    page, next_offset = dat_catalog_page([dat], limit=1)
    assert len(page) == 1
    assert next_offset == 1
    assert page[0]["catalogProvider"] == "dat"
    assert page[0]["catalogId"].startswith("dat-")
    assert page[0]["title"] == "Chrono Trigger"
    assert page[0]["dat"]["variants"] == 2
    assert page[0]["platformOptions"][0]["key"] == "snes"

    by_key = dat_catalog_game([dat], page[0]["catalogId"])
    assert by_key == page[0]

    changed_version = parse_dat(
        '''<datafile><header><name>Nintendo - Super Nintendo Entertainment System</name><version>2026</version></header>
        <game name="Chrono Trigger (Japan)"><rom name="ct-jp.sfc"/></game>
        <game name="Chrono Trigger (USA)"><rom name="ct-us.sfc"/></game>
        <game name="Super Metroid (USA)"><rom name="sm.sfc"/></game>
        </datafile>'''
    )
    refreshed, _ = dat_catalog_page([changed_version], query="Chrono Trigger")
    assert refreshed[0]["catalogId"] == page[0]["catalogId"]


def test_dat_catalog_search_platform_filter_and_unmatched_diagnostics():
    snes = parse_dat(
        '''<datafile><header><name>Nintendo - Super Nintendo Entertainment System</name></header>
        <game name="Chrono Trigger (USA)"/></datafile>'''
    )
    unknown = parse_dat(
        '''<datafile><header><name>Unknown Home Computer</name></header>
        <game name="Unknown Game"/></datafile>'''
    )
    rows, next_offset = dat_catalog_page(
        [snes, unknown], platform_slugs=["snes"], query="chrono"
    )
    assert [row["title"] for row in rows] == ["Chrono Trigger"]
    assert next_offset is None
    status = dat_catalog_platforms([snes, unknown])
    assert status["results"] == [
        {"slug": "snes", "name": "Super Nintendo", "gameCount": 1}
    ]
    assert status["unmatchedDatNames"] == ["Unknown Home Computer"]


def test_dat_catalog_rejects_bad_cursors_and_platform_slugs():
    dat = parse_dat(
        '''<datafile><header><name>Nintendo - Super Nintendo Entertainment System</name></header>
        <game name="Chrono Trigger (USA)"/></datafile>'''
    )
    import pytest

    with pytest.raises(ValueError):
        dat_catalog_page([dat], offset=10001)
    with pytest.raises(ValueError):
        dat_catalog_page([dat], platform_slugs=["../library"])


def test_catalog_policy_filters_strict_regions_and_selects_translation():
    from romarr.dat_catalog import catalog_policy
    dat = parse_dat('''<datafile><header><name>Nintendo - Super Nintendo Entertainment System</name></header>
    <game name="Game (USA)"/><game name="Game (Japan)" cloneof="Game (USA)"/>
    <game name="Game (Japan) [T-De]" cloneof="Game (USA)"/><game name="Other (Japan)"/>
    </datafile>''')
    strict = catalog_policy({"preferred_regions": ["usa"], "region_mode": "strict"})
    rows, _ = dat_catalog_page([dat], policy=strict)
    assert len(rows) == 1 and rows[0]["dat"]["entry"] == "Game (USA)"
    selected = catalog_policy({"preferred_regions": ["usa"],
                              "translation_policy": "prefer", "translation_langs": ["de"]})
    translated, _ = dat_catalog_page([dat], query="Game", policy=selected)
    assert translated[0]["dat"]["entry"] == "Game (Japan) [T-De]"
    assert translated[0]["catalogId"] == rows[0]["catalogId"]


# Every system header in the libretro No-Intro/Redump DAT set (60 files), and
# the platform each must map to. Before three-character labels "Microsoft -
# MSX" and "The 3DO Company - 3DO" stayed unmatched; nothing else may move.
REAL_DAT_HEADERS = {
    "Atari - 2600": "atari2600",
    "Atari - 5200": "atari5200",
    "Atari - 7800": "atari7800",
    "Atari - 8-bit Family": "atari8bit",
    "Atari - Jaguar CD": "atari-jaguar-cd",
    "Atari - Jaguar": "jaguar",
    "Atari - Lynx": "lynx",
    "Atari - ST": "atari-st",
    "Bandai - WonderSwan Color": "wonderswan-color",
    "Bandai - WonderSwan": "wonderswan",
    "Coleco - ColecoVision": "colecovision",
    "Commodore - 64": "c64",
    "Commodore - Amiga": "amiga",
    "Commodore - CD32": "amiga-cd32",
    "Commodore - VIC-20": "vic-20",
    "GCE - Vectrex": "vectrex",
    "Magnavox - Odyssey2": "odyssey-2-slash-videopac-g7000",
    "Mattel - Intellivision": "intellivision",
    "Microsoft - MSX": "msx",
    "Microsoft - MSX2": "msx2",
    "Microsoft - Xbox 360": "xbox360",
    "Microsoft - Xbox": "xbox",
    "Mobile - Palm OS": "palm-os",
    "NEC - PC Engine - TurboGrafx 16": "turbografx16--1",
    "NEC - PC Engine CD - TurboGrafx-CD": "turbografx-16-slash-pc-engine-cd",
    "NEC - PC Engine SuperGrafx": "supergrafx",
    "NEC - PC-FX": "pc-fx",
    "Nintendo - Family Computer Disk System": "fds",
    "Nintendo - Game Boy Advance": "gba",
    "Nintendo - Game Boy Color": "gbc",
    "Nintendo - Game Boy": "gb",
    "Nintendo - GameCube": "ngc",
    "Nintendo - Nintendo 3DS": "3ds",
    "Nintendo - Nintendo 64": "n64",
    "Nintendo - Nintendo DS": "nds",
    "Nintendo - Nintendo Entertainment System": "nes",
    "Nintendo - Super Nintendo Entertainment System": "snes",
    "Nintendo - Virtual Boy": "virtualboy",
    "Nintendo - Wii U (Digital)": "wiiu",
    "Nintendo - Wii": "wii",
    "Philips - CD-i": "philips-cd-i",
    "SNK - Neo Geo CD": "neo-geo-cd",
    "SNK - Neo Geo Pocket Color": "neo-geo-pocket-color",
    "SNK - Neo Geo Pocket": "neo-geo-pocket",
    "Sega - 32X": "sega32",
    "Sega - Dreamcast": "dc",
    "Sega - Game Gear": "gamegear",
    "Sega - Master System - Mark III": "sms",
    "Sega - Mega Drive - Genesis": "genesis-slash-megadrive",
    "Sega - Mega-CD - Sega CD": "segacd",
    "Sega - SG-1000": "sg1000",
    "Sega - Saturn": "saturn",
    "Sharp - X68000": "sharp-x68000",
    "Sinclair - ZX Spectrum +3": "zxs",
    "Sony - PlayStation 2": "ps2",
    "Sony - PlayStation 3": "ps3",
    "Sony - PlayStation Portable": "psp",
    "Sony - PlayStation Vita": "psvita",
    "Sony - PlayStation": "psx",
    "The 3DO Company - 3DO": "3do",
}


def test_every_real_dat_header_maps_to_its_platform():
    assert len(REAL_DAT_HEADERS) == 60
    got = {name: getattr(platform_for_dat_name(name), "slug", None)
           for name in REAL_DAT_HEADERS}
    assert got == REAL_DAT_HEADERS


def test_short_labels_match_whole_words_only():
    # "msx" must not match inside "msx2", and a manufacturer alone is still
    # not a system.
    assert platform_for_dat_name("Microsoft - MSX2").slug == "msx2"
    assert platform_for_dat_name("Microsoft - MSX (2024-01-01)").slug == "msx"
    assert platform_for_dat_name("Sony") is None
    assert platform_for_dat_name("Unknown MSXish Computer") is None


def _system(name, *titles):
    games = "".join(f'<game name="{title}"/>' for title in titles)
    return parse_dat(f"<datafile><header><name>{name}</name></header>{games}</datafile>")


def _count_plans(monkeypatch):
    from romarr import dat_catalog
    planned = []
    real = dat_catalog.build_plan

    def counting(dat, *args, **kwargs):
        planned.append(dat.name)
        return real(dat, *args, **kwargs)

    monkeypatch.setattr(dat_catalog, "build_plan", counting)
    return planned


def test_a_platform_filtered_search_plans_only_those_platforms(monkeypatch):
    from romarr.dat_catalog import catalog_policy
    planned = _count_plans(monkeypatch)
    snes = _system("Nintendo - Super Nintendo Entertainment System", "Chrono Trigger (USA)")
    vita = _system("Sony - PlayStation Vita", "Gravity Rush (USA)")
    policy = catalog_policy({})

    rows, _ = dat_catalog_page([snes, vita], platform_slugs=["snes"],
                               query="chrono", policy=policy)
    assert [row["title"] for row in rows] == ["Chrono Trigger"]
    assert planned == ["Nintendo - Super Nintendo Entertainment System"]


def test_the_catalog_is_planned_once_per_dat_set_and_policy(monkeypatch):
    from romarr.dat_catalog import catalog_policy
    planned = _count_plans(monkeypatch)
    snes = _system("Nintendo - Super Nintendo Entertainment System",
                   "Chrono Trigger (USA)", "Super Metroid (USA)")
    policy = catalog_policy({})

    first, _ = dat_catalog_page([snes], policy=policy)
    dat_catalog_page([snes], query="metroid", policy=policy)
    dat_catalog_platforms([snes], policy=policy)
    assert dat_catalog_game([snes], first[0]["catalogId"], policy=policy) == first[0]
    assert len(planned) == 1

    # A changed policy and a reloaded DAT (new objects, same content) each
    # build again, and answer exactly as before.
    strict = catalog_policy({"preferred_regions": ["usa"], "region_mode": "strict"})
    dat_catalog_page([snes], policy=strict)
    reloaded = _system("Nintendo - Super Nintendo Entertainment System",
                       "Chrono Trigger (USA)", "Super Metroid (USA)")
    again, _ = dat_catalog_page([reloaded], policy=policy)
    assert len(planned) == 3
    assert again == first


def test_the_catalog_order_does_not_depend_on_which_platforms_were_built_first():
    snes = _system("Nintendo - Super Nintendo Entertainment System",
                   "Zelda (USA)", "Aero (USA)")
    nes = _system("Nintendo - Nintendo Entertainment System", "Mario (USA)", "Aero (USA)")
    filtered, _ = dat_catalog_page([snes, nes], platform_slugs=["nes"])
    everything, _ = dat_catalog_page([snes, nes])
    assert [(row["title"], row["platformOptions"][0]["key"]) for row in everything] == [
        ("Aero", "nes"), ("Aero", "snes"), ("Mario", "nes"), ("Zelda", "snes"),
    ]
    assert filtered == [row for row in everything
                        if row["platformOptions"][0]["key"] == "nes"]


def _fresh_catalog_cache(monkeypatch):
    from romarr import dat_catalog
    monkeypatch.setattr(dat_catalog, "_view_cache", None)
    monkeypatch.setattr(dat_catalog, "_dat_load", 0)


def test_a_stale_warm_up_never_replaces_the_catalog_of_a_newer_reload(monkeypatch):
    from romarr.dat_catalog import begin_dat_load, catalog_policy, warm_dat_catalog
    _fresh_catalog_cache(monkeypatch)
    planned = _count_plans(monkeypatch)
    policy = catalog_policy({})
    old = _system("Nintendo - Super Nintendo Entertainment System", "Chrono Trigger (USA)")
    new = _system("Nintendo - Super Nintendo Entertainment System",
                  "Chrono Trigger (USA)", "Super Metroid (USA)")

    # The reload's warm-up (load 2) finishes before the warm-up of the DATs it
    # replaced (load 1) gets to run.
    first, second = begin_dat_load(), begin_dat_load()
    assert warm_dat_catalog([new], policy=policy, generation=second) is True
    assert warm_dat_catalog([old], policy=policy, generation=first) is False
    assert len(planned) == 1

    # The newer catalog is still the cached one: searching it plans nothing.
    rows, _ = dat_catalog_page([new], policy=policy)
    assert sorted(row["title"] for row in rows) == ["Chrono Trigger", "Super Metroid"]
    assert len(planned) == 1


def test_a_stale_warm_up_never_replaces_a_catalog_a_request_built(monkeypatch):
    from romarr.dat_catalog import begin_dat_load, catalog_policy, warm_dat_catalog
    _fresh_catalog_cache(monkeypatch)
    planned = _count_plans(monkeypatch)
    policy = catalog_policy({})
    old = _system("Nintendo - Super Nintendo Entertainment System", "Chrono Trigger (USA)")
    new = _system("Nintendo - Super Nintendo Entertainment System",
                  "Chrono Trigger (USA)", "Super Metroid (USA)")

    # Two reloads, then a search of the newer DATs, before either warm-up runs.
    first, second = begin_dat_load(), begin_dat_load()
    rows, _ = dat_catalog_page([new], policy=policy)
    assert len(planned) == 1

    # The first reload's warm-up runs late: it must not swap the old DATs in.
    assert warm_dat_catalog([old], policy=policy, generation=first) is False
    assert len(planned) == 1
    assert warm_dat_catalog([new], policy=policy, generation=second) is True
    again, _ = dat_catalog_page([new], policy=policy)
    assert again == rows
    assert len(planned) == 1


def test_a_search_during_a_warm_up_waits_for_the_platform_rather_than_reading_part_of_it(
        monkeypatch):
    import threading
    from romarr import dat_catalog
    from romarr.dat_catalog import catalog_policy, warm_dat_catalog
    _fresh_catalog_cache(monkeypatch)
    policy = catalog_policy({})
    snes = _system("Nintendo - Super Nintendo Entertainment System",
                   "Chrono Trigger (USA)", "Super Metroid (USA)")
    expected, _ = dat_catalog_page([_system(snes.name, "Chrono Trigger (USA)",
                                            "Super Metroid (USA)")], policy=policy)
    _fresh_catalog_cache(monkeypatch)

    building, release = threading.Event(), threading.Event()
    real = dat_catalog.build_plan

    def slow(dat, *args, **kwargs):
        building.set()
        release.wait(timeout=10)
        return real(dat, *args, **kwargs)

    monkeypatch.setattr(dat_catalog, "build_plan", slow)
    warm = threading.Thread(target=warm_dat_catalog, args=([snes],),
                            kwargs={"policy": policy,
                                    "generation": dat_catalog.begin_dat_load()})
    warm.start()
    assert building.wait(timeout=10)

    found = []
    search = threading.Thread(target=lambda: found.append(
        dat_catalog_page([snes], platform_slugs=["snes"], policy=policy)[0]))
    search.start()
    # The warm-up holds the platform; the search must be waiting, not done.
    search.join(timeout=0.2)
    assert search.is_alive()

    release.set()
    warm.join(timeout=10)
    search.join(timeout=10)
    assert found == [expected]


def _dat(header: str, *titles: str):
    games = "".join(f'<game name="{title} (USA)"/>' for title in titles)
    return parse_dat(
        f"<datafile><header><name>{header}</name></header>{games}</datafile>"
    )


def _released(header: str, **regions: int):
    # A DAT where each title is dumped in that many regions: its `variants`.
    names = ("USA", "Europe", "Japan", "Germany", "France", "Spain")
    games = "".join(
        f'<game name="{title.replace("_", " ")} ({names[n]})"/>'
        for title, count in regions.items() for n in range(count)
    )
    return parse_dat(
        f"<datafile><header><name>{header}</name></header>{games}</datafile>"
    )


def _titles(rows):
    return [(row["title"], row["platformOptions"][0]["key"]) for row in rows]


_SNES = "Nintendo - Super Nintendo Entertainment System"
_NES = "Nintendo - Nintendo Entertainment System"


def test_search_ranks_an_exact_title_above_every_other_match():
    dat = _dat(_SNES, "Dragon Age - Nachalo", "Halo 2", "Halo")
    rows, _ = dat_catalog_page([dat], query="HALO")
    assert _titles(rows)[0] == ("Halo", "snes")


def test_search_ranks_a_first_word_and_a_later_word_match_in_one_tier():
    # Neither position leads: variants decide, then length, both ways round.
    dat = _released(_SNES, Mario_DX=1, Super_Mario_World=3, Mario_Bros=2,
                    Dr_Mario=1)
    rows, _ = dat_catalog_page([dat], query="mario")
    assert [title for title, _ in _titles(rows)] == [
        "Super Mario World", "Mario Bros", "Dr Mario", "Mario DX",
    ]


def test_search_ties_across_first_and_later_words_keep_catalog_order():
    dat = _dat(_SNES, "Mario Golf", "Dr 2 Mario", "A1 Mario X")
    rows, _ = dat_catalog_page([dat], query="mario")
    assert [title for title, _ in _titles(rows)] == [
        "A1 Mario X", "Dr 2 Mario", "Mario Golf",
    ]


def test_search_ranks_a_word_boundary_match_above_a_plain_substring():
    # "nachalo" holds "halo" mid-word; "Return to Halo Ring" starts a word
    # with it. The word match wins even though it is longer.
    dat = _dat(_SNES, "Nachalo", "Return to Halo Ring")
    rows, _ = dat_catalog_page([dat], query="halo")
    assert _titles(rows) == [("Return to Halo Ring", "snes"), ("Nachalo", "snes")]


def test_search_keeps_plain_substring_matches_last():
    dat = _dat(_SNES, "Ahalon Quest", "Halo Wars", "Halo", "Big Halo",
               "Shalom", "Hal Laboratory")
    rows, _ = dat_catalog_page([dat], query="halo")
    # Mid-word matches come last, shorter first within them as well.
    assert [title for title, _ in _titles(rows)] == [
        "Halo", "Big Halo", "Halo Wars", "Shalom", "Ahalon Quest",
    ]


def test_search_ranks_a_title_with_more_variants_first_within_a_tier():
    # Tier 1 for "mario": the many-region release beats the shorter one-off.
    dat = _released(_SNES, Mario_DX=1, Mario_Bros=3, Mario_Kart=2)
    rows, _ = dat_catalog_page([dat], query="mario")
    assert [title for title, _ in _titles(rows)] == [
        "Mario Bros", "Mario Kart", "Mario DX",
    ]


def test_search_ranks_variants_within_the_exact_tier_too():
    # Catalog order would put nes first; snes has more variants.
    nes = _released(_NES, Halo=1)
    snes = _released(_SNES, Halo=4)
    rows, _ = dat_catalog_page([nes, snes], query="halo")
    assert _titles(rows) == [("Halo", "snes"), ("Halo", "nes")]


def test_variants_never_lift_a_title_out_of_its_tier():
    dat = _released(_SNES, Super_Halo=6, Nachalo=6, Halo_2600=1)
    rows, _ = dat_catalog_page([dat], query="halo")
    assert [title for title, _ in _titles(rows)] == [
        "Super Halo", "Halo 2600", "Nachalo",
    ]


def test_search_breaks_ties_by_title_length_then_catalog_order():
    snes = _dat(_SNES, "Zelda B", "Zelda Adventure Set", "Zelda A", "Zelda Zero")
    nes = _dat(_NES, "Zelda A")
    rows, _ = dat_catalog_page([snes, nes], query="zelda")
    # Shorter first, even against A-Z ("Zelda Zero" before "Zelda Adventure
    # Set"). Same length: normalised title, then platform slug (nes < snes).
    assert _titles(rows) == [
        ("Zelda A", "nes"), ("Zelda A", "snes"), ("Zelda B", "snes"),
        ("Zelda Zero", "snes"), ("Zelda Adventure Set", "snes"),
    ]


def test_search_pages_exactly_across_tier_boundaries():
    titles = (
        ["Halo"]
        + [f"Halo {n:02d}" for n in range(7)]           # tier 1, shorter
        + [f"Super Halo {n:02d}" for n in range(6)]     # tier 1, longer
        + [f"Nachalo {n:02d}" for n in range(5)]        # tier 2
    )
    dat = _dat(_SNES, *reversed(titles))
    whole, last = dat_catalog_page([dat], query="halo", limit=50)
    assert last is None
    assert [title for title, _ in _titles(whole)] == titles

    walked, offset, pages = [], 0, 0
    while offset is not None:
        rows, offset = dat_catalog_page([dat], query="halo", limit=4,
                                        offset=offset)
        walked += rows
        pages += 1
    assert walked == whole
    assert pages == 5  # 19 rows in pages of four, the last one partial


def test_an_empty_query_pages_every_row_once():
    dat = _dat(_SNES, "Halo 2", "Nachalo", "Halo", "Super Halo")
    expected = ["Halo", "Halo 2", "Nachalo", "Super Halo"]
    for query in ("", "   ", "--"):
        rows, _ = dat_catalog_page([dat], query=query)
        assert [row["title"] for row in rows] == expected
    first, next_offset = dat_catalog_page([dat], limit=3)
    assert [row["title"] for row in first] == expected[:3]
    assert next_offset == 3
    rest, next_offset = dat_catalog_page([dat], limit=3, offset=3)
    assert [row["title"] for row in rest] == expected[3:]
    assert next_offset is None
    # A page that ends exactly on the last row says there is no next page.
    whole, next_offset = dat_catalog_page([dat], limit=4)
    assert [row["title"] for row in whole] == expected
    assert next_offset is None
    ranked, next_offset = dat_catalog_page([dat], query="halo", limit=4)
    assert len(ranked) == 4
    assert next_offset is None


def test_search_ignores_a_leading_article_in_the_title_and_the_query():
    dat = _dat(_SNES, "Legend of Zelda, The", "Zelda II", "Zeldaesque",
               "Legend of Zelda 2",
               "Legend of Zelda, The - A Link to the Past",
               "A Boy and His Blob", "Gun, A Love Story")
    by_query = {
        query: [title for title, _ in _titles(dat_catalog_page([dat], query=query)[0])]
        for query in ("zelda", "legend of zelda", "The Legend of Zelda",
                      "boy", "a boy and his blob", "a love story")
    }
    # Without its ", The", "Legend of Zelda" meets "zelda" at a word: the
    # same tier as the titles that start with it, so length decides. A query of the title, with or
    # without its article, is an exact match.
    assert by_query["zelda"] == [
        "Zelda II", "Zeldaesque", "Legend of Zelda, The", "Legend of Zelda 2",
        "Legend of Zelda, The - A Link to the Past",
    ]
    # Exact, so above the shorter "Legend of Zelda 2" that only starts with it.
    assert by_query["legend of zelda"] == [
        "Legend of Zelda, The", "Legend of Zelda 2",
        "Legend of Zelda, The - A Link to the Past",
    ]
    assert by_query["The Legend of Zelda"] == by_query["legend of zelda"]
    assert by_query["boy"] == ["A Boy and His Blob"]
    assert by_query["a boy and his blob"] == ["A Boy and His Blob"]
    # Only a leading article goes: ", A Love" is not the DAT's article form.
    assert by_query["a love story"] == ["Gun, A Love Story"]

    # The exact tier holds the stripped title: no variant count lifts a
    # title that only starts with the query above it.
    bigger = _released(_NES, Legend_of_Zelda_2=4)
    rows, _ = dat_catalog_page([dat, bigger], query="the legend of zelda")
    assert _titles(rows)[:2] == [
        ("Legend of Zelda, The", "snes"), ("Legend of Zelda 2", "nes"),
    ]


def test_the_ranking_title_drops_only_a_leading_article():
    from romarr.dat_catalog import _match_title

    assert {
        title: _match_title(title) for title in (
            "Legend of Zelda, The - A Link to the Past",
            "The Legend of Zelda - A Link to the Past",
            "7th Guest, The (Disc 1)", "American Tail, An", "Bug's Life, A",
            "A Boy and His Blob", "Gun, A Love Story", "Theme Park",
            "Anarchy", "The", "An", "the the",
        )
    } == {
        "Legend of Zelda, The - A Link to the Past": "legend of zelda a link to the past",
        "The Legend of Zelda - A Link to the Past": "legend of zelda a link to the past",
        "7th Guest, The (Disc 1)": "7th guest disc 1",
        "American Tail, An": "american tail",
        "Bug's Life, A": "bug s life",
        "A Boy and His Blob": "boy and his blob",
        "Gun, A Love Story": "gun a love story",
        "Theme Park": "theme park",
        "Anarchy": "anarchy",
        "The": "the",
        "An": "an",
        "the the": "the",
    }


_RECALL_TITLES = (
    "Legend of Zelda, The", "Legend of Zelda, The - A Link to the Past",
    "The Legend of Zelda", "Zelda II", "A Boy and His Blob",
    "American Tail, An", "Addams Family, The - Pugsley's Scavenger Hunt",
    "7th Guest, The (Disc 1)", "Bug's Life, A", "Gun, A Love Story",
    "Theme Park", "Anarchy", "An Untitled Story", "The", "Dragon Age - Nachalo",
    "Halo", "Super Halo", "Mario Bros", "Dr. Mario", "Final Fantasy",
)
_RECALL_QUERIES = (
    "zelda", "the legend", "zelda the", "legend of zelda the", "the",
    "a", "an", "the zelda", "tail an", "american tail", "an american tail",
    "the 7th guest", "guest the disc", "a life", "life a", "s life",
    "family the", "the addams", "a boy", "boy", "a love", "the theme",
    "theme", "e p", "halo", "mario", "an untitled", "untitled", "x",
)


def test_search_never_finds_less_than_a_plain_substring_search():
    from romarr.dat_catalog import _normalise

    dat = _dat(_SNES, *_RECALL_TITLES)
    every, _ = dat_catalog_page([dat], limit=50)
    for query in _RECALL_QUERIES:
        needle = _normalise(query)
        plain = {row["catalogId"] for row in every
                 if needle in _normalise(row["title"])}
        found, _ = dat_catalog_page([dat], query=query, limit=50)
        ids = [row["catalogId"] for row in found]
        assert len(ids) == len(set(ids)), query
        assert plain <= set(ids), query


def _named(header: str, *names: str):
    # A DAT of these exact entry names, flags and all.
    games = "".join(f'<game name="{name}"/>' for name in names)
    return parse_dat(
        f"<datafile><header><name>{header}</name></header>{games}</datafile>"
    )


_WIIU = "Nintendo - Wii U (Digital)"


def test_a_bare_title_id_is_in_no_view():
    dat = _named(_WIIU, "000500001f940e00 (Unknown)",
                 "0005000c1f941200 (Unknown) (DLC)", "Mario Kart 8 (USA)",
                 # Not a title ID: 15 hex, 17 hex, a word, and an ID with a name.
                 "000500001f940e0 (Unknown)", "000500001f940e001 (Unknown)",
                 "Grandmasterchess (USA)", "000500001f940e00 Remix (USA)",
                 # All hex once normalised, so a title ID too.
                 "Deadbeefcafe0000 (USA)", "000500001F940E00 (Unknown)")
    everything, _ = dat_catalog_page([dat], limit=50)
    titles = sorted(row["title"] for row in everything)
    assert titles == [
        "000500001f940e0", "000500001f940e00 Remix", "000500001f940e001",
        "Grandmasterchess", "Mario Kart 8",
    ]
    for query in ("000500001f940e00", "0005000c1f941200", "1f94"):
        rows, _ = dat_catalog_page([dat], query=query, limit=50)
        assert all(not re.fullmatch(r"[0-9a-f]{16}", row["title"]) for row in rows)
    assert dat_catalog_platforms([dat])["results"][0]["gameCount"] == 5


def test_an_empty_query_lists_more_variants_first_then_shorter():
    dat = _released(_SNES, Mario_DX=1, Super_Mario_World=3, Mario_Kart=2,
                    Zelda=3, F_Zero=1)
    rows, _ = dat_catalog_page([dat])
    assert [row["title"] for row in rows] == [
        "Zelda", "Super Mario World", "Mario Kart", "F Zero", "Mario DX",
    ]


def test_an_empty_query_breaks_ties_by_catalog_order_across_platforms():
    nes = _dat(_NES, "Zelda", "Metroid")
    snes = _dat(_SNES, "Zelda", "Contra")
    rows, _ = dat_catalog_page([nes, snes])
    assert _titles(rows) == [
        ("Zelda", "nes"), ("Zelda", "snes"), ("Contra", "snes"),
        ("Metroid", "nes"),
    ]


def test_popular_counts_only_retail_dumps_as_variants():
    dat = _named(_NES, *(f"Homebrew Quest (World) (Proto {n})" for n in range(1, 9)),
                 "Homebrew Quest (World)",
                 "Contra (USA)", "Contra (Japan)",
                 "Contra (USA) (Beta)", "Contra (USA) (Demo)")
    rows, _ = dat_catalog_page([dat])
    assert [(row["title"], row["dat"]["variants"]) for row in rows] == [
        # Two retail dumps beat one; the reported count is still every dump.
        ("Contra", 4), ("Homebrew Quest", 9),
    ]
    # Search still ranks on every dump: Homebrew Quest has more.
    ranked, _ = dat_catalog_page([dat], query="o")
    assert [row["title"] for row in ranked] == ["Homebrew Quest", "Contra"]


_NOT_RELEASES = (
    "Bugs Bunny (USA) (Proto)", "Bugs Bunny 2 (USA) (Proto 2)",
    "Space Ace (USA) (Prototype)", "Alpha Zero (USA) (Beta 3)",
    "Halo Two (USA) (Multiplayer Alpha)", "Nyght (World) (Alpha A)",
    "Assassin (World) (Demo 1)", "All-Star (USA) (Trade Demo)",
    "Chickens (World) (Auto Demo) (GBA Jam 2021)", "0 Story (Japan) (Taikenban)",
    "Puyo (Japan) (Tentou Taikenban)", "Sledge 3D (USA) (Sample)",
    "Mario Pinball (USA) (Kiosk, GameCube)", "Mario Kart DD (USA) (Debug)",
    "Laaser Voley (Europe) (Pirate)", "[BIOS] Game Boy (World)",
    "Bios Thing (Japan) (BIOS)", "Menu (Japan) (Program)",
    "Checker (USA) (Test Program)", "DSP1 (World) (Enhancement Chip)",
)
_RELEASES = (
    "Demolition Man (USA)", "Prototype (USA)", "Alpha Mission (USA)",
    "Betrayal at Krondor (USA)", "Sample Game (USA) (Rev 1)",
    "Pirates! (USA)", "Debugger Dan (Europe) (Unl)", "Biosphere (USA)",
    "Program Kid (Japan) (En)", "Taikenban World (Japan)", "Demon Sword (USA)",
    # A flag word must be a whole word inside the brackets.
    "Words (USA) (Alphabet Edition)",
)


def test_dumps_flagged_as_not_a_release_sink_to_the_end_of_popular():
    dat = _named(_NES, *_NOT_RELEASES, *_RELEASES)
    rows, _ = dat_catalog_page([dat], limit=50)
    titles = [row["title"] for row in rows]
    releases = len(_RELEASES)
    assert len(titles) == releases + len(_NOT_RELEASES)
    assert sorted(titles[:releases]) == sorted(
        base_title(name) for name in _RELEASES)
    # The catalog titles a group by `base_title(group_key)`, and a group key is
    # already a `base_title`, so a leading "[BIOS]" tag is dropped by the second.
    assert sorted(titles[releases:]) == sorted(
        base_title(base_title(name)) for name in _NOT_RELEASES)
    # Search keeps them: they rank as they always did.
    rows, _ = dat_catalog_page([dat], query="bugs bunny")
    assert [row["title"] for row in rows] == ["Bugs Bunny", "Bugs Bunny 2"]


def test_titles_that_are_not_one_game_sink_to_the_end_of_popular():
    sinkers = ("Action Replay (Europe)", "GameShark 2 (USA)",
               "Game Genie (USA)", "Code Breaker (USA)", "Xploder GB (Europe)",
               "Super Game 4-in-1 (Asia)", "32 in 1 (Europe)", "52 IN 1 (USA)",
               "Metal Gear Solid (USA) (Disc 2)", "Riven (USA) (Disc 5)",
               "Big Set (USA) (Disc 12)")
    keepers = ("Metal Gear Solid (USA) (Disc 1)", "Disc Station (Japan)",
               "Replay (USA)", "Genie (USA)", "1 in 100 (USA)", "Win 1 (USA)",
               "Breaker (USA)", "Shark (USA)")
    dat = _named(_NES, *sinkers, *keepers)
    rows, _ = dat_catalog_page([dat], limit=50)
    titles = [row["title"] for row in rows]
    assert sorted(titles[:len(keepers)]) == sorted(base_title(n) for n in keepers)
    assert sorted(titles[len(keepers):]) == sorted(base_title(n) for n in sinkers)
    # The sunk rows keep the Popular order among themselves.
    assert titles[len(keepers):][:2] == ["32 in 1", "52 IN 1"]


def test_a_title_with_no_retail_dump_sinks_below_a_sunk_title_with_one():
    # Both sink; among the sunk rows a retail dump still counts, so a cheat
    # cart sold in two regions stays above a title that never shipped.
    dat = _named(_NES, "Abc (USA) (Proto)", "Abc (Europe) (Proto)",
                 "Game Genie (USA)", "Game Genie (Europe)", "Contra (USA)")
    rows, _ = dat_catalog_page([dat])
    assert [row["title"] for row in rows] == ["Contra", "Game Genie", "Abc"]


def test_popular_paging_is_exact_and_stable():
    names = [f"Game {n:03} (USA)" for n in range(60)]
    names += [f"Game {n:03} (Europe)" for n in range(0, 60, 3)]
    names += [f"Proto {n} (USA) (Proto)" for n in range(7)]
    names += ["Multi (USA) (Disc 1)", "Multi (USA) (Disc 2)"]
    dat = _named(_SNES, *names)
    whole, _ = dat_catalog_page([dat], limit=50)
    whole += dat_catalog_page([dat], limit=50, offset=50)[0]
    ids = [row["catalogId"] for row in whole]
    assert len(ids) == len(set(ids)) == 60 + 7 + 2
    for limit in (1, 7, 24, 50):
        paged, offset = [], 0
        while offset is not None:
            page, offset = dat_catalog_page([dat], limit=limit, offset=offset)
            paged += [row["catalogId"] for row in page]
        assert paged == ids, limit
    again, _ = dat_catalog_page([dat], limit=50)
    assert [row["catalogId"] for row in again] == ids[:50]
