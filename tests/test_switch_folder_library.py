"""Normal local-library scans share the embedded Switch identification path."""

import json
from dataclasses import asdict

from romarr.app import ROMarr
from romarr.libraries import FolderConfig, FolderLibrary
from romarr.titled import SwitchTitle, identify_switch_rom
from test_switch_integration import BASE, OTHER, index, ticket_package


def test_durable_folder_scan_displays_embedded_title_and_retains_evidence(tmp_path):
    root = tmp_path / "roms"
    switch = root / "switch"
    switch.mkdir(parents=True)
    (switch / "mystery.nsp").write_bytes(ticket_package(BASE))
    service = ROMarr({"ROMARR_DATA": str(tmp_path / "state.json"),
                      "LIBRARY_KIND": "folder", "LIBRARY_PATH": str(root)})
    service.titled = index()
    service._titled_loaded = True
    backend = service.game_libraries[0][1]
    backend.scan_slice(seconds=10)
    game = backend.games()[0]
    assert game.name == "The Legend of Zelda: Breath of the Wild"
    assert game.switch["title_id"] == BASE
    assert game.switch["source"] == "ticket"
    assert game.switch["checksum_verified"] is False
    assert not game.switch["requires_review"]
    assert game.locator == "switch/mystery.nsp"
    json.dumps(asdict(game))


def test_folder_keeps_filename_when_embedded_identity_conflicts(tmp_path):
    root = tmp_path / "switch"
    root.mkdir()
    path = root / f"Conflicting [{OTHER}].nsp"
    path.write_bytes(ticket_package(BASE))
    backend = FolderLibrary(FolderConfig(str(root)))
    backend.bind_switch_identification(lambda item: identify_switch_rom(item, index=index()))
    game = backend.games()[0]
    assert game.name == path.stem
    assert game.switch["title_id"] == BASE
    assert game.switch["filename_conflict"] and game.switch["requires_review"]


def test_snapshot_reuses_evidence_and_rescan_refreshes_catalogue_names(tmp_path):
    root = tmp_path / "switch"
    root.mkdir()
    (root / "mystery.nsp").write_bytes(ticket_package(BASE))
    catalogue = index()
    calls = []

    def identify(path):
        calls.append(path)
        return identify_switch_rom(path, index=catalogue)

    backend = FolderLibrary(FolderConfig(str(root)))
    backend.bind_switch_identification(identify)
    first = backend.games()[0]
    assert backend.games()[0] == first
    assert len(calls) == 1
    catalogue.add(SwitchTitle(BASE, name="Updated catalogue name"))
    backend.rescan()
    assert backend.games()[0].name == "Updated catalogue name"
    assert len(calls) == 2


def test_folder_without_titledb_names_still_retains_embedded_id(tmp_path):
    from romarr.titled import TitleDBIndex

    root = tmp_path / "switch"
    root.mkdir()
    (root / "mystery.nsp").write_bytes(ticket_package(BASE))
    backend = FolderLibrary(FolderConfig(str(root)))
    backend.bind_switch_identification(lambda item: identify_switch_rom(item, index=TitleDBIndex()))
    game = backend.games()[0]
    assert game.name == "mystery"
    assert game.switch["title_id"] == BASE
    assert game.switch["metadata_status"] == "identified"


def test_successful_catalogue_reload_invalidates_missing_name_cache(tmp_path, monkeypatch):
    from romarr import app
    from romarr.titled import TitleDBIndex

    root = tmp_path / "switch"
    root.mkdir()
    (root / "mystery.nsp").write_bytes(ticket_package(BASE))
    service = ROMarr({"ROMARR_DATA": str(tmp_path / "state.json"),
                      "LIBRARY_KIND": "folder", "LIBRARY_PATH": str(root)})
    service.titled = TitleDBIndex()
    service._titled_loaded = True
    backend = service.game_libraries[0][1]
    # Exercise the same metadata cache on repeated durable scan visits without
    # forcing rescan(), which would mask a missing catalogue-revision token.
    from romarr.platforms import resolve
    path = root / "mystery.nsp"
    before = backend._folder_game("id", path, path.name, resolve("switch"), "first")
    assert before["name"] == "mystery"
    monkeypatch.setattr(app, "build_titled_index", lambda: index())
    service.reload_titled()
    after = backend._folder_game("id", path, path.name, resolve("switch"), "second")
    assert after["name"] == "The Legend of Zelda: Breath of the Wild"
