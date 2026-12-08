"""Synthetic, redistributable Switch metadata fixtures; no console/game keys."""

import hashlib
import struct

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from romarr.switch_metadata import (
    MAX_ENTRIES, _CtrView, _FileView, _decrypt_xts,
    inspect_switch_file,
)


BASE_ID = 0x0100AA0012346000
OTHER_ID = 0x0100BB0056788000
HEADER_KEY = bytes(range(32))
CONTENT_KEY = bytes(range(32, 48))
AREA_KEY = bytes(range(48, 64))
TITLE_KEK = bytes(range(64, 80))


def make_ticket(title_id=BASE_ID, *, signature_type=0x010004, generation=1,
                title_key=None, title_kek=TITLE_KEK, personalized=False):
    offsets = {0x010000: 0x240, 0x010001: 0x140, 0x010002: 0x80,
               0x010003: 0x240, 0x010004: 0x140, 0x010005: 0x80,
               0x010006: 0x40}
    offset = offsets[signature_type]
    result = bytearray(offset + 0x2C0)
    struct.pack_into("<I", result, 0, signature_type)
    issuer = b"Root-CA00000003-XS00000020"
    result[offset:offset + len(issuer)] = issuer
    result[offset + 0x140] = 2
    result[offset + 0x141] = int(personalized)
    result[offset + 0x145] = generation
    result[offset + 0x160:offset + 0x170] = title_id.to_bytes(8, "big") + bytes(7) + bytes([generation])
    if title_key is not None:
        encryptor = Cipher(algorithms.AES(title_kek), modes.ECB()).encryptor()
        result[offset + 0x40:offset + 0x50] = encryptor.update(title_key) + encryptor.finalize()
    return bytes(result)


def make_container(entries, *, magic=b"PFS0"):
    """entries is an iterable of (name, bytes); supports PFS0 and HFS0."""
    entries = list(entries)
    width = 24 if magic == b"PFS0" else 64
    names = bytearray()
    records = bytearray()
    payload = bytearray()
    for name, contents in entries:
        record = bytearray(width)
        struct.pack_into("<QQI", record, 0, len(payload), len(contents), len(names))
        if magic == b"HFS0":
            hashed_size = min(len(contents), 0x200)
            struct.pack_into("<I", record, 20, hashed_size)
            record[32:64] = hashlib.sha256(contents[:hashed_size]).digest()
        records.extend(record)
        names.extend(name.encode("utf-8") + b"\0")
        payload.extend(contents)
    return magic + struct.pack("<III", len(entries), len(names), 0) + records + names + payload


def make_xci(entries):
    secure = make_container(entries, magic=b"HFS0")
    root = make_container([("secure", secure)], magic=b"HFS0")
    header = bytearray(0x200)
    header[0x100:0x104] = b"HEAD"
    struct.pack_into("<Q", header, 0x130, len(header))
    return bytes(header) + root


def make_cnmt(title_id=BASE_ID, *, kind="base", version=0, application=BASE_ID):
    content_type = {"base": 0x80, "update": 0x81, "dlc": 0x82}[kind]
    extended_size = 0x18 if kind == "update" else 0x10
    data = bytearray(0x20 + extended_size + 0x20)
    struct.pack_into("<QI", data, 0, title_id, version)
    data[0xC] = content_type
    struct.pack_into("<H", data, 0xE, extended_size)
    if kind != "base":
        struct.pack_into("<Q", data, 0x20, application)
    return bytes(data)


def _encrypt_xts_reference(data, key, *, nca2=False):
    """Independent OpenSSL implementation, never the production XTS helper."""
    encrypted = bytearray()
    for offset in range(0, len(data), 0x200):
        sector = 0 if nca2 and offset >= 0x400 else offset // 0x200
        encryptor = Cipher(algorithms.AES(key), modes.XTS(sector.to_bytes(16, "big"))).encryptor()
        encrypted.extend(encryptor.update(data[offset:offset + 0x200]) + encryptor.finalize())
    return bytes(encrypted)


def make_nca(title_id=BASE_ID, *, manifest=None, header_key=HEADER_KEY,
             content_key=CONTENT_KEY, area_key=AREA_KEY, generation=1,
             rights_id=None, nca2=False, compressed=False):
    header = bytearray(0xC00)
    header[0x200:0x204] = b"NCA2" if nca2 else b"NCA3"
    header[0x205] = 1 if manifest is not None else 0
    header[0x206] = min(generation, 2)
    header[0x220] = generation
    struct.pack_into("<Q", header, 0x210, title_id)
    if rights_id is not None:
        header[0x230:0x240] = rights_id
    fs = bytearray(0x200)
    struct.pack_into("<H", fs, 0, 2)
    fs[2:5] = bytes([1, 2, 3 if content_key is not None else 1])
    struct.pack_into("<II", fs, 0x28, 0x200, 2)
    struct.pack_into("<II", fs, 0x140, 0x11223344, 0x55667788)
    if manifest is not None:
        pfs = make_container([("Application.cnmt", manifest)])
        # Exercise nonzero PFS offset and partial (not block-aligned) reads.
        payload = bytes(0x30) + pfs
        struct.pack_into("<QQQQ", fs, 0x30, 0, 0x20, 0x30, len(pfs))
    else:
        payload = bytes(0x200)
        struct.pack_into("<QQQQ", fs, 0x30, 0, 0, 0, len(payload))
    payload += bytes((-len(payload)) % 0x200)
    original_size = 0x4000 + len(payload)
    struct.pack_into("<Q", header, 0x208, original_size)
    struct.pack_into("<II", header, 0x240, 0x20, original_size // 0x200)
    if content_key is not None:
        area_encryptor = Cipher(algorithms.AES(area_key), modes.ECB()).encryptor()
        header[0x320:0x330] = area_encryptor.update(content_key) + area_encryptor.finalize()
        iv = bytes(fs[0x140:0x148][::-1]) + (0x4000 // 16).to_bytes(8, "big")
        encryptor = Cipher(algorithms.AES(content_key), modes.CTR(iv)).encryptor()
        payload = encryptor.update(payload) + encryptor.finalize()
    header[0x400:0x600] = fs
    header[0x280:0x2A0] = hashlib.sha256(fs).digest()
    if header_key is not None:
        header = _encrypt_xts_reference(bytes(header), header_key, nca2=nca2)
    prefix = bytes(header) + bytes(0x4000 - len(header))
    if compressed:
        # The reader only inspects the preserved prefix/declared NCZ table;
        # this sentinel payload must never be sent to a decompressor.
        table = struct.pack("<QQQQ", 0x4000, len(payload), 3, 0) + CONTENT_KEY + bytes(16)
        return prefix + b"NCZSECTN" + struct.pack("<Q", 1) + table + b"compressed-payload-is-never-read"
    return prefix + payload


def write_package(tmp_path, entries, name="renamed.nsp", *, cart=False):
    path = tmp_path / name
    path.write_bytes(make_xci(entries) if cart else make_container(entries))
    return path


def write_keys(tmp_path, *, header=HEADER_KEY, area=AREA_KEY, title_kek=None):
    path = tmp_path / "synthetic.keys"
    rows = []
    if header is not None:
        rows.append("header_key = " + header.hex())
    if area is not None:
        rows.append("key_area_key_application_00 = " + area.hex())
    if title_kek is not None:
        rows.append("titlekek_00 = " + title_kek.hex())
    path.write_text("\n".join(rows))
    return path


@pytest.mark.parametrize("signature", [0x010000, 0x010001, 0x010002, 0x010003, 0x010004, 0x010005, 0x010006])
def test_ticket_signature_types_and_binary_id_ignore_all_filenames(tmp_path, signature):
    path = write_package(tmp_path, [("arbitrary.tik", make_ticket(signature_type=signature))], "misnamed [0100FFFF00000000].nsp")
    result = inspect_switch_file(path)
    assert (result.status, result.title_id, result.source) == ("identified", f"{BASE_ID:016X}", "ticket")
    assert result.version is None


@pytest.mark.parametrize("name,cart", [("game.nsp", False), ("game.NSZ", False), ("game.xci", True), ("game.XCZ", True)])
def test_all_four_container_variants_identify_embedded_ticket(tmp_path, name, cart):
    result = inspect_switch_file(write_package(tmp_path, [("not-an-id.tik", make_ticket())], name, cart=cart))
    assert result.status == "identified"
    assert result.base_title_id == f"{BASE_ID:016X}"


@pytest.mark.parametrize("delta,kind", [(0, "base"), (0x800, "update"), (0x1001, "dlc"), (0x1FFF, "dlc")])
def test_title_family_uses_0x2000_allocation(tmp_path, delta, kind):
    result = inspect_switch_file(write_package(tmp_path, [("content.tik", make_ticket(BASE_ID + delta))]))
    assert (result.base_title_id, result.kind) == (f"{BASE_ID:016X}", kind)


def test_unrelated_titles_and_multiple_addons_are_ambiguous(tmp_path):
    path = write_package(tmp_path, [("a.tik", make_ticket()), ("b.tik", make_ticket(OTHER_ID))])
    result = inspect_switch_file(path)
    assert result.status == "ambiguous" and result.title_id is None
    assert len(result.candidates) == 2
    path = write_package(tmp_path, [("a.tik", make_ticket(BASE_ID + 0x1001)), ("b.tik", make_ticket(BASE_ID + 0x1002))])
    assert inspect_switch_file(path).status == "ambiguous"


def test_base_with_bundled_update_and_dlc_selects_base(tmp_path):
    result = inspect_switch_file(write_package(tmp_path, [(f"{i}.tik", make_ticket(BASE_ID + delta))
                                                         for i, delta in enumerate((0x1001, 0x800, 0))]))
    assert result.title_id == f"{BASE_ID:016X}" and result.kind == "base"


def test_nca_content_filename_is_never_treated_as_title_id(tmp_path):
    path = write_package(tmp_path, [(f"{OTHER_ID:016X}0000000000000000.nca", make_nca())])
    assert inspect_switch_file(path).status == "needs_keys"
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.title_id == f"{BASE_ID:016X}" and result.source == "nca_header"


@pytest.mark.parametrize("nca2", [False, True])
@pytest.mark.parametrize("kind,delta,version", [("base", 0, 0), ("update", 0x800, 0x30000), ("dlc", 0x1001, 17)])
def test_keyed_cnmt_extracts_true_content_role_and_version(tmp_path, nca2, kind, delta, version):
    nca = make_nca(BASE_ID + delta, manifest=make_cnmt(BASE_ID + delta, kind=kind, version=version), nca2=nca2)
    result = inspect_switch_file(write_package(tmp_path, [("manifest.cnmt.nca", nca)]), keys_path=write_keys(tmp_path))
    assert (result.status, result.kind, result.version, result.source) == ("identified", kind, version, "cnmt")
    assert result.base_title_id == f"{BASE_ID:016X}"


def test_cnmt_update_overrides_program_headers_with_base_program_id(tmp_path):
    entries = [("program.nca", make_nca()), ("meta.cnmt.nca", make_nca(BASE_ID + 0x800,
               manifest=make_cnmt(BASE_ID + 0x800, kind="update", version=0x20000)))]
    result = inspect_switch_file(write_package(tmp_path, entries), keys_path=write_keys(tmp_path))
    assert (result.title_id, result.kind, result.version) == (f"{BASE_ID + 0x800:016X}", "update", 0x20000)


def test_header_only_key_does_not_invent_manifest_version(tmp_path):
    path = write_package(tmp_path, [("meta.nca", make_nca(manifest=make_cnmt(version=4)))])
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path, area=None))
    assert result.status == "identified" and result.source == "nca_header" and result.version is None
    assert result.complete is False
    assert any("key-generation" in detail for detail in result.details)


def test_wrong_keys_and_missing_keys_are_distinct_and_ticket_fallback_works(tmp_path):
    path = write_package(tmp_path, [("a.nca", make_nca())])
    keys = write_keys(tmp_path, header=bytes(range(1, 33)))
    assert inspect_switch_file(path).status == "needs_keys"
    assert inspect_switch_file(path, keys_path=keys).status == "keys_incompatible"
    path = write_package(tmp_path, [("a.nca", make_nca()), ("ticket.tik", make_ticket())])
    result = inspect_switch_file(path, keys_path=keys)
    assert result.status == "identified" and result.source == "ticket"
    assert result.complete is False
    assert any("does not open" in detail for detail in result.details)


def test_common_ticket_unlocks_rights_encrypted_manifest(tmp_path):
    rights = BASE_ID.to_bytes(8, "big") + bytes(7) + b"\x01"
    entries = [("meta.nca", make_nca(manifest=make_cnmt(version=8), rights_id=rights)),
               ("ticket.tik", make_ticket(title_key=CONTENT_KEY))]
    result = inspect_switch_file(write_package(tmp_path, entries), keys_path=write_keys(tmp_path, title_kek=TITLE_KEK))
    assert (result.source, result.version) == ("cnmt", 8)


def test_personalized_ticket_still_identifies_without_decrypting_title_key(tmp_path):
    path = write_package(tmp_path, [("ticket.tik", make_ticket(personalized=True))])
    assert inspect_switch_file(path).source == "ticket"


def test_nsz_ncz_preserves_header_and_never_decompresses_payload(tmp_path):
    path = write_package(tmp_path, [("compressed.ncz", make_nca(compressed=True))], "game.nsz")
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.status == "identified" and result.title_id == f"{BASE_ID:016X}"


def test_ordinary_nsz_can_read_uncompressed_meta_nca(tmp_path):
    path = write_package(tmp_path, [("program.ncz", make_nca(compressed=True)),
                                   ("meta.nca", make_nca(manifest=make_cnmt(version=6)))], "game.nsz")
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.source == "cnmt" and result.version == 6


def test_truncated_later_entry_discards_earlier_ticket_identity(tmp_path):
    path = write_package(tmp_path, [("valid.tik", make_ticket()), ("truncated.nca", b"NCA3")])
    result = inspect_switch_file(path)
    assert result.status == "invalid" and result.title_id is None and not result.candidates


def test_full_directory_validated_before_any_ticket_is_trusted(tmp_path):
    data = bytearray(make_container([("valid.tik", make_ticket()), ("out.nca", b"padding")]))
    struct.pack_into("<Q", data, 16 + 24, 2**64 - 1)
    path = tmp_path / "corrupt.nsp"
    path.write_bytes(data)
    result = inspect_switch_file(path)
    assert result.status == "invalid" and result.title_id is None


@pytest.mark.parametrize("mutation", ["overlap", "name_offset", "unterminated", "duplicate", "huge_count"])
def test_malformed_directory_fields_are_rejected(tmp_path, mutation):
    data = bytearray(make_container([("a.tik", make_ticket()), ("b.tik", make_ticket())]))
    if mutation == "overlap":
        struct.pack_into("<Q", data, 16 + 24, 0)
    elif mutation == "name_offset":
        struct.pack_into("<I", data, 16 + 16, 2**32 - 1)
    elif mutation == "unterminated":
        data[16 + 48:16 + 48 + 12] = b"abcdefghijkl"
    elif mutation == "duplicate":
        struct.pack_into("<I", data, 16 + 24 + 16, 0)
    else:
        struct.pack_into("<I", data, 4, MAX_ENTRIES + 1)
    path = tmp_path / "broken.nsp"
    path.write_bytes(data)
    result = inspect_switch_file(path)
    assert result.status == ("unavailable" if mutation == "huge_count" else "invalid")
    assert result.title_id is None


def test_unknown_ticket_signature_does_not_trust_partial_candidates(tmp_path):
    invalid = bytearray(make_ticket())
    invalid[:4] = b"BAD!"
    result = inspect_switch_file(write_package(tmp_path, [("a.tik", make_ticket()), ("b.tik", invalid)]))
    assert result.status == "unavailable" and result.title_id is None


def test_invalid_cnmt_parent_is_not_ignored(tmp_path):
    nca = make_nca(BASE_ID + 0x1001, manifest=make_cnmt(BASE_ID + 0x1001, kind="dlc", application=OTHER_ID))
    result = inspect_switch_file(write_package(tmp_path, [("meta.nca", nca)]), keys_path=write_keys(tmp_path))
    assert result.status in ("ambiguous", "invalid") and result.title_id is None


def test_cnmt_declared_patch_data_must_fit_package(tmp_path):
    manifest = bytearray(make_cnmt(BASE_ID + 0x800, kind="update"))
    struct.pack_into("<I", manifest, 0x2C, 2**32 - 1)
    path = write_package(tmp_path, [("meta.nca", make_nca(BASE_ID + 0x800, manifest=manifest))])
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.status == "invalid" and result.title_id is None


@pytest.mark.parametrize("title,kind", [(BASE_ID, "update"), (BASE_ID + 0x800, "base"), (BASE_ID, "dlc")])
def test_cnmt_type_must_agree_with_title_id(tmp_path, title, kind):
    path = write_package(tmp_path, [("meta.nca", make_nca(title, manifest=make_cnmt(title, kind=kind)))])
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.status == "invalid" and result.title_id is None


def test_plaintext_cnmt_manifest_without_keys(tmp_path):
    path = write_package(tmp_path, [("Application.cnmt", make_cnmt(version=7))])
    result = inspect_switch_file(path)
    assert (result.status, result.source, result.version, result.complete) == ("identified", "cnmt", 7, True)


def test_decrypted_nca_manifest_without_keys(tmp_path):
    path = write_package(tmp_path, [("meta.nca", make_nca(manifest=make_cnmt(version=9), header_key=None, content_key=None))])
    result = inspect_switch_file(path)
    assert result.source == "cnmt" and result.version == 9


def test_pre_release_nca_version_is_not_a_wrong_key_diagnostic(tmp_path):
    raw = bytearray(make_nca(header_key=None))
    raw[0x200:0x204] = b"NCA0"
    raw[:0xC00] = _encrypt_xts_reference(raw[:0xC00], HEADER_KEY)
    path = write_package(tmp_path, [("old.nca", raw)])
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path))
    assert result.status == "unavailable" and result.complete is False
    assert any("pre-release" in detail for detail in result.details)
    assert not any("does not open" in detail for detail in result.details)


def test_wrong_content_key_falls_back_to_valid_header_without_version(tmp_path):
    path = write_package(tmp_path, [("meta.nca", make_nca(manifest=make_cnmt()))])
    result = inspect_switch_file(path, keys_path=write_keys(tmp_path, area=bytes(range(1, 17))))
    assert result.status == "identified" and result.source == "nca_header" and result.version is None
    assert any("do not open" in detail for detail in result.details)


def test_missing_malformed_or_oversized_keys_never_leak_paths_or_contents(tmp_path):
    path = write_package(tmp_path, [("a.nca", make_nca())])
    keys = tmp_path / "highly-sensitive.keys"
    for content in ("header_key = SECRET_INVALID_BYTES", "header_key = " + "00" * 32 + "\nheader_key = " + "11" * 32, "x" * (256 * 1024 + 1)):
        keys.write_text(content)
        result = inspect_switch_file(path, keys_path=keys)
        assert result.status == "keys_incompatible"
        diagnostic = repr(result)
        assert str(keys) not in diagnostic and "SECRET_INVALID_BYTES" not in diagnostic
    keys.unlink()
    assert inspect_switch_file(path, keys_path=keys).status == "keys_incompatible"


def test_unrecognized_file_is_unsupported_not_a_fabricated_identity(tmp_path):
    path = tmp_path / f"[{BASE_ID:016X}].nsp"
    path.write_bytes(b"not a Switch package")
    result = inspect_switch_file(path)
    assert result.status == "unsupported" and result.title_id is None


def test_global_read_budget_returns_no_partial_identity(tmp_path, monkeypatch):
    import romarr.switch_metadata as module
    monkeypatch.setattr(module, "MAX_METADATA_BYTES", 32)
    result = inspect_switch_file(write_package(tmp_path, [("a.tik", make_ticket())]))
    assert result.status == "unavailable" and result.title_id is None


def test_huge_sparse_payload_is_not_read(tmp_path, monkeypatch):
    import romarr.switch_metadata as module
    path = write_package(tmp_path, [("a.tik", make_ticket()), ("game.bin", b"x")])
    original_size = path.stat().st_size
    with path.open("r+b") as stream:
        stream.truncate(8 * 1024**3)
        stream.seek(16 + 24 + 8)
        stream.write(struct.pack("<Q", 8 * 1024**3 - original_size + 1))
    consumed = []
    original = module._FileView.read
    def monitored(self, offset, count):
        consumed.append(count)
        return original(self, offset, count)
    monkeypatch.setattr(module._FileView, "read", monitored)
    assert inspect_switch_file(path).status == "identified"
    assert sum(consumed) < 4096


def test_xts_known_answer_from_independent_openssl():
    # Deterministic two-sector vector exercises nonzero sector numbers and all
    # 32 tweak multiplications per sector. Expected digest is pinned below.
    plaintext = bytes(range(256)) * 4
    encrypted = bytearray()
    for index in range(2):
        enc = Cipher(algorithms.AES(HEADER_KEY), modes.XTS((index + 7).to_bytes(16, "big"))).encryptor()
        encrypted.extend(enc.update(plaintext[index * 0x200:(index + 1) * 0x200]) + enc.finalize())
    assert hashlib.sha256(encrypted).hexdigest() == "fdb44ee08e949e2454d8f0bb9536cbb9d6f05e35fea16d3a408236c100b09360"
    assert _decrypt_xts(bytes(encrypted), HEADER_KEY, first_sector=7) == plaintext


def test_ctr_known_answer_nist_sp800_38a_and_unaligned_reads(tmp_path):
    # NIST SP 800-38A F.5.1 AES-128 CTR first two blocks. Offset is an integer
    # NCA byte position; no file of that size is created.
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    initial = bytes.fromhex("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff")
    encrypted = bytes.fromhex("874d6191b620e3261bef6864990db6ce9806f66b7970fdff8617187bb9fffdff")
    plain = bytes.fromhex("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51")
    path = tmp_path / "nist.bin"
    path.write_bytes(encrypted)
    with path.open("rb") as stream:
        view = _CtrView(_FileView(stream, len(encrypted)), key, initial[:8], int.from_bytes(initial[8:], "big") * 16)
        assert view.read(0, 32) == plain
        assert view.read(3, 25) == plain[3:28]
