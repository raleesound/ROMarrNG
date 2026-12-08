# Shared library identification

ROMarr can manage an existing ROM folder without making the ROM names the metadata database. Set the existing ROM library root under **Settings → Media Management**, then choose a separate shared metadata root. The same folder path can be exposed to every client machine through your NAS or container mounts.

~~~text
/emulation/
  roms/
    snes/
      Chrono Trigger.sfc
    switch/
      The Legend of Zelda - Tears of the Kingdom [0100...].xci
  metadata/
    snes/
      catalog.json
      artwork/
        <content-sha256>.jpg
      Chrono Trigger--<sha256-prefix>/
        metadata.json
    switch/
      catalog.json
      artwork/
        <content-sha256>.jpg
~~~

Use one root for ROMarr's library and keep one immediate folder per platform. With an EmuDeck-style tree, set **LIBRARY_PATH=/mnt/Emulation/roms** and **ROMARR_METADATA_PATH=/mnt/Emulation/metadata**, or enter the container-visible paths in Media Management. ROMarr scans only the `roms` subtree; BIOS, saves, storage, tools, and emulator configuration remain outside its library. You do not need a separate library entry per platform unless you intentionally route systems to different library servers.

Mount the shared metadata root on each client. It must be outside the ROM library root, but it can be mounted at a different absolute path: ROMarr's ES-DE game paths are relative to the ROM root and its media tree mirrors the game folders. The metadata root holds one consolidated catalog per platform, one compact `metadata.json` sidecar per game, and content-addressed artwork. Sidecar folder names use the canonical title plus a short content hash, so duplicate regional entries do not overwrite each other. Shared catalogs and sidecars are ROMarr's working records; the portable export described below is a versioned exchange format.

If your platform folders use names ROMarr does not recognize, add a **Platform folder names** mapping in Media Management. Names are matched at the library root only; a mapping such as `PS2 Games → PlayStation 2` lets ROMarr keep your existing tree for scans, exports, and new imports to a folder library. Platform slugs and unambiguous ES-DE system names are recognized automatically.

## Reuse an existing ES-DE library

On the first scan, ROMarr reads modern ES-DE gamelists from `metadata/esde/gamelists/<system>/gamelist.xml`. It can also read an existing ES-DE data tree when **Existing ES-DE gamelists folder** is configured; inside a container, mount the existing `gamelists` directory and enter the path ROMarr can see. Older per-platform gamelists and the prior ROMarr metadata-root layout remain supported. ES-DE paths are resolved against the configured ROM root and accepted only when they land inside the selected platform folder.

For current ES-DE media, ROMarr looks for a local cover at `<media root>/<system>/covers/<same game path and basename>.<jpg|png|webp>`. Set **Existing ES-DE media folder** to the `downloaded_media` directory when ROMarr needs to import one already on disk. An `<image>` tag in older gamelists is also read as a local path. ROMarr imports the ES-DE name, description, release date, genres, rating, and local image, then copies valid local images into shared, content-addressed artwork storage so the metadata remains usable from other machines mounting that root.

This is a local bootstrap. ROMarr does not fetch an image URL found in XML, and skips paths that point outside either configured root, traverse symlinks, or no longer resolve to an existing game. Gamelists are size and entry bounded; DTD and entity declarations are rejected. The source `gamelist.xml` is not modified by scanning.

Imported details and artwork suppress an online metadata lookup for that game during an ordinary scan. A forced **Refresh metadata** scan can query providers; imported ES-DE fields still take precedence in the merged record. An exact DAT match remains the strongest title source, and a local/provider suggestion still needs manual title confirmation before it can authorize a rename. ROMarr caps online lookups at 200 per scan and continues deferred lookups on later scans.

## Identify, review, organize

1. Open **Library → Identify & Organize** and scan all platforms or one platform at a time.
2. ROMarr hashes files with bounded memory. If a DAT is loaded, an exact checksum match supplies the canonical title. Configured metadata providers can suggest descriptions, release dates, genres, ratings and artwork for other titles.
3. Review the evidence shown beside each result. A provider suggestion or filename-derived match is not treated as verified. Enter a canonical title to confirm an ambiguous or unmatched game.
4. Preview renames. The plan contains only exact DAT matches and manually confirmed titles. It refuses occupied destinations and rechecks each file's content immediately before moving it. Cue, playlist and other referenced disc files are left in place to avoid breaking multi-file sets. The page reviews libraries in batches of 200 records; the API accepts batches from 1 to 500. Apply one batch, then continue to the next. Each batch has its own preview token and is revalidated before any move.
5. Apply the preview to rename files. ROMarr journals every move and exposes a checked undo for the latest batch. A changed file or an occupied original path stops undo.
6. Select one platform and publish its ES-DE data. The gamelist is written under `metadata/esde/gamelists/<system>/gamelist.xml`; matching covers are copied into `metadata/esde/downloaded_media/<system>/covers/` using ES-DE's ROM-relative folder and filename layout. Existing gamelist entries are merged and preserved. Existing cover files are preserved; ROMarr updates only files it previously generated and can verify. Point ES-DE's gamelist directory at the shared `gamelists` tree (a symlink from each client's ES-DE data directory is one option) and set its **Game media directory** to the shared `downloaded_media` tree.

A scan is read only. Provider lookups are capped at 200 per scan to avoid hammering a catalog; run another scan to continue through a larger library. Refresh metadata rechecks cached matches. When a title moves, ROMarr reuses the record keyed by platform and full-file SHA-256, updates its path, and keeps its cached artwork. A library scan itself is capped at 50,000 entries; select a platform and scan again when the safety limit is reached.

## Portable metadata

Open **System → Backup & Export** and choose **ROMarr portable metadata JSON** in the frontend export row. The download is a library snapshot using `org.romarr.library-catalog`, schema version `1`. Each item uses `org.romarr.game-metadata`, schema version `1`. The catalog contains the game's platform and content identity, current relative path, identification evidence, descriptive metadata, artwork location, Switch and multi-disc relationships, and the record update time.

The JSON Schema files are [the game record](../schemas/romarr-game-metadata-v1.schema.json) and [the catalog](../schemas/romarr-library-catalog-v1.schema.json). `identity_id` is the platform slug plus a SHA-256 identity digest. `file.relative_path` is relative to the ROM root; `artwork.path` is relative to the metadata root. For folder-based game packages, the digest identifies the package tree. The export is an exchange/download format; importing it into ROMarr is not currently supported.

The per-game `metadata.json` sidecar uses the same versioned game document. It travels with the shared metadata root and can be consumed without depending on ES-DE's private storage layout. Sidecar paths and portable catalog paths remain relative so that machines can mount the roots at different absolute locations.

## Evidence and Switch versions

| Evidence | Meaning | Rename eligible |
| --- | --- | --- |
| DAT checksum verified | File bytes match a loaded No-Intro or Redump entry | Yes |
| Manually confirmed | The operator confirmed the canonical title | Yes |
| Embedded Switch title ID | A supported ticket, NCA header or CNMT identifies the content | No, until manually confirmed |
| TitleDB ID match | An embedded or filename-derived title ID is present in TitleDB | No, until manually confirmed |
| Provider suggestion | A metadata provider found a likely title | No, until manually confirmed |
| Filename only / ambiguous | No strong match was found | No, until manually confirmed |

For Switch, ROMarr first inspects metadata inside NSP, NSZ, XCI and XCZ files.
Readable tickets work without keys; `SWITCH_KEYS_PATH` enables compatible
encrypted NCA headers and CNMT manifests. CNMT supplies the package version
when readable. Filename IDs and labelled versions remain fallbacks, and the
catalog's latest version never fills in an unknown file version.

Results show whether an ID came from embedded metadata or the filename.
Ticket-only cartridge results identify a game family, which may come from a
bundled update. Conflicting IDs or versions are flagged for review and cannot
silently authorize a rename. TitleDB membership and embedded IDs do not verify
all package bytes; a rename still needs an exact DAT match or manual title
confirmation, followed by preview and apply.

Optional Switch update/DLC routing is controlled by `switch_auto_route` under
**Settings → Media Management**, with `Updates` and `DLC` as the default
subfolders. It requires suitable content evidence; ticket-only cartridge
families and conflicting or mixed identities do not qualify automatically.
The [Switch identification guide](../SWITCH-IDENTIFICATION.md) covers the exact
routing rules, key setup, rescan steps, formats and troubleshooting.

## Frontends and requests

The same cached metadata can feed the existing LaunchBox, ES-DE and Playnite exports. **Publish ES-DE data** writes to the shared metadata root and preserves existing entries it does not replace. For shared household requests, use [SeerrNG](https://github.com/snapetech-org/seerrng); ROMarr handles acquisition, checksum verification, metadata and filing, while SeerrNG is the user-facing request queue.

Folder-layout differences matter: ROMarr publishes ES-DE game paths relative to its configured ROM root, and mirrors media under the same per-platform subfolders. Mount the ROM tree and metadata tree wherever each client expects them, then point ES-DE at the shared gamelist and media directories. ES-DE matches media files by the ROM filename and folder layout, so the media files do not depend on absolute paths embedded in XML.

Files in the same platform folder with explicit Disc 1 / Disc 2, Disk 1 / Disk 2, or CD 1 / CD 2 labels are shown as one likely multi-disc set in Identify & Organize. Local M3U playlists with at least two valid references also form a likely set; CUE, GDI, and TOC references are recorded and shown in the inventory so their linked track files are clear. Manifest parsing is bounded to 1 MiB and 256 local references. URLs, symlinks, and references that leave the platform folder are ignored. Manual title mapping applies to the whole detected set. The underlying files stay separate and are not renamed individually, because an emulator's playlist and disc-switch conventions vary by platform.

