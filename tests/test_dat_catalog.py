from romarr.dat import parse_dat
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
    assert [row["title"] for row in rows] == ["Chrono Trigger", "Super Metroid"]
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


def _titles(rows):
    return [(row["title"], row["platformOptions"][0]["key"]) for row in rows]


_SNES = "Nintendo - Super Nintendo Entertainment System"
_NES = "Nintendo - Nintendo Entertainment System"


def test_search_ranks_an_exact_title_above_every_other_match():
    dat = _dat(_SNES, "Dragon Age - Nachalo", "Halo 2", "Halo")
    rows, _ = dat_catalog_page([dat], query="HALO")
    assert _titles(rows)[0] == ("Halo", "snes")


def test_search_ranks_a_title_that_starts_with_the_query_above_later_words():
    dat = _dat(_SNES, "Classic Series - Mario Kart", "Mario Kart Deluxe")
    rows, _ = dat_catalog_page([dat], query="mario")
    assert _titles(rows) == [
        ("Mario Kart Deluxe", "snes"), ("Classic Series - Mario Kart", "snes"),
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
        "Halo", "Halo Wars", "Big Halo", "Shalom", "Ahalon Quest",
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
        + [f"Halo {n:02d}" for n in range(7)]           # tier 1
        + [f"Super Halo {n:02d}" for n in range(6)]     # tier 2
        + [f"Nachalo {n:02d}" for n in range(5)]        # tier 3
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


def test_an_empty_query_keeps_catalog_order():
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
