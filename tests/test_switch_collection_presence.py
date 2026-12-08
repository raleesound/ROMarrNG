"""A resolved display name must not erase Switch package ownership evidence."""

from dataclasses import replace

import pytest

from romarr.app import ROMarr
from romarr.libraries import Game
from romarr.titled import SWITCH_COLLECTION
from test_switch_integration import BASE, UPDATE, index


def evidence(title_id=BASE, version=0, **changes):
    return {
        "title_id": title_id, "source": "cnmt", "identity_scope": "content",
        "metadata_status": "identified", "requires_review": False,
        "file_version": version, "version_source": "cnmt", **changes,
    }


def game(*, name="Resolved display name", switch=None, locator="", path=""):
    return Game(id="fixture", name=name, platform="Nintendo Switch", platform_slug="switch",
                switch=switch, locator=locator, path=path)


def service(tmp_path, games):
    instance = ROMarr({"ROMARR_DATA": str(tmp_path / "state.json")})
    instance.titled = index()
    instance._titled_loaded = True
    instance._publish_library(games, "", partial=False)
    return instance


def plan(instance, *, kinds="base", **options):
    return instance.collection_plan(SWITCH_COLLECTION, query=BASE, kinds=kinds, **options)


def test_resolved_display_name_preserves_same_owned_title_and_version(tmp_path):
    original = game(name=f"Zelda [{BASE}][v0]", switch=evidence(
        source="ticket", version_source="filename"),
        locator=f"switch/Zelda [{BASE}][v0].nsp")
    instance = service(tmp_path, [original])
    before = plan(instance)
    instance._publish_library([replace(original, name="The Legend of Zelda: Breath of the Wild")],
                              "", partial=False)
    after = plan(instance)
    assert before["counts"]["have"] == after["counts"]["have"] == 1
    assert before["counts"]["missing"] == after["counts"]["missing"] == 0
    assert after["counts"]["verified"] == 0
    assert after["titles"][0]["status"] == "unknown"


def test_embedded_update_version_matches_without_any_filename_tag(tmp_path):
    instance = service(tmp_path, [game(switch=evidence(UPDATE, 131072), locator="switch/mystery.nsp")])
    report = plan(instance, kinds="update")
    assert report["counts"]["have"] == 1
    assert report["counts"]["missing"] == 0
    assert report["titles"][0]["version"] == 131072
    assert report["counts"]["verified"] == 0


@pytest.mark.parametrize("version,source", [
    (65536, "cnmt"), (None, ""), (-1, "cnmt"), (True, "cnmt"),
    ("131072", "cnmt"), (131072, "catalogue"),
])
def test_old_unknown_or_unestablished_versions_never_become_latest(tmp_path, version, source):
    instance = service(tmp_path, [game(switch=evidence(UPDATE, version, version_source=source))])
    report = plan(instance, kinds="update")
    assert report["counts"]["have"] == 0
    assert report["counts"]["missing"] == 1


def test_unknown_base_version_is_not_invented_as_zero(tmp_path):
    instance = service(tmp_path, [game(switch=evidence(version=None, version_source=""))])
    assert instance._present_switch_titles() == {f"[{BASE}]": "unknown"}
    assert plan(instance)["counts"]["missing"] == 1


@pytest.mark.parametrize("changes", [
    {"requires_review": True, "filename_conflict": True},
    {"requires_review": True, "filename_version_conflict": True},
    {"metadata_status": "ambiguous", "requires_review": True},
    {"metadata_status": "invalid", "source": "filename"},
    {"metadata_status": "unavailable", "source": "filename"},
    {"identity_scope": "family", "source": "ticket"},
    {"source": "name", "identity_scope": "name"},
])
def test_unselected_evidence_cannot_claim_ownership_through_old_filename(tmp_path, changes):
    instance = service(tmp_path, [game(name=f"Plausible [{BASE}] [v0]",
                                      switch=evidence(**changes),
                                      locator=f"switch/Plausible [{BASE}] [v0].nsp")])
    report = plan(instance)
    assert report["counts"]["have"] == 0
    assert report["counts"]["missing"] == 1


def test_legacy_tagged_names_keep_existing_presence(tmp_path):
    instance = service(tmp_path, [game(name=f"Zelda [{BASE}] [v0]")])
    assert plan(instance)["counts"]["have"] == 1


@pytest.mark.parametrize("field", ["locator", "path"])
def test_legacy_display_name_can_recover_tagged_package_basename(tmp_path, field):
    instance = service(tmp_path, [game(**{field: f"switch/Zelda [{BASE}] [v0].nsp"})])
    report = plan(instance)
    assert report["counts"]["have"] == 1
    assert report["counts"]["verified"] == 0


def test_legacy_locator_must_name_a_supported_package(tmp_path):
    instance = service(tmp_path, [game(locator=f"metadata/Zelda [{BASE}] [v0].json")])
    assert plan(instance)["counts"]["have"] == 0


@pytest.mark.parametrize("snapshot_state", ["partial", "failed", "loading"])
def test_switch_collection_keeps_complete_inventory_guard(tmp_path, snapshot_state):
    instance = service(tmp_path, [game(switch=evidence())])
    if snapshot_state == "partial":
        instance._library_partial = True
    elif snapshot_state == "failed":
        games, stamp, _ = instance._library_cache
        instance._library_cache = (games, stamp, "source unavailable")
    else:
        instance._library_cache = (None, 0, "")
    report = plan(instance)
    assert "error" in report and "incomplete" in report["error"]
    assert not instance._presence_complete


def test_generic_name_based_presence_is_unchanged(tmp_path):
    switch = game(name="Resolved Switch title", switch=evidence())
    other = Game(id="other", name="Super Metroid (USA)", platform="Super Nintendo", platform_slug="snes")
    instance = service(tmp_path, [switch, other])
    assert instance._present_titles("snes") == {"Super Metroid (USA)": "unknown"}
    assert instance._present_titles("switch") == {"Resolved Switch title": "unknown"}
    assert set(instance._present_switch_titles()) == {f"[{BASE}] [v0]"}
