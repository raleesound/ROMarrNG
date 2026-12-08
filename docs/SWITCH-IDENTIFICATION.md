# Identify Switch games from their files

Local folder-library scans, Manual Import, Organize and the import pipeline inspect embedded metadata in
`.nsp`, `.nsz`, `.xci` and `.xcz` packages. A file does not need a descriptive
filename or a `[title ID]` tag for this identification to work.

## What can be read

| Evidence | Keys | Result |
|---|---|---|
| Embedded ticket | None | A content title ID and its application family. Not every dump includes a ticket. |
| NCA header | Header key | The embedded program ID, including the unchanged header of an NCZ member. |
| CNMT content manifest | Matching header and content keys | Content title ID, base/update/DLC type, application relationship and installed package version. |
| Outer filename | None | Existing filename-ID or name matching remains a fallback when readable embedded metadata is unavailable. |

For XCI/XCZ, a ticket can describe an update bundled with the cartridge. In that
case the UI reports an **Embedded game family**, retains the ticket's raw ID in
the scan evidence, and does not classify the entire cartridge as an update.

Names and publishers still come from TitleDB. Set `TITLED_NAMES=1` to load its
regional names; `TITLED_REGION` selects the region, with `US.en` as the default.
An embedded ID remains visible even when TitleDB has no matching entry.

## Optional keys

Ticket identification is enabled without configuration. To read encrypted
headers and manifests, make your own `prod.keys` readable by the ROMarrNG
process and set:

```dotenv
SWITCH_KEYS_PATH=/run/secrets/switch-prod.keys
```

For Docker Compose, add a read-only file mount and the matching container path
to your existing service:

```yaml
services:
  romarrng:
    environment:
      SWITCH_KEYS_PATH: /run/secrets/switch-prod.keys
      TITLED_NAMES: "1"
    volumes:
      - ./switch-prod.keys:/run/secrets/switch-prod.keys:ro
```

Restart the service after changing its environment. The file is read locally;
its contents are not stored in the catalogue, returned by APIs, or sent to
TitleDB. No keys are bundled or downloaded.

The reader accepts the derived `header_key`,
`key_area_key_application_XX`, `key_area_key_ocean_XX`,
`key_area_key_system_XX` and `titlekek_XX` entries, with NSTool's equivalent
`nca_` and `ticket_commonkey_XX` aliases. It does not derive these keys from
master keys or process personalised ticket title keys. A header key alone can
identify an NCA; a CNMT encrypted with a newer key generation can still need
additional keys. Missing package versions remain unknown.

## Scan results and conflicts

Manual Import and local game details show whether an ID came from the file or
its filename. Folder scans use a matching TitleDB name when available and keep
the original name when the identification needs review. Refresh the library to
populate this evidence for previously scanned files. Organize
retains the ID, game family, evidence source and available package version.
Embedded metadata takes priority when a filename disagrees, and the disagreement
is shown for review. Packages containing different game identities, contradictory
manifests or malformed metadata are not silently resolved to the first match.

Update/DLC subfolder routing remains controlled by the existing
`switch_auto_route` setting. A ticket-only package needs corroborating
filename evidence for routing. Cartridge-family inferences, conflicts and
ambiguous packages do not gain automatic routing or rename approval.

An ID match is an identity claim, not proof that a complete ROM is intact.
The DAT verdict and checksum-verification requirements remain independent.
Catalogued latest versions are also separate from the version read from the
file's CNMT; a filename `[v...]` version is identified as filename evidence.

## Bounded inspection

The reader seeks to container tables, tickets, headers and small manifests. It
does not decompress the game or load an entire ROM into memory. NSZ/XCZ retain
these container structures and the original NCA header prefix. A compressed
Meta NCA can be identified by its header, but its compressed CNMT is not expanded.

Counts, offsets, overlapping entries, metadata read budgets and file changes
during inspection are checked. Importing a Switch file inside ZIP/7z/RAR uses
the importer's existing bounded extraction and temporary staging; metadata is
inspected before publication. Scanning an outer archive still follows the
existing archive-scanning rules rather than treating it as an NSP container.

## Implementation references

This is an independent reader using the existing PyCryptodome dependency.
The format and cryptographic layout references are
[Switchbrew's ticket format](https://switchbrew.org/wiki/Ticket),
[NCA format](https://switchbrew.org/wiki/NCA),
[CNMT format](https://switchbrew.org/wiki/CNMT),
[@SciresM's hactool](https://github.com/SciresM/hactool), and
[@nicoboss's NSZ format specification](https://github.com/nicoboss/nsz/blob/master/docs/formats.md).
[RomM's argosy-sigil Switch documentation](https://github.com/rommapp/argosy-sigil/blob/main/docs/platforms/switch.md)
also informed the distinction between ticket-based identification and keyed
manifest identification. These are format and design references; their source
files are not bundled in ROMarrNG.
