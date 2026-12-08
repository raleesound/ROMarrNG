"""Embedded Switch identity reaches scans, organised records and imports."""

import json
from pathlib import Path
import struct
import zipfile

import pytest

from romarr.app import ROMarr
from romarr.dat import DatIndex, UNKNOWN
from romarr.library import import_rom
from romarr.platforms import resolve
from romarr.switch_metadata import SwitchMetadata, SwitchTitleMetadata
from romarr.titled import SwitchTitle, TitleDBIndex, identify_switch_rom


BASE = "01007ef00011e000"
UPDATE = "01007ef00011e800"
OTHER = "0100000000010000"


def ticket_package(*title_ids):
    """Synthetic PFS0 with independently encoded RSA-2048 Switch tickets.

    Outer and inner filenames contain no title ID: identity must come from
    each ticket body's RightsId at offset 0x160, after its 0x140-byte prefix.
    """
    members = []
    for number, title_id in enumerate(title_ids):
        ticket = bytearray(0x400)
        struct.pack_into("<I", ticket, 0, 0x010004)
        ticket[0x140:0x144] = b"Root"
        ticket[0x280] = 2
        ticket[0x2A0:0x2A8] = bytes.fromhex(title_id)
        members.append((f"metadata{number}.tik", bytes(ticket)))
    names = b""
    rows = b""
    payload = b""
    for name, data in members:
        rows += struct.pack("<QQII", len(payload), len(data), len(names), 0)
        names += name.encode() + b"\0"
        payload += data
    return b"PFS0" + struct.pack("<III", len(members), len(names), 0) + rows + names + payload


def index():
    result = TitleDBIndex(names_loaded=True)
    result.add(SwitchTitle(BASE, name="The Legend of Zelda: Breath of the Wild"))
    result.add(SwitchTitle(UPDATE, name="Breath of the Wild update",
                          versions={"65536": "2017", "131072": "2018"}))
    result.add(SwitchTitle(OTHER, name="Super Mario Odyssey"))
    return result


def service(tmp_path, **env):
    instance = ROMarr({"ROMARR_DATA": str(tmp_path / "state.json"), **env})
    instance.titled = index()
    instance._titled_loaded = True
    return instance


def metadata(title_id=UPDATE, *, version=None, source="cnmt", **kwargs):
    kind = "base" if title_id == BASE else "update"
    candidate = SwitchTitleMetadata(title_id.upper(), BASE.upper(), kind, version, source)
    return SwitchMetadata("identified", candidate.title_id, candidate.base_title_id,
                          kind, version, source, (candidate,), **kwargs)


def test_manual_scan_identifies_a_ticket_without_any_filename_id(tmp_path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "mystery.nsp").write_bytes(ticket_package(BASE))
    row = service(tmp_path).scan(str(incoming))["candidates"][0]
    catalogue = row["catalogue"]
    assert catalogue["source"] == "ticket"
    assert catalogue["title_id"] == BASE
    assert catalogue["status"] == "known_title_id"
    assert catalogue["title"]["name"] == "The Legend of Zelda: Breath of the Wild"
    assert catalogue["file_version"] is None
    assert catalogue["checksum_verified"] is False
    assert row["verdict"] == UNKNOWN
    json.dumps(row)


def test_embedded_identity_survives_an_empty_catalogue(tmp_path):
    path = tmp_path / "mystery.nsz"
    path.write_bytes(ticket_package(BASE))
    result = identify_switch_rom(path, index=TitleDBIndex())
    assert result["title_id"] == BASE
    assert result["kind"] == "base"
    assert result["metadata_status"] == "identified"
    assert result["status"] == "not_in_database"
    assert not result["checksum_verified"]


def test_embedded_id_wins_over_a_misleading_filename_without_auto_routing(tmp_path):
    path = tmp_path / f"Wrong [{OTHER}].nsp"
    path.write_bytes(ticket_package(UPDATE))
    result = identify_switch_rom(path, index=index())
    assert result["title_id"] == UPDATE
    assert result["filename_title_id"] == OTHER
    assert result["filename_conflict"] and result["requires_review"]
    assert not result["routing_eligible"]


@pytest.mark.parametrize("payload,status", [
    (ticket_package(BASE, OTHER), "ambiguous"),
    (b"PFS0" + struct.pack("<III", 1, 5, 0), "invalid"),
])
def test_ambiguous_or_damaged_container_cannot_fall_back_to_its_label(tmp_path, payload, status):
    path = tmp_path / f"Plausible [{BASE}].nsp"
    path.write_bytes(payload)
    result = identify_switch_rom(path, index=index())
    assert result["metadata_status"] == status
    assert result["status"] == status
    assert not result["title_id"] and result["title"] is None
    assert result["requires_review"] and not result["routing_eligible"]


def test_unsupported_package_retains_explicit_filename_fallback(tmp_path):
    path = tmp_path / f"Game [{UPDATE}] v65536.nsp"
    path.write_bytes(b"unrecognised format")
    result = identify_switch_rom(path, index=index())
    assert result["metadata_status"] == "unsupported"
    assert result["source"] == "filename" and result["title_id"] == UPDATE
    assert result["file_version"] == 65536
    assert result["version_source"] == "filename"
    assert not result["checksum_verified"]


def test_adjacent_filename_title_and_version_tags_are_recognised(tmp_path):
    path = tmp_path / f"Game [{UPDATE}][v65536].nsp"
    path.write_bytes(b"unrecognised format")
    result = identify_switch_rom(path, index=index())
    assert result["file_version"] == 65536
    assert result["version_source"] == "filename"


def test_cnmt_version_wins_over_filename_and_catalogue_versions(tmp_path, monkeypatch):
    from romarr import switch_metadata
    monkeypatch.setattr(switch_metadata, "inspect_switch_file",
                        lambda *args, **kwargs: metadata(version=65536))
    result = identify_switch_rom(tmp_path / f"Game [{UPDATE}] [v0].nsp", index=index())
    assert result["file_version"] == 65536
    assert result["latest_version"] == 131072
    assert result["version_source"] == "cnmt"
    assert result["filename_version_conflict"] and result["requires_review"]


def test_cartridge_update_ticket_names_family_without_classifying_whole_card(tmp_path, monkeypatch):
    from romarr import switch_metadata
    monkeypatch.setattr(switch_metadata, "inspect_switch_file",
                        lambda *args, **kwargs: metadata(source="ticket"))
    result = identify_switch_rom(tmp_path / "mystery.xcz", index=index())
    assert result["title_id"] == BASE
    assert result["raw_title_id"] == UPDATE
    assert result["identity_scope"] == "family"
    assert result["kind"] == "unknown" and result["file_version"] is None
    assert not result["routing_eligible"]


def test_private_keys_path_reaches_scan_without_entering_result(tmp_path, monkeypatch):
    from romarr import switch_metadata
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "mystery.nsp").write_bytes(ticket_package(BASE))
    seen = []
    keys = str(tmp_path / "private-prod.keys")
    def inspect(path, *, keys_path=None):
        seen.append(keys_path)
        return metadata(BASE)
    monkeypatch.setattr(switch_metadata, "inspect_switch_file", inspect)
    instance = service(tmp_path, SWITCH_KEYS_PATH=keys)
    result = instance.scan(str(incoming))
    assert seen == [keys]
    assert keys not in json.dumps(result)
    assert "SWITCH_KEYS_PATH" not in instance.store.settings


def test_import_exposes_embedded_identity_without_claiming_dat_verification(tmp_path):
    path = tmp_path / "mystery.nsp"
    path.write_bytes(ticket_package(BASE))
    result, = import_rom(path, resolve("switch"), tmp_path / "library", switch_index=index())
    assert result.ok and result.destination.read_bytes() == path.read_bytes()
    assert result.info["switch"]["title_id"] == BASE
    assert result.verification.status == UNKNOWN
    assert not result.info["switch"]["checksum_verified"]
    json.dumps(result.info)


def test_unlabelled_ticket_update_does_not_classify_an_entire_nsp_bundle(tmp_path):
    path = tmp_path / "mystery.nsp"
    path.write_bytes(ticket_package(UPDATE))
    result, = import_rom(path, resolve("switch"), tmp_path / "library",
                         switch_index=index(), route_switch_catalog=True)
    assert result.ok
    assert result.destination.parent.name == "switch"
    assert result.info["switch"]["title_id"] == UPDATE
    assert not result.info["switch"]["routing_eligible"]


def test_corroborated_ticket_update_respects_the_existing_routing_opt_in(tmp_path):
    path = tmp_path / f"Game [{UPDATE}].nsp"
    path.write_bytes(ticket_package(UPDATE))
    enabled, = import_rom(path, resolve("switch"), tmp_path / "enabled",
                          switch_index=index(), route_switch_catalog=True)
    disabled, = import_rom(path, resolve("switch"), tmp_path / "disabled",
                           switch_index=index(), route_switch_catalog=False)
    assert enabled.ok and enabled.destination.parent.name == "Updates"
    assert disabled.ok and disabled.destination.parent.name == "switch"


def test_keyed_content_can_route_without_a_catalogue_entry(tmp_path, monkeypatch):
    from romarr import switch_metadata
    monkeypatch.setattr(switch_metadata, "inspect_switch_file",
                        lambda *args, **kwargs: metadata(version=65536))
    path = tmp_path / "mystery.nsp"
    path.write_bytes(ticket_package(UPDATE))
    result, = import_rom(path, resolve("switch"), tmp_path / "library",
                         switch_index=TitleDBIndex(), route_switch_catalog=True)
    assert result.ok and result.destination.parent.name == "Updates"
    assert result.info["switch"]["file_version"] == 65536


def test_partial_keyed_inventory_cannot_route_from_one_readable_manifest(tmp_path, monkeypatch):
    from romarr import switch_metadata
    monkeypatch.setattr(switch_metadata, "inspect_switch_file",
                        lambda *args, **kwargs: metadata(version=65536, complete=False))
    path = tmp_path / "mystery.nsp"
    path.write_bytes(ticket_package(UPDATE))
    result, = import_rom(path, resolve("switch"), tmp_path / "library",
                         switch_index=index(), route_switch_catalog=True)
    assert result.ok and result.destination.parent.name == "switch"
    assert result.info["switch"]["title_id"] == UPDATE
    assert not result.info["switch"]["metadata_complete"]
    assert not result.info["switch"]["routing_eligible"]


def test_inspection_limit_cannot_promote_filename_to_automatic_routing(tmp_path, monkeypatch):
    from romarr import switch_metadata
    monkeypatch.setattr(switch_metadata, "inspect_switch_file", lambda *args, **kwargs:
                        SwitchMetadata("unavailable", details=("Inspection budget exceeded.",), complete=False))
    result = identify_switch_rom(tmp_path / f"Game [{UPDATE}].nsp", index=index())
    assert result["source"] == "filename" and result["title_id"] == UPDATE
    assert result["requires_review"] and not result["routing_eligible"]
    assert result["metadata_details"] == ["Inspection budget exceeded."]


@pytest.mark.parametrize("require_verified", [False, True])
def test_archived_switch_package_is_extracted_once_and_staging_is_cleaned(
        tmp_path, monkeypatch, require_verified):
    from romarr import library
    package = ticket_package(BASE)
    path = tmp_path / "download.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("nested/mystery.nsp", package)
        archive.writestr("../../outside.nsp", package)
    copies, stages = [], []
    copy = library._ZipSource.copy
    temporary_directory = library.tempfile.TemporaryDirectory
    def copied(self, name, destination):
        copies.append(name)
        return copy(self, name, destination)
    def temporary(*args, **kwargs):
        result = temporary_directory(*args, **kwargs)
        stages.append(Path(result.name))
        return result
    monkeypatch.setattr(library._ZipSource, "copy", copied)
    monkeypatch.setattr(library.tempfile, "TemporaryDirectory", temporary)
    result, = import_rom(path, resolve("switch"), tmp_path / "library",
                         dats=DatIndex(), require_verified=require_verified,
                         switch_index=index())
    assert copies == ["nested/mystery.nsp"]
    assert stages and all(not stage.exists() for stage in stages)
    if require_verified:
        assert not result.ok
        assert not (tmp_path / "library" / "switch" / "mystery.nsp").exists()
    else:
        assert result.ok and result.destination.read_bytes() == package
        assert result.info["switch"]["source"] == "ticket"
        assert result.info["switch"]["title_id"] == BASE


def test_archive_staging_retains_existing_member_byte_budget(tmp_path, monkeypatch):
    path = tmp_path / "download.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mystery.nsp", ticket_package(BASE))
    monkeypatch.setenv("ROMARR_MAX_MEMBER_BYTES", "100")
    result, = import_rom(path, resolve("switch"), tmp_path / "library", switch_index=index())
    assert not result.ok and "budget" in result.reason


def test_organizer_persists_embedded_version_and_review_evidence(tmp_path, monkeypatch):
    from romarr import switch_metadata
    root, shared = tmp_path / "roms", tmp_path / "metadata"
    (root / "switch").mkdir(parents=True)
    shared.mkdir()
    (root / "switch" / "mystery.nsp").write_bytes(ticket_package(UPDATE))
    monkeypatch.setattr(switch_metadata, "inspect_switch_file",
                        lambda *args, **kwargs: metadata(version=65536))
    instance = service(tmp_path, LIBRARY_PATH=str(root), ROMARR_METADATA_PATH=str(shared))
    instance.organizer._scan("switch", False)
    row, = instance.organizer.records("switch")["items"]
    assert row["switch"]["title_id"] == UPDATE
    assert row["switch"]["file_version"] == 65536
    assert row["switch"]["latest_version"] == 131072
    assert row["switch"]["version_status"] == "outdated"
    assert row["switch"]["source"] == "cnmt"
    assert row["confidence"] == "title_id_catalog"
    assert not row["switch"]["bytes_verified"]


def test_organizer_retains_ambiguous_metadata_in_review_list(tmp_path):
    root, shared = tmp_path / "roms", tmp_path / "metadata"
    (root / "switch").mkdir(parents=True)
    shared.mkdir()
    (root / "switch" / f"Game [{BASE}].nsp").write_bytes(ticket_package(BASE, OTHER))
    instance = service(tmp_path, LIBRARY_PATH=str(root), ROMARR_METADATA_PATH=str(shared))
    instance.organizer._scan("switch", False)
    row, = instance.organizer.records("switch", review_only=True)["items"]
    assert row["confidence"] == "switch_review"
    assert row["switch"]["metadata_status"] == "ambiguous"
    assert not row["switch"]["title_id"]
    assert row["switch"]["requires_review"]
    assert not instance.organizer.rename_plan("switch")["operations"]


def test_organizer_preserves_new_embedded_id_without_catalogue_name(tmp_path):
    root, shared = tmp_path / "roms", tmp_path / "metadata"
    (root / "switch").mkdir(parents=True)
    shared.mkdir()
    (root / "switch" / "mystery.nsp").write_bytes(ticket_package(BASE))
    instance = service(tmp_path, LIBRARY_PATH=str(root), ROMARR_METADATA_PATH=str(shared))
    instance.titled = TitleDBIndex()
    instance.organizer._scan("switch", False)
    row, = instance.organizer.records("switch", review_only=True)["items"]
    assert row["confidence"] == "embedded_title_id"
    assert row["switch"]["title_id"] == BASE
    assert row["switch"]["catalog_status"] == "not_in_database"
    assert row["switch"]["source"] == "ticket"
