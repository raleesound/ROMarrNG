"""Bounded identification of Switch packages from their embedded metadata.

This reader never extracts game data, decompresses NCZ streams, invokes a tool,
or downloads keys. Ticket rights IDs are readable without keys. An explicitly
supplied prod.keys can unlock NCA headers and the small CNMT manifest.

Format references (independent implementation):
https://switchbrew.org/wiki/Ticket
https://switchbrew.org/wiki/NCA
https://switchbrew.org/wiki/CNMT
https://github.com/SciresM/hactool/blob/master/aes.c
https://github.com/SciresM/hactool/blob/master/nca.c
https://github.com/nicoboss/nsz/blob/master/docs/formats.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
import re
import stat
import struct
from typing import BinaryIO


MAX_METADATA_BYTES = 16 * 1024 * 1024
MAX_TABLE_BYTES = 1024 * 1024
MAX_ENTRIES = 4096
MAX_KEY_BYTES = 256 * 1024
MAX_READS = 32768


@dataclass(frozen=True)
class SwitchTitleMetadata:
    title_id: str
    base_title_id: str
    kind: str
    version: int | None = None
    source: str = "ticket"


@dataclass(frozen=True)
class SwitchMetadata:
    status: str
    title_id: str | None = None
    base_title_id: str | None = None
    kind: str | None = None
    version: int | None = None
    source: str | None = None
    candidates: tuple[SwitchTitleMetadata, ...] = ()
    details: tuple[str, ...] = ()
    complete: bool = True


class _Invalid(Exception):
    """Malformed or truncated declared structure; never fall back to partial IDs."""


class _NeedsKeys(Exception):
    pass


class _Unsupported(Exception):
    pass


def _bounds(size: int, offset: int, count: int) -> None:
    if offset < 0 or count < 0 or offset > size or count > size - offset:
        raise _Invalid("Metadata points outside its containing file.")


class _View:
    size: int

    def read(self, offset: int, count: int) -> bytes:
        raise NotImplementedError

    def sub(self, offset: int, count: int) -> _View:
        _bounds(self.size, offset, count)
        return _Slice(self, offset, count)


class _FileView(_View):
    def __init__(self, stream: BinaryIO, size: int):
        self.stream = stream
        self.size = size
        self.remaining = MAX_METADATA_BYTES
        self.reads = 0

    def read(self, offset: int, count: int) -> bytes:
        _bounds(self.size, offset, count)
        self.reads += 1
        if count > self.remaining or self.reads > MAX_READS:
            raise _Unsupported("Package metadata exceeds the bounded inspection limit.")
        self.remaining -= count
        self.stream.seek(offset)
        data = self.stream.read(count)
        if len(data) != count:
            raise _Invalid("The package was truncated while reading metadata.")
        return data


class _Slice(_View):
    def __init__(self, parent: _View, offset: int, size: int):
        self.parent, self.offset, self.size = parent, offset, size

    def read(self, offset: int, count: int) -> bytes:
        _bounds(self.size, offset, count)
        return self.parent.read(self.offset + offset, count)


class _CtrView(_View):
    def __init__(self, parent: _View, key: bytes, upper_iv: bytes, nca_offset: int):
        self.parent, self.size = parent, parent.size
        self.key, self.upper_iv, self.nca_offset = key, upper_iv, nca_offset

    def read(self, offset: int, count: int) -> bytes:
        from Cryptodome.Cipher import AES

        _bounds(self.size, offset, count)
        skip = (self.nca_offset + offset) % 16
        raw = self.parent.read(offset - skip, count + skip)
        cipher = AES.new(self.key, AES.MODE_CTR, nonce=self.upper_iv,
                         initial_value=(self.nca_offset + offset) // 16)
        return cipher.decrypt(raw)[skip:]


@dataclass(frozen=True)
class _Entry:
    name: str
    view: _View


def _directory(view: _View, magic: bytes) -> list[_Entry]:
    header = view.read(0, 16)
    if header[:4] != magic:
        raise _Invalid("The package directory has an invalid signature.")
    count, strings_size = struct.unpack_from("<II", header, 4)
    entry_size = 24 if magic == b"PFS0" else 64
    table_size = count * entry_size
    if count > MAX_ENTRIES or table_size + strings_size > MAX_TABLE_BYTES:
        raise _Unsupported("The package directory exceeds the inspection limit.")
    data_start = 16 + table_size + strings_size
    _bounds(view.size, 0, data_start)
    table = view.read(16, table_size + strings_size)
    strings = table[table_size:]
    entries, intervals, names = [], [], set()
    for index in range(count):
        pos = index * entry_size
        offset, size, name_offset = struct.unpack_from("<QQI", table, pos)
        if name_offset >= strings_size:
            raise _Invalid("A package entry has an invalid name offset.")
        end = strings.find(b"\0", name_offset, min(strings_size, name_offset + 1025))
        if end < 0 or end == name_offset:
            raise _Invalid("A package entry has an invalid name.")
        try:
            name = strings[name_offset:end].decode("utf-8")
        except UnicodeDecodeError:
            raise _Invalid("A package entry has an invalid name.") from None
        if name.casefold() in names or "/" in name or "\\" in name:
            raise _Invalid("The package contains duplicate or non-flat entry names.")
        names.add(name.casefold())
        _bounds(view.size, data_start + offset, size)
        if magic == b"HFS0" and struct.unpack_from("<I", table, pos + 20)[0] > size:
            raise _Invalid("A package entry has an invalid hashed region.")
        entries.append(_Entry(name, view.sub(data_start + offset, size)))
        if size:
            intervals.append((offset, offset + size))
    intervals.sort()
    if any(right[0] < left[1] for left, right in zip(intervals, intervals[1:])):
        raise _Invalid("Package entries overlap.")
    return entries


def _identity(value: int, *, source: str, version: int | None = None,
              kind: str | None = None, application: int | None = None) -> SwitchTitleMetadata | None:
    # Application title IDs occupy the 0100 namespace. System IDs below 0x10000
    # are not user games. An application's allocation spans 0x2000 IDs.
    if value >> 48 != 0x0100 or value < 0x0100000000010000:
        return None
    low = value & 0x1FFF
    inferred = "base" if low == 0 else "update" if low == 0x800 else "dlc" if low >= 0x1001 else "unknown"
    base = value & ~0x1FFF
    if application is not None:
        if application >> 48 != 0x0100 or application & 0x1FFF or application < 0x0100000000010000:
            raise _Invalid("The content manifest has an invalid application ID.")
        if application != base:
            raise _Invalid("The content manifest names a different application family.")
        base = application
    if kind in ("base", "update", "dlc") and kind != inferred:
        raise _Invalid("The content manifest type disagrees with its title ID.")
    return SwitchTitleMetadata(f"{value:016X}", f"{base:016X}", kind or inferred, version, source)


def _read_keys(path: os.PathLike | str | None) -> tuple[dict[str, bytes], list[str]]:
    if path is None or str(path) == "":
        return {}, []
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_KEY_BYTES:
                return {}, ["The supplied keys file is not a bounded regular file."]
            raw = stream.read(MAX_KEY_BYTES + 1)
        if len(raw) > MAX_KEY_BYTES:
            return {}, ["The supplied keys file exceeds the inspection limit."]
        lines = raw.decode("utf-8-sig").splitlines()
        if len(lines) > 4096:
            return {}, ["The supplied keys file exceeds the inspection limit."]
    except (OSError, ValueError, UnicodeError):
        return {}, ["The supplied keys file could not be read."]
    keys: dict[str, bytes] = {}
    invalid = False
    for line in lines:
        line = line.split("#", 1)[0].split(";", 1)[0].strip()
        if not line:
            continue
        if "=" not in line:
            invalid = True
            continue
        name, value = (part.strip().lower() for part in line.split("=", 1))
        # Ignore unrelated prod.keys material, including RSA/private console keys.
        if not re.fullmatch(r"(?:nca_)?header_key|(?:nca_)?key_area_key_(?:application|ocean|system)_[0-9a-f]{2}|(?:titlekek|ticket_commonkey)_[0-9a-f]{2}", name):
            continue
        length = 64 if name in ("header_key", "nca_header_key") else 32
        if len(value) != length or re.fullmatch(r"[0-9a-f]+", value) is None:
            invalid = True
            continue
        canonical = name.removeprefix("nca_").replace("ticket_commonkey_", "titlekek_")
        parsed = bytes.fromhex(value)
        if canonical in keys and keys[canonical] != parsed:
            return {}, ["The supplied keys file has conflicting key definitions."]
        keys[canonical] = parsed
    return keys, ["Some supplied key definitions are invalid."] if invalid else []


@dataclass
class _State:
    keys: dict[str, bytes] = field(repr=False)
    supplied_keys: bool
    candidates: list[SwitchTitleMetadata] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    title_keys: dict[bytes, bytes] = field(default_factory=dict, repr=False)
    encrypted: bool = False
    incompatible: bool = False
    unsupported: bool = False
    incomplete: bool = False
    complete: bool = True

    def note(self, text: str) -> None:
        if text not in self.details:
            self.details.append(text)


def _ticket(view: _View, state: _State) -> None:
    # Signature type controls the body offset; it is not always 0x140.
    signature = int.from_bytes(view.read(0, 4), "little")
    body_offset = {0x010000: 0x240, 0x010001: 0x140, 0x010002: 0x80,
                   0x010003: 0x240, 0x010004: 0x140, 0x010005: 0x80,
                   0x010006: 0x40}.get(signature)
    if body_offset is None:
        state.note("A ticket has an unsupported signature type.")
        state.unsupported = True
        state.incomplete = True
        state.complete = False
        return
    _bounds(view.size, body_offset, 0x2C0)
    body = view.read(body_offset, 0x170)
    rights = body[0x160:0x170]
    if not any(body[:0x40]) or body[0x140] != 2 or not any(rights):
        raise _Invalid("A ticket has invalid metadata.")
    candidate = _identity(int.from_bytes(rights[:8], "big"), source="ticket")
    if candidate is not None:
        state.candidates.append(candidate)
    # Only a common ticket can be decrypted with titlekek. Personalized tickets
    # need a console-specific RSA operation, which this metadata reader avoids.
    revision = max(0, body[0x145] - 1)
    kek = state.keys.get(f"titlekek_{revision:02x}")
    if body[0x141] == 0 and kek is not None:
        from Cryptodome.Cipher import AES
        state.title_keys[rights] = AES.new(kek, AES.MODE_ECB).decrypt(body[0x40:0x50])


def _decrypt_xts(data: bytes, key: bytes, first_sector: int = 0) -> bytes:
    """Decrypt whole 0x200-byte Nintendo XTS sectors (no ciphertext stealing)."""
    from Cryptodome.Cipher import AES

    if len(key) != 32 or len(data) % 0x200:
        raise ValueError("Invalid XTS input length")
    data_cipher = AES.new(key[:16], AES.MODE_ECB)
    tweak_cipher = AES.new(key[16:], AES.MODE_ECB)
    result = bytearray(len(data))
    for sector_start in range(0, len(data), 0x200):
        number = first_sector + sector_start // 0x200
        tweak = int.from_bytes(tweak_cipher.encrypt(number.to_bytes(16, "big")), "little")
        for position in range(sector_start, sector_start + 0x200, 16):
            value = int.from_bytes(data[position:position + 16], "little") ^ tweak
            plain = int.from_bytes(data_cipher.decrypt(value.to_bytes(16, "little")), "little") ^ tweak
            result[position:position + 16] = plain.to_bytes(16, "little")
            overflow = tweak >> 127
            tweak = ((tweak << 1) & ((1 << 128) - 1)) ^ (0x87 if overflow else 0)
    return bytes(result)


def _cnmt(view: _View) -> SwitchTitleMetadata | None:
    header = view.read(0, 0x20)
    title_id, version = struct.unpack_from("<QI", header)
    content_type = header[0xC]
    ext_size, contents, metas = struct.unpack_from("<HHH", header, 0xE)
    if ext_size > 4096 or contents > MAX_ENTRIES or metas > MAX_ENTRIES:
        raise _Invalid("The content manifest has invalid entry counts.")
    _bounds(view.size, 0, 0x20 + ext_size + contents * 0x38 + metas * 0x10 + 0x20)
    kinds = {0x80: "base", 0x81: "update", 0x82: "dlc"}
    if content_type not in kinds:
        return None
    required = 0x18 if content_type == 0x81 else 0x10
    if ext_size < required:
        raise _Invalid("The content manifest is missing its extended header.")
    application = None
    if content_type in (0x81, 0x82):
        application = struct.unpack("<Q", view.read(0x20, 8))[0]
    if content_type == 0x81:
        extended_data = struct.unpack("<I", view.read(0x2C, 4))[0]
        _bounds(view.size, 0, 0x20 + ext_size + contents * 0x38 + metas * 0x10 + extended_data + 0x20)
    return _identity(title_id, source="cnmt", version=version,
                     kind=kinds[content_type], application=application)


def _section_key(header: bytes, state: _State) -> bytes:
    from Cryptodome.Cipher import AES

    rights = header[0x230:0x240]
    if any(rights):
        key = state.title_keys.get(rights)
        if key is None:
            raise _NeedsKeys("The content manifest needs its matching title key.")
        return key
    generation = max(header[0x206], header[0x220])
    revision = max(0, generation - 1)
    index = header[0x207]
    if index > 2:
        raise _Invalid("The NCA has an invalid key-area category.")
    name = ("application", "ocean", "system")[index]
    kek = state.keys.get(f"key_area_key_{name}_{revision:02x}")
    if kek is None:
        raise _NeedsKeys("The content manifest needs the matching key-generation keys.")
    return AES.new(kek, AES.MODE_ECB).decrypt(header[0x320:0x330])


def _meta_manifest(view: _View, header: bytes, state: _State) -> list[SwitchTitleMetadata]:
    found: list[SwitchTitleMetadata] = []
    for index in range(4):
        start, end = struct.unpack_from("<II", header, 0x240 + 16 * index)
        if start == end == 0:
            continue
        section = view.sub(start * 0x200, (end - start) * 0x200)
        fs = header[0x400 + index * 0x200:0x600 + index * 0x200]
        expected_hash = header[0x280 + index * 32:0x2A0 + index * 32]
        if hashlib.sha256(fs).digest() != expected_hash:
            raise _Invalid("An NCA filesystem header failed its hash check.")
        if fs[2] != 1 or fs[3] not in (2, 5):
            state.note("The content manifest uses an unsupported filesystem layout.")
            state.unsupported = True
            state.complete = False
            continue
        layers = struct.unpack_from("<I", fs, 0x2C)[0]
        if layers < 1 or layers > 5:
            raise _Invalid("The NCA has an invalid hash-layer count.")
        regions = [struct.unpack_from("<QQ", fs, 0x30 + i * 16) for i in range(layers)]
        for offset, size in regions:
            _bounds(section.size, offset, size)
        pfs_offset, pfs_size = regions[-1]
        if pfs_size < 16:
            raise _Invalid("The content manifest filesystem is truncated.")
        crypt = fs[4]
        if crypt in (3, 5):
            section = _CtrView(section, _section_key(header, state), fs[0x140:0x148][::-1], start * 0x200)
        elif crypt != 1:
            state.note("The content manifest uses an unsupported encryption layout.")
            state.unsupported = True
            state.complete = False
            continue
        pfs = section.sub(pfs_offset, pfs_size)
        if pfs.read(0, 4) != b"PFS0":
            if crypt in (3, 5):
                raise _NeedsKeys("The supplied content keys do not open the manifest.")
            raise _Invalid("The content manifest filesystem has an invalid signature.")
        for entry in _directory(pfs, b"PFS0"):
            if entry.name.lower().endswith(".cnmt"):
                candidate = _cnmt(entry.view)
                if candidate is not None:
                    found.append(candidate)
    if not found:
        state.complete = False
        state.note("No supported application manifest was readable in a Meta NCA.")
    return found


def _nca(entry: _Entry, state: _State) -> None:
    view = entry.view
    compressed = entry.name.lower().endswith(".ncz")
    # The NCZ prefix is verbatim NCA bytes, not a zstd stream.
    if compressed:
        _bounds(view.size, 0, 0x4010)
        ncz = view.read(0x4000, 16)
        sections = struct.unpack_from("<Q", ncz, 8)[0]
        if ncz[:8] != b"NCZSECTN" or not 1 <= sections <= 64:
            raise _Invalid("The compressed NCA has an invalid section table.")
        _bounds(view.size, 0x4010, sections * 0x40 + 1)
    raw = view.read(0, 0xC00)
    if raw[0x200:0x204] in (b"NCA0", b"NCA1"):
        state.note("An NCA uses an unsupported pre-release archive version.")
        state.unsupported = True
        state.complete = False
        return
    if raw[0x200:0x204] in (b"NCA3", b"NCA2"):
        header = raw
    else:
        state.encrypted = True
        key = state.keys.get("header_key")
        if key is None:
            state.note("Encrypted NCA headers need a user-supplied header key.")
            if state.supplied_keys:
                state.incompatible = True
            state.complete = False
            return
        header = _decrypt_xts(raw, key)
        if header[0x200:0x204] == b"NCA2":
            header = header[:0x400] + b"".join(
                _decrypt_xts(raw[pos:pos + 0x200], key) for pos in range(0x400, 0xC00, 0x200))
        if header[0x200:0x204] in (b"NCA0", b"NCA1"):
            state.note("An NCA uses an unsupported pre-release archive version.")
            state.unsupported = True
            state.complete = False
            return
        if header[0x200:0x204] not in (b"NCA3", b"NCA2"):
            state.incompatible = True
            state.note("The supplied header key does not open an NCA header.")
            state.complete = False
            return
    original_size = struct.unpack_from("<Q", header, 0x208)[0]
    if (original_size < 0xC00 or (not compressed and original_size > view.size)
            or header[0x205] > 5 or header[0x207] > 2):
        raise _Invalid("The NCA header has invalid size or content-type fields.")
    ranges = []
    for index in range(4):
        start, end = struct.unpack_from("<II", header, 0x240 + 16 * index)
        if start == end == 0:
            continue
        if start < 6 or end <= start:
            raise _Invalid("The NCA has invalid section offsets.")
        _bounds(original_size, start * 0x200, (end - start) * 0x200)
        ranges.append((start, end))
    ranges.sort()
    if any(b[0] < a[1] for a, b in zip(ranges, ranges[1:])):
        raise _Invalid("NCA sections overlap.")
    title_id = struct.unpack_from("<Q", header, 0x210)[0]
    candidate = _identity(title_id, source="nca_header")
    # Data archives can have a sentinel/shared ProgramId. Only meaningful
    # application IDs become evidence; a filename never supplies one.
    if candidate is not None:
        state.candidates.append(candidate)
    if header[0x205] == 1:
        if compressed:
            state.note("A compressed Meta NCA was identified from its header; its manifest was not decompressed.")
            state.complete = False
            return
        try:
            manifests = _meta_manifest(view, header, state)
        except _NeedsKeys as error:
            state.note(str(error))
            state.incompatible = state.supplied_keys
            state.complete = False
            return
        state.candidates.extend(manifests)


def _resolve(state: _State) -> SwitchMetadata:
    # Preserve contradictory manifests instead of letting the last file win.
    evidence: dict[str, SwitchTitleMetadata] = {}
    rank = {"ticket": 0, "nca_header": 1, "cnmt": 2}
    conflicting = False
    for item in state.candidates:
        previous = evidence.get(item.title_id)
        if previous is not None:
            if previous.base_title_id != item.base_title_id:
                conflicting = True
            if previous.source == item.source == "cnmt" and (previous.kind, previous.version) != (item.kind, item.version):
                conflicting = True
            if rank[previous.source] > rank[item.source]:
                continue
        evidence[item.title_id] = item
    candidates = tuple(sorted(evidence.values(), key=lambda item: item.title_id))
    if state.incomplete:
        return SwitchMetadata("unavailable", candidates=candidates, details=tuple(state.details), complete=False)
    families = {item.base_title_id for item in candidates}
    if conflicting or len(families) > 1:
        return SwitchMetadata("ambiguous", candidates=candidates,
                              details=tuple(state.details + ["The package contains conflicting or multiple game identities."]), complete=state.complete)
    if candidates:
        # Program NCAs in an update can carry the base application's ProgramId.
        # Only CNMT records establish which content packages are actually here.
        primary = tuple(item for item in candidates if item.source == "cnmt") or candidates
        ordered = sorted(primary, key=lambda item: (
            {"base": 0, "update": 1, "dlc": 2, "unknown": 3}[item.kind],
            -(item.version if item.version is not None else -1), item.title_id))
        selected = ordered[0]
        if len(ordered) > 1 and selected.kind in ("dlc", "unknown"):
            return SwitchMetadata("ambiguous", candidates=candidates,
                                  details=tuple(state.details + ["The package contains multiple add-ons without a single primary title."]), complete=state.complete)
        return SwitchMetadata("identified", selected.title_id, selected.base_title_id,
                              selected.kind, selected.version, selected.source, candidates, tuple(state.details), state.complete)
    status = "keys_incompatible" if state.incompatible else "unavailable" if state.unsupported else "needs_keys" if state.encrypted else "unsupported"
    return SwitchMetadata(status, details=tuple(state.details or ["No readable game identity was found in the package metadata."]), complete=False)


def inspect_switch_file(path: os.PathLike | str, *, keys_path: os.PathLike | str | None = None) -> SwitchMetadata:
    """Read embedded metadata from a local NSP/NSZ/XCI/XCZ, with bounded I/O.

    Status ``identified`` describes the selected embedded identity, not a verified
    title-database match or ROM integrity/authenticity check. Missing versions
    remain None. ``complete`` is False when some embedded identities or manifests
    could not be inspected; the selected identity can still be useful for lookup.
    ``ambiguous``/``invalid`` deliberately select no title. No returned diagnostic
    contains file paths, key values, ticket/account information, or exceptions.
    """
    keys, details = _read_keys(keys_path)
    state = _State(keys, bool(keys_path), details=details)
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                return SwitchMetadata("unavailable", details=("The package is not a regular file.",), complete=False)
            view = _FileView(stream, before.st_size)
            if view.size < 4:
                return SwitchMetadata("unsupported", details=("No supported Switch container signature was found.",), complete=False)
            if view.read(0, 4) == b"PFS0":
                entries = _directory(view, b"PFS0")
                is_cart = False
            elif view.size >= 0x104 and view.read(0x100, 4) == b"HEAD":
                header = view.read(0, 0x200)
                root_offset = struct.unpack_from("<Q", header, 0x130)[0]
                if root_offset < 0x200:
                    raise _Invalid("The cartridge has an invalid root-directory offset.")
                _bounds(view.size, root_offset, 16)
                root = _directory(view.sub(root_offset, view.size - root_offset), b"HFS0")
                secure = [entry for entry in root if entry.name.lower() == "secure"]
                if len(secure) != 1:
                    raise _Invalid("The cartridge has no unique secure partition.")
                entries = _directory(secure[0].view, b"HFS0")
                is_cart = True
            else:
                return SwitchMetadata("unsupported", details=("No supported Switch container signature was found.",), complete=False)
            # Parse all directories before trusting any candidate. All tickets
            # precede NCAs so matching common-ticket keys are available.
            for entry in entries:
                if entry.name.lower().endswith(".tik"):
                    _ticket(entry.view, state)
            for entry in entries:
                if entry.name.lower().endswith((".nca", ".ncz")):
                    _nca(entry, state)
                elif entry.name.lower().endswith(".cnmt"):
                    candidate = _cnmt(entry.view)
                    if candidate is not None:
                        state.candidates.append(candidate)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                return SwitchMetadata("unavailable", details=("The package changed during metadata inspection.",), complete=False)
            if is_cart and state.candidates and all(item.source == "ticket" for item in state.candidates):
                state.note("Cartridge ticket IDs can describe a bundled update; the application family is retained separately.")
            return _resolve(state)
    except _Invalid as error:
        return SwitchMetadata("invalid", details=(str(error),), complete=False)
    except _Unsupported as error:
        return SwitchMetadata("unavailable", details=(str(error),), complete=False)
    except ImportError:
        return SwitchMetadata("unavailable", details=("The cryptography dependency is unavailable.",), complete=False)
    except (OSError, ValueError, TypeError, OverflowError, struct.error):
        return SwitchMetadata("unavailable", details=("The package metadata could not be read.",), complete=False)
