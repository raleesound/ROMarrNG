import json
import logging

import pytest

from romarr.dat import parse_dat
from romarr.dat_catalog import dat_catalog_page
from romarr.popular_seed import load_popular_seed, parse_seed, seed_path

_NES = "Nintendo - Nintendo Entertainment System"
_SNES = "Nintendo - Super Nintendo Entertainment System"


def _named(header, *names):
    games = "".join(f'<game name="{name}"/>' for name in names)
    return parse_dat(f"<datafile><header><name>{header}</name></header>{games}</datafile>")


def _seed(tmp_path, monkeypatch, document):
    path = tmp_path / "seed.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document),
                    encoding="utf-8")
    monkeypatch.setenv("ROMARR_POPULAR_SEED", str(path))
    return path


def _popular(dats, **kwargs):
    rows, _ = dat_catalog_page(dats, limit=50, **kwargs)
    return [row["title"] for row in rows]


# Four retail dumps of Space Mutants beat two of anything else unseeded.
_CATALOG = ("Space Mutants (USA)", "Space Mutants (Europe)", "Space Mutants (Japan)",
            "Space Mutants (USA) (Rev 1)", "Duck Hunt (World)",
            "Super Mario Bros. (World)", "Legend of Zelda, The (USA)",
            "Legend of Zelda, The (Europe)", "Final Fantasy III (Japan)",
            "Game Genie (USA)", "Pac-Man (USA)", "Pac-Man (Japan)")


def test_seeded_titles_lead_popular_by_sales(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": "Duck Hunt", "sales": 28310000},
        {"title": "Super Mario Bros.", "sales": 40240000},
        {"title": "The Legend of Zelda", "sales": 6510000},
        {"title": "Not In Any DAT", "sales": 99000000},
    ]}})
    assert _popular([_named(_NES, *_CATALOG)]) == [
        "Super Mario Bros.", "Duck Hunt", "Legend of Zelda, The",
        # Unseeded: 0005's order, by retail releases.
        "Space Mutants", "Pac-Man", "Final Fantasy III", "Game Genie"]


def test_ranked_titles_follow_sold_ones_and_unseeded_systems_keep_their_order(
        tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {
        "nes": [{"title": "Duck Hunt", "sales": 100}, {"title": "Pac-Man", "rank": 2},
                {"title": "Final Fantasy 3", "rank": 1}],
    }})
    snes = _named(_SNES, "Chrono Trigger (USA)", "Chrono Trigger (Japan)", "Uniracers (USA)")
    titles = _popular([_named(_NES, *_CATALOG), snes])
    # Sales first, then rank 1 (roman numeral read as a number), then rank 2.
    assert titles[:3] == ["Duck Hunt", "Final Fantasy III", "Pac-Man"]
    # Everything else, either system, in 0005's order.
    assert titles[3:] == ["Space Mutants", "Chrono Trigger", "Legend of Zelda, The",
                          "Uniracers", "Super Mario Bros.", "Game Genie"]


def test_a_title_listed_without_sales_or_rank_takes_its_list_position(tmp_path, monkeypatch):
    # Duck Hunt has one retail dump, Pac-Man two: only the list puts it first.
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": "Duck Hunt"}, {"title": "Pac-Man"}]}})
    assert _popular([_named(_NES, *_CATALOG)])[:2] == ["Duck Hunt", "Pac-Man"]


def test_a_row_two_seed_entries_match_keeps_the_better_place(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": "Final Fantasy III", "sales": 10}, {"title": "Pac-Man", "sales": 5},
        {"title": "Final Fantasy 3", "sales": 1}]}})
    assert _popular([_named(_NES, *_CATALOG)])[:2] == ["Final Fantasy III", "Pac-Man"]


def test_equal_seed_places_are_ordered_by_retail_releases(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": "Duck Hunt", "sales": 5}, {"title": "Pac-Man", "sales": 5},
        {"title": "Space Mutants", "sales": 5}]}})
    assert _popular([_named(_NES, *_CATALOG)])[:3] == [
        "Space Mutants", "Pac-Man", "Duck Hunt"]


def test_a_seed_never_lifts_a_title_popular_sinks(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": "Game Genie", "sales": 9_000_000},
        {"title": "Contra", "sales": 8_000_000},
        {"title": "Duck Hunt", "sales": 1}]}})
    titles = _popular([_named(_NES, *_CATALOG, "Contra (USA) (Proto)")])
    assert titles[0] == "Duck Hunt"
    assert titles[-2:] == ["Game Genie", "Contra"]


def test_seed_matching_joins_spellings_but_not_a_dat_subtitle(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {
        "platforms": {"snes": [
            {"title": "Street Fighter II: The World Warrior", "sales": 6},
            {"title": "Pokémon Red", "sales": 5},
            {"title": "Romancing SaGa 2", "sales": 4},
            {"title": "Final Fantasy VII", "sales": 3},
            {"title": "Sonic & Knuckles", "sales": 2},
            {"title": "Resident Evil", "sales": 1},
            {"title": "Pro Yakyū Family Stadium", "sales": 1},
            {"title": "Disney's Aladdin", "sales": 1},
        ]},
        "aliases": {"snes": {"Disney's Aladdin": ["Aladdin"]}},
    })
    dat = _named(_SNES, "Street Fighter II (USA)", "Pokemon - Red Version (USA, Europe)",
                 "Romancing Sa-Ga 2 (Japan)", "Final Fantasy VII (USA) (Disc 1)",
                 "Final Fantasy VII (USA) (Disc 2)", "Sonic and Knuckles (World)",
                 "Resident Evil - Code - Veronica X (USA)",
                 "Pro Yakyuu - Family Stadium (Japan)", "Aladdin (USA)",
                 "Uniracers (USA)", "Uniracers (Europe)")
    titles = _popular([dat])
    assert titles[:5] == ["Street Fighter II", "Pokemon - Red Version", "Romancing Sa-Ga 2",
                          "Final Fantasy VII (Disc 1)", "Sonic and Knuckles"]
    assert set(titles[5:7]) == {"Pro Yakyuu - Family Stadium", "Aladdin"}
    # "Resident Evil" is not "Resident Evil - Code - Veronica X": unseeded.
    assert titles[7:] == ["Uniracers", "Resident Evil - Code - Veronica X",
                          "Final Fantasy VII (Disc 2)"]


def test_a_seed_title_seeds_one_row_its_best(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"snes": [
        {"title": "Final Fantasy VII", "sales": 10}]}})
    dat = _named(_SNES, "Final Fantasy VII (USA) (Disc 1)", "Final Fantasy VII (Japan) (Disc 1)",
                 "Final Fantasy VII (Europe)", "Uniracers (USA)", "Uniracers (Europe)",
                 "Uniracers (Japan)")
    assert _popular([dat]) == ["Final Fantasy VII (Disc 1)", "Uniracers", "Final Fantasy VII"]


def test_seeded_popular_paging_is_exact(tmp_path, monkeypatch):
    names = [f"Game {n:03} (USA)" for n in range(60)]
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": f"Game {n:03}", "sales": 1000 - n} for n in range(0, 60, 3)]}})
    dat = _named(_NES, *names)
    everything = _popular([dat])
    assert len(everything) == 50
    pages, offset = [], 0
    while offset is not None:
        rows, offset = dat_catalog_page([dat], limit=7, offset=offset)
        pages.extend(row["title"] for row in rows)
    assert len(pages) == 60 == len(set(pages))
    assert pages[:50] == everything
    assert pages[:20] == [f"Game {n:03}" for n in range(0, 60, 3)]


def _search(dats, query, **kwargs):
    rows, _ = dat_catalog_page(dats, query=query, limit=50, **kwargs)
    return [row["title"] for row in rows]


# Unseeded, a "mario" search orders each tier by variants, then length.
_MARIOS = ("Mario (USA)",
           "Mario Party (USA)", "Mario Party (Europe)", "Mario Party (Japan)",
           "Mario Golf (USA)", "Mario Golf (Europe)",
           "Mario Kart (USA)", "Mario Clash (USA)", "Mario Bros. (USA)",
           "Super Mario World (USA)", "Super Mario World (Europe)",
           "Super Mario World (Japan)", "Super Mario World (Korea)",
           "Dr. Mario (USA)")


def test_seeded_titles_lead_their_search_tier(tmp_path, monkeypatch):
    assert _search([_named(_SNES, *_MARIOS)], "mario") == [
        "Mario", "Super Mario World", "Mario Party", "Mario Golf", "Dr. Mario",
        "Mario Bros.", "Mario Kart", "Mario Clash"]
    _seed(tmp_path, monkeypatch, {"platforms": {"snes": [
        {"title": "Mario Clash", "rank": 1},
        {"title": "Mario Bros.", "sales": 5},
        {"title": "Mario Kart", "sales": 9},
        {"title": "Dr. Mario", "sales": 100},
    ]}})
    assert _search([_named(_SNES, *_MARIOS)], "mario") == [
        # The exact title stays first, though only others are seeded.
        "Mario",
        # One tier for a first or later word: by sales, so the later-word
        # best seller leads, then rank, then the unseeded order.
        "Dr. Mario", "Mario Kart", "Mario Bros.", "Mario Clash",
        "Super Mario World", "Mario Party", "Mario Golf"]


def test_a_seeded_substring_match_stays_behind_the_better_tiers(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"snes": [{"title": "Wario", "sales": 9}]}})
    dat = _named(_SNES, "Wario (USA)", "Ario (USA)", "Bario Land (USA)",
                 "Bario Land (Europe)", "Super Ario (USA)")
    assert _search([dat], "ario") == ["Ario", "Super Ario", "Wario", "Bario Land"]


def test_a_seed_title_lifts_one_row_in_search(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"snes": [
        {"title": "Final Fantasy VII", "sales": 10}]}})
    dat = _named(_SNES, "Final Fantasy VII (USA) (Disc 1)", "Final Fantasy VII (Japan) (Disc 1)",
                 "Final Fantasy VII (Europe)", "Final Fantasy Tactics (USA)",
                 "Final Fantasy Tactics (Europe)", "Final Fantasy Tactics (Japan)")
    assert _search([dat], "final fantasy") == [
        "Final Fantasy VII (Disc 1)", "Final Fantasy Tactics", "Final Fantasy VII"]


def test_equal_seed_places_keep_the_search_order(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"snes": [
        {"title": "Mario Clash", "sales": 5}, {"title": "Mario Golf", "sales": 5},
        {"title": "Mario Bros.", "sales": 5}]}})
    # Prototypes count as variants in search, not in Popular: search keeps its own.
    dat = _named(_SNES, *_MARIOS, "Mario Clash (USA) (Proto 1)", "Mario Clash (USA) (Proto 2)")
    assert _search([dat], "mario")[1:5] == [
        "Mario Clash", "Mario Golf", "Mario Bros.", "Super Mario World"]


def test_seeded_search_paging_is_exact(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, {"platforms": {"nes": [
        {"title": f"Game {n:03}", "sales": 1000 + n} for n in range(0, 60, 3)]}})
    dat = _named(_NES, *(f"Game {n:03} (USA)" for n in range(60)))
    pages, offset = [], 0
    while offset is not None:
        rows, offset = dat_catalog_page([dat], query="game", limit=7, offset=offset)
        pages.extend(row["title"] for row in rows)
    assert len(pages) == 60 == len(set(pages))
    assert pages[:20] == [f"Game {n:03}" for n in range(57, -1, -3)]


@pytest.mark.parametrize("setting", ["off", "absent", "malformed"])
def test_without_a_usable_seed_search_is_unchanged(tmp_path, monkeypatch, setting):
    queries = ("mario", "super mario", "ario", "r", "the mario")
    expected = [_search([_named(_SNES, *_MARIOS)], q) for q in queries]
    if setting == "malformed":
        _seed(tmp_path, monkeypatch, "{not json")
    else:
        monkeypatch.setenv("ROMARR_POPULAR_SEED",
                           "off" if setting == "off" else str(tmp_path / "absent.json"))
    dat = _named(_SNES, *_MARIOS)
    assert [_search([dat], q) for q in queries] == expected


@pytest.mark.parametrize("document", [
    "{not json", "[]", '{"platforms": []}', '{"platforms": {"nes": {}}}',
    '{"platforms": {"nes": [{"sales": 5}]}}', '{"platforms": {"nes": [{"title": "X", "sales": -1}]}}',
    '{"platforms": {"nes": [{"title": "X", "rank": true}]}}',
    '{"platforms": {"nes": []}, "aliases": []}',
    '{"platforms": {"nes": [{"title": "X"}]}, "aliases": {"nes": {"X": "Y"}}}',
    '{"platforms": {"nes": [{"title": "X"}]}, "aliases": {"nes": ["X"]}}',
])
def test_a_malformed_seed_gives_the_unseeded_order_and_one_log_line(
        tmp_path, monkeypatch, caplog, document):
    expected = _popular([_named(_NES, *_CATALOG)])
    _seed(tmp_path, monkeypatch, document)
    with caplog.at_level(logging.WARNING, logger="romarr.popular_seed"):
        assert _popular([_named(_NES, *_CATALOG)]) == expected
    assert len([r for r in caplog.records if r.name == "romarr.popular_seed"]) == 1
    assert "unusable" in caplog.text


def test_a_missing_seed_file_gives_the_unseeded_order_and_one_log_line(
        tmp_path, monkeypatch, caplog):
    expected = _popular([_named(_NES, *_CATALOG)])
    monkeypatch.setenv("ROMARR_POPULAR_SEED", str(tmp_path / "absent.json"))
    with caplog.at_level(logging.WARNING, logger="romarr.popular_seed"):
        assert _popular([_named(_NES, *_CATALOG)]) == expected
    assert len(caplog.records) == 1 and "does not exist" in caplog.text


def test_no_seed_configured_is_silent(caplog):
    with caplog.at_level(logging.DEBUG, logger="romarr.popular_seed"):
        assert load_popular_seed() == {}
    assert caplog.records == []


def test_the_bundled_seed_is_the_default_and_off_turns_it_off(tmp_path, monkeypatch):
    import romarr.popular_seed as module
    bundled = tmp_path / "popular_seed.json"
    bundled.write_text('{"platforms": {"nes": [{"title": "Pac-Man", "sales": 3}]}}')
    monkeypatch.setattr(module, "BUNDLED_SEED", bundled)
    assert seed_path() == bundled
    assert _popular([_named(_NES, *_CATALOG)])[0] == "Pac-Man"
    monkeypatch.setenv("ROMARR_POPULAR_SEED", "off")
    assert seed_path() is None
    assert _popular([_named(_NES, *_CATALOG)])[0] == "Space Mutants"


def test_an_oversized_seed_is_refused(tmp_path, monkeypatch, caplog):
    import romarr.popular_seed as module
    path = _seed(tmp_path, monkeypatch, {"platforms": {"nes": [{"title": "Pac-Man", "sales": 3}]}})
    monkeypatch.setattr(module, "MAX_SEED_BYTES", 10)
    assert load_popular_seed(path) == {}
    assert "larger than 10 bytes" in caplog.text


def test_parse_seed_reads_aliases_and_ignores_other_keys():
    seed = parse_seed({"attribution": "x", "sources": [], "platforms": {"gb": [
        {"title": "Pokémon Red", "sales": 31}, {"title": "Tetris", "rank": 4}]},
        "aliases": {"gb": {"Pokémon Red": ["Pokemon - Red Version"]}}})
    assert [(e.titles, e.sales, e.rank) for e in seed["gb"]] == [
        (("Pokémon Red", "Pokemon - Red Version"), 31, None), (("Tetris",), None, 4)]
