"""SeerrNG intake recognises renamed library files and surviving imports."""

from __future__ import annotations

from pathlib import Path

from romarr.app import _seerr_library_lookup, _seerr_library_matches
from romarr.store import QueueItem, SeerrRequest


class Service:
    def __init__(self, rows, queue, root):
        self._rows = rows
        self.queue = queue
        self._root = root
        self._library_cache = (None, None, "")

    def library_view(self, *args, **kwargs):
        return {"items": list(self._rows)}

    def library_for(self, platform):  # noqa: ARG002
        return ({"name": "lib"}, object())

    def default_library(self):
        return ({"name": "lib"}, object())

    def library_root(self, cfg):  # noqa: ARG002
        return Path(self._root)


def test_a_no_intro_renamed_file_matches_the_catalog_title(tmp_path):
    service = Service([{
        "name": "Fire Emblem - The Sacred Stones (Europe) (En,Fr,De,Es,It)",
        "platform": "gba",
    }], [], tmp_path)
    request = SeerrRequest("r1", "Fire Emblem: The Sacred Stones", "gba")

    assert _seerr_library_matches(service, request)


def test_metadata_title_matches_when_the_file_name_does_not(tmp_path):
    service = Service([{
        "name": "fire-emblem-sacred-stones.gba",
        "platform": "gba",
        "metadata_title": "Fire Emblem: The Sacred Stones",
    }], [], tmp_path)
    request = SeerrRequest("r1", "Fire Emblem: The Sacred Stones", "gba")

    assert _seerr_library_matches(service, request)


def test_an_imported_queue_row_matches_when_the_shelf_row_does_not(tmp_path):
    rom = tmp_path / "Fire Emblem - The Sacred Stones.gba"
    rom.write_bytes(b"rom")
    queue = [QueueItem("Fire Emblem: The Sacred Stones", "gba", "release",
                       0, "imported", imported_paths=[str(rom)])]
    service = Service([], queue, tmp_path)
    request = SeerrRequest("r1", "Fire Emblem: The Sacred Stones", "gba")

    assert _seerr_library_matches(service, request)


def test_already_in_the_library_failure_does_not_hide_the_imported_copy(tmp_path):
    rom = tmp_path / "Fire Emblem - The Sacred Stones.gba"
    rom.write_bytes(b"rom")
    queue = [
        QueueItem("Fire Emblem: The Sacred Stones", "gba", "release", 0,
                  "imported", imported_paths=[str(rom)]),
        QueueItem("Fire Emblem: The Sacred Stones", "gba", "release", 0,
                  "import-failed", detail="already in the library"),
    ]
    service = Service([], queue, tmp_path)

    got = _seerr_library_lookup(
        service, [{"title": "Fire Emblem: The Sacred Stones", "platform": "gba"}])

    assert got["matches"] == [
        {"title": "Fire Emblem: The Sacred Stones", "platform": "gba"}]


def test_a_real_incomplete_import_still_blocks_lookup(tmp_path):
    rom = tmp_path / "Fire Emblem - The Sacred Stones.gba"
    rom.write_bytes(b"rom")
    queue = [
        QueueItem("Fire Emblem: The Sacred Stones", "gba", "release", 0,
                  "imported", imported_paths=[str(rom)]),
        QueueItem("Fire Emblem: The Sacred Stones", "gba", "release", 0,
                  "import-failed", detail="incomplete game import"),
    ]
    service = Service([], queue, tmp_path)

    got = _seerr_library_lookup(
        service, [{"title": "Fire Emblem: The Sacred Stones", "platform": "gba"}])

    assert got["matches"] == []
