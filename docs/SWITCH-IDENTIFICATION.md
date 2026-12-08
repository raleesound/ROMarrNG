# Identify Nintendo Switch games from their files

ROMarrNG can read a Nintendo Switch title ID from inside an `.nsp`, `.nsz`,
`.xci` or `.xcz` file, even when its filename contains no game name or title ID.
This is used by local folder-library scans, Manual Import, Identify & Organize,
and the download import pipeline.

**Keys are optional.** Without keys, embedded tickets can identify a game or
its application family. Supplying your own compatible keys also enables
encrypted NCA headers and supported CNMT content manifests. The metadata
actually present in each file determines how much can be read.

- [Coverage with and without keys](#coverage-with-and-without-keys)
- [Start without keys](#start-without-keys)
- [Configure optional keys](#configure-optional-keys)
- [Understand identification results](#understand-identification-results)
- [Routing and renaming](#routing-and-renaming)
- [Troubleshooting](#troubleshooting)
- [Format limits and validation](#format-limits-and-validation)

## Coverage with and without keys

| Package | Without keys | With compatible keys |
|---|---|---|
| NSP | Read a title ID from an embedded ticket, when present. | Also inspect encrypted NCA headers and supported CNMT manifests. |
| NSZ | Same ticket support as NSP. | Inspect preserved NCA/NCZ headers; read CNMT when its Meta NCA is uncompressed and supported. |
| XCI | A usable ticket in the secure partition can identify the game family; this depends on a ticket being present. | Inspect NCA headers and supported CNMT manifests in the secure partition. |
| XCZ | Same ticket support and game-family qualification as XCI. | Inspect preserved headers in the secure partition; read CNMT when its Meta NCA is uncompressed and supported. |

Already decrypted NCA2/NCA3 headers, unencrypted manifests with readable NCA
headers, and plaintext CNMT members inside a supported package can also be
read without keys. These are additional cases; there is no requirement to
decrypt or convert your library first.

| Evidence | What it provides |
|---|---|
| Ticket contents | A content title ID and its application family. The ID comes from ticket bytes, not the ticket's filename. |
| NCA header | The embedded program ID and its application family. A header alone does not supply the package version. |
| CNMT content manifest | Content title ID, base/update/DLC type, application relationship and the file's package version. |
| Outer filename | A fallback title ID or name match, and an explicitly labelled filename version when present. |

For XCI/XCZ, a ticket may describe an update bundled with the cartridge.
Ticket-only cartridge results therefore show **Embedded game family**, retain
the raw ticket ID in the evidence, and leave the cartridge's content type and
version unknown. They do not classify the whole cartridge as an update.

Identification does not prove that all game data is intact. TitleDB membership,
embedded identity and DAT/checksum verification are separate results.

## Start without keys

1. Add or use a local folder library, with its Switch folder mapped to Nintendo
   Switch under **Settings → Media Management**. ROMarrNG must be able to read
   the package through its configured library or download path.
2. Open **System → Manual Import**, enter the folder path and select **Scan**;
   or use **Library → Identify & Organize**, choose Nintendo Switch and select
   **Scan library**. The latter also needs a shared metadata root; see the
   [organization guide](features/shared-library-identification.md).
3. Inspect the results or open a local game's details. **Embedded title ID**
   means the ID came from file contents. **Filename title ID** means the
   filename fallback was used. **Review identification** marks a conflict or
   another condition needing review.

No key setting is needed for ticket inspection. For example, an anonymous
`download.nsp` containing a supported ticket can be identified without keys.
If the file has neither a usable ticket nor other readable embedded metadata,
an existing title-ID tag in its filename can still supply a fallback.

Ordinary folder-library scans also collect this evidence. For an existing
inventory or after changing keys, see [refreshing scan evidence](#refreshing-scan-evidence).

### Optional game names from TitleDB

The embedded ID is separate from the human-readable game name. Names and
publishers come from TitleDB; the reader does not extract them from the game's
control data. To load the regional names catalogue, set:

```dotenv
TITLED_NAMES=1
TITLED_REGION=US.en
```

Names are opt-in; `US.en` is the default region. Loading names adds a large
regional catalogue and increases memory use. The smaller ID/version catalogue
is used without this option. If TitleDB is unavailable or a new ID is not yet
listed, a readable embedded ID remains visible even when no name can be found.

Folder scans use a matching TitleDB name for display when the identity is
usable and needs no review. Otherwise, they retain the filename-derived name
and show the identification evidence separately. Display-name changes do not
rename files on disk.

## Configure optional keys

Set `SWITCH_KEYS_PATH` to a local keys file readable by the ROMarrNG process.
The filename can be `prod.keys`, `switch-prod.keys`, or another name; its
contents and the configured path determine whether it works.

There is no key upload setting or automatic search of emulator directories.
ROMarrNG does not bundle, generate or download console keys. It reads the
specified file locally; key values are not saved in settings or the catalogue,
returned by APIs, included in identification diagnostics, or sent to TitleDB.

### Docker Compose

Place your existing keys file at `./switch-prod.keys` beside the Compose file.
Ensure it is a regular file and readable by the configured `PUID`/`PGID`.
Merge these entries into your existing service, keeping its other environment
variables and volume mounts. The repository's Compose service is named `romarr`:

```yaml
services:
  romarr:
    environment:
      SWITCH_KEYS_PATH: /run/secrets/switch-prod.keys
      TITLED_NAMES: "1"       # Optional: load human-readable names.
      TITLED_REGION: US.en    # Optional: this is the default.
    volumes:
      - ./switch-prod.keys:/run/secrets/switch-prod.keys:ro
```

The left side of the mount is the **host** path; `SWITCH_KEYS_PATH` must use the
**container** path on the right. The source file must exist before starting
the container. Then apply the changed service configuration:

```bash
docker compose up -d romarr
```

Use your service name if it differs. Changing Compose environment variables or
mounts requires recreating the affected container; `docker compose up -d`
applies those changes. A plain `docker compose restart` does not apply a new
environment or mount definition. Docker documents this behavior in the
[restart reference](https://docs.docker.com/reference/cli/docker/compose/restart/)
and [up reference](https://docs.docker.com/reference/cli/docker/compose/up/).

Putting `SWITCH_KEYS_PATH` only in Compose's `.env` file does not automatically
pass it into the container. Add it to `environment` as above, or use the
deployment's existing `env_file` configuration. The repository's
[Compose template](../docker-compose.yml) includes commented examples.

### Source or service installation

Add the path to the environment used to launch ROMarrNG, for example:

```bash
export SWITCH_KEYS_PATH=/srv/romarr/keys/prod.keys
export TITLED_NAMES=1
python -m romarr
```

Run this in an installed source environment; for an existing managed service,
set these variables in its service configuration and restart that service.
The process user needs read access to the file and access through its parent
directories. Source installations do not automatically load `.env`; follow
the [source installation instructions](INSTALL.md#from-source) if using it.

`SWITCH_KEYS_PATH` is read when ROMarrNG starts, including on an existing
installation. It is not a first-run setting stored by the Settings page.
Restart or recreate the service after changing the path, then refresh scan
evidence as described below.

### Accepted keys and remaining requirements

The file uses `name = hexadecimal_value` entries. These **derived** keys are
recognized; unrelated entries are ignored:

| Key name | Accepted alias | Value length | Purpose |
|---|---|---|---|
| `header_key` | `nca_header_key` | 64 hexadecimal characters | Open encrypted NCA2/NCA3 headers. |
| `key_area_key_application_XX` | `nca_key_area_key_application_XX` | 32 hexadecimal characters | Open supported content metadata using an application key area. |
| `key_area_key_ocean_XX` | `nca_key_area_key_ocean_XX` | 32 hexadecimal characters | Equivalent for the ocean key area. |
| `key_area_key_system_XX` | `nca_key_area_key_system_XX` | 32 hexadecimal characters | Equivalent for the system key area. |
| `titlekek_XX` | `ticket_commonkey_XX` | 32 hexadecimal characters | Open a matching common ticket's title key for encrypted content metadata. |

`XX` is the two-digit hexadecimal key revision required by the file. Names and
hexadecimal values are case-insensitive; `#` and `;` introduce comments. Not
every package needs every category of key.

A header key alone can identify an encrypted NCA. Reading an encrypted CNMT
also needs the matching content-generation key or a matching common ticket
and titlekek. An older or incomplete keys file can therefore identify a game
while leaving its package version unknown.

The reader does not derive missing keys from master keys or key-source seeds,
consume a separate `title.keys` file, or decrypt personalized ticket title keys.
Personalized tickets can still supply their readable title ID. Supplying a
keys file does not remove the [format limits](#format-limits-and-validation).

### Refreshing scan evidence

After changing `SWITCH_KEYS_PATH`, `TITLED_NAMES` or `TITLED_REGION`, restart the
process or recreate the container so the new environment takes effect.
**Manual Import → Scan** and **Identify & Organize → Scan library** inspect
files again using the current configuration. **Refresh metadata** in Organize
also refreshes provider lookups; it does not force a new TitleDB download.

For the ordinary folder-library inventory, request an authenticated
`POST /api/v1/library/rescan`. It queues a rescan of the configured library
backends, clears folder inspection caches, and updates the inventory in the
background. For example, with the instance's API key already set in your shell
as `ROMARR_API_KEY`:

```bash
curl --fail --request POST \
  --header "X-Api-Key: ${ROMARR_API_KEY}" \
  --header "Content-Type: application/json" \
  --data '{}' \
  http://localhost:6868/api/v1/library/rescan
```

Replace the URL with your installation's address. Use the main instance API
key from **Settings → General**; the scoped SeerrNG integration key cannot
call this route. Allow the scan to finish before checking a game's details.
The authenticated `GET /api/v1/frontend/sources` reports each folder backend's
`scan` progress. Check that the newly requested run completes; an older
available inventory can remain visible while it runs or if it fails.

Folder evidence uses a ten-minute cache interval, with background polling and
scan time on top. Restarting alone can reuse an existing durable inventory or
resume an unfinished scan, so it does not force every file to be inspected
again. **System → Tasks → Refresh library** currently checks backend counts;
use the explicit rescan operation when fresh evidence is needed.

Re-scan after replacing a keys file's contents as well. If a Docker host
replaces a bind-mounted file by renaming a new file over it, recreate the
container to ensure the mount refers to the replacement file. With an
unchanged Compose configuration, force that recreation:

```bash
docker compose up -d --force-recreate romarr
```

## Understand identification results

Embedded metadata takes priority over the outer filename. Supported CNMT
manifests provide the content type and version when available; tickets and
headers provide more limited evidence. A package containing several game
families or contradictory manifests is not resolved by choosing the first ID.

| Result or detail | Meaning |
|---|---|
| **Embedded title ID** | A ticket, NCA header or CNMT supplied an identity. The evidence records the source as `ticket`, `nca_header` or `cnmt`. |
| **Embedded game family** | Ticket-only XCI/XCZ evidence identifies an application family, with the cartridge qualification described above. |
| **Filename title ID** | Embedded identification was unavailable and the outer filename supplied the ID. |
| **Review identification** | Conflicting IDs or versions, ambiguous or invalid metadata, or an inspection failure prevent automatic identity-based routing or rename approval. |
| `metadata_complete: false` | Some relevant metadata could not be inspected. A readable ID can still be useful, but this is not a complete metadata result. |
| `not_in_database` | TitleDB has no matching entry in the loaded catalogue. An embedded ID may still have been read successfully. |

Manual Import's catalogue result and Identify & Organize's stored record
separate `title_id`, `base_title_id`, `raw_title_id`, `identity_scope`, `source`,
`metadata_status`, `metadata_complete`, candidate identities and review reasons.
The ordinary library's `Game.switch` record exposes a smaller evidence summary.
Keys and private ticket fields are excluded from both.

### Versions and filename conflicts

`file_version` is the file's CNMT package version when available. Otherwise,
a compatible filename version such as `[v65536]` can be retained, with
`version_source` set to `filename`. A header or ticket does not invent a
version, and a cartridge family result has no package version.

`latest_version` describes TitleDB's catalogue history. It is never used to
fill in the file's unknown version, and neither field describes what is
currently installed on a console. Package version integers are distinct from
a game's marketing version label.

If the filename disagrees with embedded identity, the embedded result is kept
and the file is marked for review. A filename version that disagrees with CNMT
is also flagged; the CNMT version is retained. Ambiguous or structurally invalid
embedded metadata blocks filename/name fallback. Missing keys and unsupported
outer formats can still use that fallback; a read failure marked `unavailable`
retains any fallback only with a review requirement.

Switch Collections uses selected content IDs and known file versions from the
cached library inventory, so a TitleDB display-name change does not erase that
ownership evidence. An unknown file version remains unknown and cannot satisfy
a requested catalogue version. Family-only or review-needed evidence does not
establish exact content ownership. These presence matches remain separate from
checksum verification.

## Routing and renaming

Identification runs without enabling automatic update/DLC routing. Routing is
an opt-in setting under **Settings → Media Management**:

| Setting | Default | Effect |
|---|---|---|
| `switch_auto_route` | `false` | Allow eligible Switch imports to use update/DLC subfolders. |
| `switch_updates_dir` | `Updates` | Update subfolder within the configured Switch platform directory. |
| `switch_dlc_dir` | `DLC` | DLC subfolder within that directory. |

An import needs one unambiguous content identity and no review condition to
qualify. Complete NCA-header/CNMT evidence can qualify even if the ID is absent
from TitleDB. Ticket-only NSP/NSZ evidence additionally needs exactly one
agreeing filename ID and a TitleDB match. The existing filename-ID route also
requires a TitleDB match. A name-only match does not qualify.

Ticket-only cartridge-family results, conflicting evidence, mixed content IDs
and incomplete keyed metadata do not gain automatic routing. A bundle can have
a useful game-family identity while still being ineligible for a single
update/DLC destination.

These rules do not automatically reject every file requiring review from a
normal import; the import's existing DAT and verification policy still applies.
An embedded ID never overrides a requirement for checksum-verified imports.

**Identify & Organize** retains the ID, family, evidence source and available
version. A scan itself does not rename files. A rename still needs an exact DAT
match or a manually confirmed title, followed by preview and apply. An ID match
alone does not authorize a rename. See [identification evidence and renames](features/shared-library-identification.md#evidence-and-switch-versions).

## Troubleshooting

The embedded reader's `metadata_status` is separate from the catalogue lookup
status. An `identified` result can still carry diagnostics and
`metadata_complete: false`, for example when a ticket is readable but an NCA
header is locked, or a header opens but the manifest does not.

| Symptom or metadata status | What to check or do |
|---|---|
| `needs_keys` | No usable embedded identity was selected and encrypted headers need keys. Supply a compatible header key, or use existing filename evidence. |
| `keys_incompatible` | Check that the configured file exists, is readable, contains the accepted derived key names and has keys matching the package. This can mean missing definitions or an unreadable file as well as incorrect key bytes. |
| An ID is shown but no package version | Tickets and headers do not supply a version. Check for matching CNMT content keys; a compressed Meta NCA or unsupported manifest layout can also prevent version reading. |
| Only **Embedded game family** is shown | The XCI/XCZ was identified from a ticket. Readable NCA/CNMT metadata is needed to classify its content more precisely. |
| `ambiguous` | Inspect the candidate IDs. Review a bundle with multiple games/add-ons or conflicting manifests; filename tags cannot override the ambiguity. |
| `invalid` | The reader found malformed or contradictory structure. Check that the source file is complete and is the intended package. A filename change cannot repair this result. |
| `unsupported` | The file has no supported container signature or readable supported game identity. Check its actual format; a file extension alone does not establish the container type. |
| `unavailable` | Read the diagnostic. Check access, wait for a file still being copied to finish, and retry. Inspection limits and unsupported internal layouts can also cause this status. |
| The ID has no game name | Enable `TITLED_NAMES=1`, choose the intended `TITLED_REGION`, and refresh scan evidence. A newly released or uncatalogued ID may remain unnamed. |
| New environment settings have no effect | Apply them to the process/container that runs ROMarrNG. Recreate a Compose container for changed environment or mounts, then re-scan. |
| Replacing the keys file did not change a result | Follow [refreshing scan evidence](#refreshing-scan-evidence); an existing inventory or bind mount can still refer to previous state. |
| Identification succeeds but no update/DLC subfolder is used | Check `switch_auto_route`, the selected content type, completeness, review flags, and the extra evidence needed for ticket/filename routing. |

Diagnostics deliberately omit key values, file paths and private ticket
information. The detail describes the failure without reproducing secret data.

## Format limits and validation

The reader examines NSP/NSZ PFS0 tables and XCI/XCZ secure-partition HFS0
tables. NCA2/NCA3 headers, base/update/DLC CNMT types and supported plaintext or
AES-CTR Meta NCA sections are implemented. It currently recognizes Switch
application IDs in the `0100` namespace.

Standalone `.nca`, `.ncz`, `.tik` or `.cnmt` files are not supported package
inputs. NCA0/NCA1 and other manifest or encryption layouts may remain unreadable.
For NSZ/XCZ, preserved headers can be inspected without decompressing game
data. A compressed **Meta** NCZ's CNMT is not expanded, so supplying more keys
cannot make that compressed manifest readable.

Metadata inspection seeks past game payloads instead of loading the whole ROM.
It is bounded to 16 MiB of metadata reads, 32,768 read operations, 4,096 entries
per directory and 1 MiB of directory-table/name data. The keys file is limited
to 256 KiB and 4,096 lines. Entry bounds, overlaps, relevant structure and file
changes during reading are checked; these checks are not full-game hash or
signature verification.

A Switch package inside ZIP/7z/RAR is inspected during import after the
importer's bounded temporary extraction. That staging is separate from the
metadata reader and needs space for the extracted package. Existing archive
budgets and cleanup still apply. A manual preview scan of an outer archive
continues to follow the existing archive-scanning rules; it is not a promise
to inspect every nested Switch package before import.

Automated coverage uses synthetic containers, independent cryptographic
fixtures, malformed metadata, sparse large-file reads, integration and folder
scan tests. See the [reader tests](../tests/test_switch_metadata.py),
[integration tests](../tests/test_switch_integration.py) and
[folder-library tests](../tests/test_switch_folder_library.py). This coverage
does not establish compatibility with every real-world dump or compression
tool's output.

### Implementation references

The reader is an independent implementation using the existing PyCryptodome
dependency. Format and cryptographic layout references include
[Switchbrew's ticket format](https://switchbrew.org/wiki/Ticket),
[NCA format](https://switchbrew.org/wiki/NCA),
[CNMT format](https://switchbrew.org/wiki/CNMT),
[@SciresM's hactool](https://github.com/SciresM/hactool), and
[@nicoboss's NSZ format specification](https://github.com/nicoboss/nsz/blob/master/docs/formats.md).
[RomM's argosy-sigil Switch documentation](https://github.com/rommapp/argosy-sigil/blob/main/docs/platforms/switch.md)
also informed the distinction between ticket identification and keyed manifest
identification. These are format and design references; their source files
and console keys are not bundled in ROMarrNG.
