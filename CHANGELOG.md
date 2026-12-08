# Changelog

## [0.14.23] - 2026-12-08

### User-facing changes

#### Added

- **Switch:** Identify Switch games from metadata inside NSP, NSZ, XCI and XCZ files. Tickets work without keys; optional SWITCH_KEYS_PATH enables encrypted headers and CNMT versions. Local-library scans, Manual Import and Organize display identity evidence and flag conflicts without claiming checksum verification. See docs/SWITCH-IDENTIFICATION.md.
- **Downloads:** Download clients can be scoped to platforms with a comma-separated platform list. A scoped client only takes grabs for those platforms and is preferred over an unscoped client; an unscoped client keeps the previous first-configured behaviour.

#### Changed

- **Switch:** The README now introduces embedded Switch identification and links to a detailed guide covering support with and without keys, Docker/source setup, accepted keys, rescanning, versions, routing and troubleshooting. Interface help and configuration examples reflect the same behavior.

#### Fixed

- **Catalog:** IGDB catalogue text search no longer fails with HTTP 406. Queries keep IGDB's relevance order and apply the main-game, platform and year filters locally instead of combining `search` with `sort` or `where`, which IGDB rejects.
- **Romm:** Post-import rescans now work on RomM 5.4.1. When `scan_library` is scheduled-only and refuses a manual run, ROMarrNG falls back to RomM's dedicated `/api/tasks/scan` endpoint, passing the platform through, instead of logging a rejected rescan.
- **Seerrng:** SeerrNG intake now recognises owned titles whose files carry No-Intro region or language tags, or whose library name differs from the catalog title. A duplicate that failed with "already in the library" no longer hides the original import.
- **Switch Collections:** Switch Collections retains selected title IDs and known package versions when TitleDB changes a game's display name. Unknown versions, family-only identities and results requiring review cannot claim an exact content/version match, and identity evidence never becomes checksum verification.

## [0.14.22] - 2026-11-18

### User-facing changes

#### Changed

- **LaunchBox:** The optional LaunchBox plugin and Windows contract harness target .NET 11. Use the .NET 10 build with LaunchBox installations that still run .NET 10.

## [0.14.21] - 2026-11-12

### User-facing changes

#### Security

- **Containers:** The standard image now starts from a clean pinned Debian runtime, installs the latest packages in its pinned Debian snapshot, and copies in the patched Python runtime. This removes vulnerable package remnants from inherited image layers and applies the Debian fixes available for the release.
  - **Action required:** Update to ROMarrNG 0.14.21.

## [0.14.20] - 2026-11-12

### User-facing changes

#### Changed

- **Downloads:** The main ROMarrNG image now includes Playwright and Chromium; select Headless Browser and leave Browser Host blank, with no second ROMarrNG image or browser-server container needed. [@Ant1695](https://github.com/Ant1695) suggested the install issue in upstream ROMarr [issue #35](https://github.com/BlizzHacker/romarr/issues/35); ROMarrNG independently adapted the packaging.

#### Security

- **Containers:** The standard image refreshes its pinned Debian package snapshot and updates bundled Python installer and packaging tools to patched releases. The separate browser image is retired because Playwright and Chromium now ship in the standard image.
  - **Action required:** Update to ROMarrNG 0.14.20.

## [0.14.19] - 2026-11-09

### User-facing changes

#### Changed

- **Library:** Start with a local game library, map folders to systems, and refresh saved metadata and covers. Browse DAT or IGDB catalogs, save filters, and review selected missing games before adding them to Wanted. Adding to Wanted does not start a download.
- **Documentation:** The audit remediation ledger now records observed regression, native acquisition, scanner, and desktop contract results with exact CI links and remaining verification limits. Source-install requirements consistently specify Python 3.12 or newer on Linux.
- **Library:** Set acquisition continues in the background. Progress separates accepted downloads from completed imports. Interrupted handoffs require review before retry, helping avoid duplicate requests after a restart.
- **Library:** Folder scans resume from durable checkpoints and retain the last complete inventory after interruption or access failure. CUE/M3U sets report missing members. Settings can download a consistent snapshot of the catalog database.
- **Library:** Export complete scanned libraries to ROMarr JSON, LaunchBox, Playnite or ES-DE. Preview metadata imports, review conflicts, and preserve existing values before applying changes. Paths that cannot be exported are counted explicitly.
- **Library:** The qBittorrent client on version 5.2 or newer can authenticate with an API key in the Authorization header. Username/password sessions remain available for older servers. A rejected key never falls back to a stored password.

#### Fixed

- **Library:** Folder backends without a durable catalog now reuse one scan across counts and shelf pages, avoiding repeated filesystem walks. Explicit rescans refresh the snapshot immediately. Adapted from GalballyJ’s contribution in PR #58, with synchronized cache access and durable scans preserved.
- **Localization:** Corrected existing interface translations across supported languages using the localization review. Runtime behavior and authentication retain the current security fixes; new untranslated interface expansion remains outside this release.

#### Security

- **Validation:** Image validation now requires enforcing security scans and pull-request dependency review in the active build workflow, even when legacy standalone scan workflows are disabled. Native acquisition proofs also check that plugins cannot signal the host process or truncate protected state.
- **Audit Remediation:** **Breaking:** ROMarrNG closes the audit's authentication, secret disclosure, unsafe file handling, download, plugin, and deployment gaps. Updates now preserve current state during rollback, imports publish atomically, and security checks run automatically. See docs/security-remediation-2026-11-09.md for all 44 items and upgrade requirements.
  - **Action required:** Review the linked remediation ledger; sign in again, configure trusted proxies and transfer budgets, and migrate ARMv7 deployments to AMD64 or ARM64.
- **Import Validation:** Verification and bulk downloads now share their byte and time allowance across members of a job. Large archives cannot evade limits by presenting many individually permitted files. Debrid queue updates also persist atomically and preserve concurrent additions.

## [0.14.18] - 2026-11-09

### User-facing changes

#### Fixed

- **Release Pipeline:** Release preparation now renders the public changelog directly from its structured fragment, preserving the hosted publication fixes and complete upstream attribution in the final GitHub release body.

## [Unreleased]

### Added

- **Switch identification:** Read title IDs from inside NSP, NSZ, XCI and XCZ packages during local-library scans, manual scans, library organisation and import. Embedded tickets work without keys; an optional local `SWITCH_KEYS_PATH` enables encrypted NCA headers and CNMT versions. Show identity evidence and conflicts separately from checksum verification. See [Switch identification](docs/SWITCH-IDENTIFICATION.md).

### Changed

- **Switch documentation:** Expand the [identification guide](docs/SWITCH-IDENTIFICATION.md) with keyed/keyless support, Docker and source setup, accepted keys, scan refresh, versions, routing and troubleshooting. Add a prominent README section, configuration examples and matching interface help.

### Security

- Close authentication, TOTP, session revocation, configuration disclosure, restore, CSRF, TLS, and proxy identity gaps found in the 2026-11-09 audit.
- Publish imports and downloads through confined atomic staging; enforce archive/transfer budgets, DNS-pinned public acquisition, stronger DAT matching, and complete game-set verification.
- Deny plugin process signals, require Landlock ABI 3+, and enable local Chromium confinement. Remove unsupported ARMv7 and unimplemented plugin uninstall advertising.
- Run enforcing scans and native validation automatically. Lock dependency/base/package inputs and publish the exact images tested.

### Fixed

- **Switch Collections:** Preserve selected content IDs and known file versions when TitleDB changes a game's display name, so owned packages remain visible to collection planning. Unknown versions and review-needed or family-only evidence do not become exact content/version matches.
- Run Proxmox under a dedicated service account with read-only code; stage dependencies and roll back code coherently while preserving current state.
- Update Playnite/LaunchBox records by stable identity and deduplicate batches; synchronize Home Assistant metadata and native-TLS health checks.
- Isolate unit tests from live services and unattended background work.

**Upgrade notes and evidence:** [All 44 audit findings](docs/security-remediation-2026-11-09.md). Existing sessions expire on upgrade. Confirm TOTP enrollment, review transfer limits and trusted proxy/private acquisition settings, and migrate ARMv7 installations to AMD64/ARM64.


## [0.14.17] - 2026-11-09

### Fixed

- **Release pipeline:** Include a structured release-note fragment for the hosted publication fixes so the final GitHub release can assemble a non-empty, attributable release body.

## [0.14.16] - 2026-11-09

### Fixed

- **Release pipeline:** Publish the versioned GHCR aliases without the Git tag's `v` prefix during manual hosted releases, matching the stable-alias verifier and existing container tag contract.

## [0.14.15] - 2026-11-09

### Fixed

- **Release pipeline:** Verify stable container aliases against the explicit workflow-dispatch release tag instead of the previously published release, removing a circular pre-publication gate.

## [0.14.14] - 2026-11-09

### Fixed

- **Release pipeline:** Hosted Docker builds no longer inherit the private-LAN BuildKit proxy, allowing image dependencies to resolve on public GitHub runners.

## [0.14.13] - 2026-11-09

### User-facing changes

#### Changed

- **Upstream attribution:** Publish the complete 48-record ROMarr source ledger with upstream author links and explicit inherited, adapted, verified, and manifest dispositions.
- **Release pipeline:** Restore compatible GitHub-hosted build, test, scan, image, and release jobs; private JIT remains reserved for the dedicated gVisor capability check.

#### Fixed

- **Contracts:** Align first-run, Playnite, interactive-search, OpenAPI, and runner-policy regression contracts with the behavior shipped by the current source.

## [0.14.12] - 2026-11-09

### User-facing changes

#### Added

- **Indexers:** Internet Archive can now be added from Settings → Indexers. Its public software search results use the existing Direct HTTP grab and import flow, including multi-file disc sets.
- **Upstream attribution:** Publicly credit all 48 audited ROMarr issues and pull requests whose upstream code, reports, or ideas are inherited, adapted, or verified in ROMarrNG. The [source ledger](UPSTREAM_ATTRIBUTION.md) links every originating record and upstream author while making clear that those people contributed to ROMarr, not directly to this fork.

#### Fixed

- **Ci:** The Semgrep container now inherits the isolated runner's proxy and trusted certificate bundle so it can fetch community rules through the restricted egress path.
- **Validation:** Trusted main validation now carries only the verified Python tool-cache library path into its test processes, and the packaged acquisition checks receive Docker in their disposable runner VMs. Pull-request validation remains isolated from the shared main runner pool.
- **Ci:** Eligible Linux validation gains staged hosted-first routing with a JIT retry path. Superseded security scans are cancelled. Hosted-first routing remains disabled until the updated runner broker is deployed and the operator enables `NG_HOSTED_FIRST`; platform-specific and pull-request runner boundaries remain enforced.
- **Unraid:** Unraid installs that still pull the retired image path now receive each stable ROMarrNG release automatically, so the template's latest tag no longer stays on an old version.

#### Security

- **Downloader:** Remote browser downloader endpoints now use TLS by default and reject URL credentials. Configure a certificate trusted by the browser, or explicitly set `ROMARR_ALLOW_INSECURE_BROWSER_ENDPOINTS=true` only on an isolated trusted network that cannot use TLS.
  - **Action required:** Configure a trusted certificate for remote browser endpoints
- **Metadata:** IGDB client credentials now travel in the HTTPS token request body rather than its URL, keeping the client secret out of query strings recorded by proxies and request logs.
- **Validation:** GitHub Actions validation now uses patched Node.js 22.23.4 instead of an unpinned major-version selector.

## [0.14.11] - 2026-10-21

### User-facing changes

#### Added

- **Authentication:** ROMarrNG now supports operator sign-in through an OpenID Connect provider, with explicit verified-email admission and the existing local login options preserved.
- **Webui:** The interface now offers twelve selectable languages with translated navigation, settings, help, validation, and app-owned statuses. Arabic labels use right-to-left direction metadata inside the left-to-right shell; full RTL support remains unreviewed. Date and number formatting stays separate, and game titles, platform names, paths, API responses, and other user data remain unchanged.
- **Patches:** ROMarrNG can now list translation, ROM-hack, and improvement projects with their versions and completeness, prepare the exact version SeerrNG requests against the correct base game, and keep the original alongside it.
  - **Action required:** Optional: add JSON files to the patch-catalog.d folder, or set a patch catalogue URL, to list translation and hack projects.

#### Changed

- **Unraid:** The ROMarrNG and browser Unraid templates now use moving main tags under the canonical organization image. Validated main builds publish main and main-browser for their matching image variants.
- **Setup:** ROMarr now explains when release search or grabs need an indexer or download client, shows client path guidance beside the library destination, and links DAT checks, import lists, plugins, and player integrations as optional follow-ups.
- **Authentication:** ROMarrNG OIDC guidance now explains provider setup, operator admission, callback recovery, secret handling, and troubleshooting for administrators.
- **Validation:** ROMarrNG now runs its independent offline test files in a bounded two-task pool, reducing CI wait time while preserving pytest's configured exclusions, per-task counts, and the source receipt checked before image builds. Failed shard logs are retained with their receipt so CI failures can be diagnosed from the exact run.
- **Release Pipeline:** Trusted main Docker validation can use the restricted organization runner pool when enabled; pull requests and other refs remain on GitHub-hosted runners.
- **Repository:** ROMarrNG installer, download, and support links now use the snapetech-org repository address. Existing container image names remain unchanged.
- **Webui:** ROMarrNG now explains release-profile, collection, plugin-source, and import findings in the selected language while preserving game titles, paths, and other provider data.

#### Fixed

- **Containers:** The standard `:latest`, `:main`, `:master`, and `:stable` tags now track the latest versioned release in `ghcr.io/snapetech-org/romarrng`. Browser aliases track the matching browser release. Main-branch builds keep commit-specific `sha-*` tags, and CI checks that each rolling alias matches the stable release manifest.
- **Authentication:** Concurrent ROMarrNG OIDC attempts now use separate short-lived state cookies, and provider help links and login errors are easier to identify.

#### Security

- **Dependencies:** ROMarrNG now requires the patched pycryptodomex release to address a published dependency vulnerability; install this release through your normal update channel.

## [0.14.10] - 2026-10-13

### User-facing changes

#### Security

- **Validation:** ROMarrNG's packaged acquisition proof now rejects TLS 1.0 and 1.1 on its local HTTPS fixture, requiring TLS 1.2 or newer. This improves security validation without changing the application's runtime network behavior.

## [0.14.9] - 2026-10-13

### User-facing changes

#### Added

- **Seerrng:** Files delivered to SeerrNG now say whether they matched your loaded DATs, so SeerrNG can show a verified badge on ROM requests. The SeerrNG handshake reports this as assetDatVerification.

## [0.14.8] - 2026-10-13

### User-facing changes

#### Added

- **Settings:** Settings > General lets each browser choose regional date, time, and number formatting, defaulting to browser settings. Counts, ratings, sizes, dates, and timestamps use that region; date-only values keep their day and anniversaries stay yearless. The choice stays in that browser. Regional formatting does not change the selected interface language or ROM translation filters.
- **Interface Language:** ROMarr lets each browser choose from eleven interface languages, with English fallback. Navigation, page titles, Library filters, request workflows, and Interactive Search use translated labels, actions, and grab statuses. Arabic interface support remains deferred until right-to-left layout and core workflows are reviewed; Arabic is available as a regional-format preference.

#### Changed

- **Localization:** The regional-format control now explains browser-default formatting in the selected interface language. When browser storage is unavailable, the selected format continues to apply for the current tab.

#### Security

- **Credentials:** Validation snapshots exclude dotted and extensionless credentials, private/API keys, access/refresh-token and client-secret material, suffixed dotenv credentials, and non-source files under credential folders. Source modules and safe templates such as tokens.env.example remain available to tests.
- **Validation:** ROMarrNG validation now uses GitHub-hosted runners for every event. Public workflow jobs no longer execute on a persistent local machine.

## [0.14.7] - 2026-10-12

### User-facing changes

#### Added

- **Acquisition:** Collections adds strict regions, selected translation languages, and Switch TitleDB sets. Hub sources can search and stage downloads for normal import. Dashboard scripts work again, renamed downloads retain request identity, and Discord sends its required client identifier.
  - **Action required:** Add a ROM Hub download client to enable plugin acquisition.

#### Changed

- **Integrations:** The new upstream comparison distinguishes ROMarr's shared request API from ROMarrNG's SeerrNG contract, standalone additions, and replacement conditions.
- **Documentation:** The upstream backlog guide now links each audited issue and pull request to the implementation, its tests, and the remaining checks that need a reporter's environment.

#### Fixed

- **Integration:** DAT-backed SeerrNG requests now match common region aliases, retries keep their active status, and Hub fetch failures close the request. Switch catalog loading works without DATs, translation rules also apply when 1G1R is off, and Hub platform data improves release scoring. Platform-specific Hub searches skip results without a verified platform.
- **Integration:** SeerrNG DAT browsing and requests now honor saved region and translation policies. Requests sharing a download each receive completion status and deliverable assets. Both image editions test sandboxed Hub acquisition and SeerrNG delivery before publication.

#### Security

- **Plugins:** ROM Hub plugins now have bounded temporary storage and cannot change file permissions, spawn child processes, or use io_uring to bypass socket restrictions. The trusted SDK runner loads before plugin paths become importable. Plugin file access stays within installed code, approved assets, and required runtime files, reducing the impact of a misbehaving source.
- **Validation:** Local test runs now require a trusted Linux sandbox that hides operator files, ambient secrets, service sockets, and network access from candidate test code. Dependency roots that resolve outside the candidate tree are rejected before they can be mounted into the sandbox.
  - **Action required:** run local tests through trusted launcher
- **Validation:** Validation task and runtime-probe processes now use restricted environment variables and private temporary settings, reducing exposure of unrelated credentials and configuration during validation.
- **Validation:** Dependency installation is limited to hosted CI and receives only explicitly approved proxy, private-index, and custom CA settings; local offline tests use a preconfigured Python environment. Hosted checkouts no longer persist their token into `.git/config`, and Linux task children cannot read the validation runner's environment through procfs.

## [0.14.6] - 2026-10-12

### User-facing changes

#### Fixed

- **Plugins:** ROM Hub workers now apply filesystem confinement before plugin code loads, block permission changes and child processes, and keep scratch on bounded tmpfs storage. Plugins can no longer read ROMarr configuration, Hub state or stored Hub secrets through the host filesystem.
- **SeerrNG:** DAT-backed requests match common region aliases such as `(USA)` and `(U)`, active retries keep their current status, and ROM Hub fetch failures close the linked request.
- **Collections:** Translation language and exclusion rules now apply when 1G1R is disabled, and Hub platform metadata contributes verified console evidence to release scoring.
- **Switch:** TitleDB initializes on first Switch use even when no DAT directory is configured.

#### Removed

- **Packaging:** This repository no longer contains YunoHost packaging or updates the YunoHost app repository. Existing YunoHost installations will no longer receive package updates through ROMarrNG.

## [0.14.5] - 2026-10-12

### User-facing changes

#### Fixed

- **Imports:** Completed downloads now match their queue entries by client job ID or torrent hash before title, so renamed jobs are still imported and older saved queue rows remain compatible.
- **Library:** ROMarr refreshes password-grant RomM tokens before expiry and safely retries RomM 5.3.1's expired-token error, keeping library reads available without treating a real server outage as an authentication failure.

## [0.14.4] - 2026-10-12

### User-facing changes

#### Changed

- **Images:** Published container images now use the updated SBOM toolchain for their SPDX inventories, keeping component records current for downstream review.

## [0.14.3] - 2026-10-12

### User-facing changes

#### Added

- **Library:** Request status now reports whether a finished file has been placed in a RomM library folder, so SeerrNG can show an In RomM Library badge once the file is in place.

#### Changed

- **Distribution:** Manually dispatched ROMarrNG browser image builds now receive commit-specific tags on non-default branches, so candidate browser images can be tested without changing the default browser tag.
- **Documentation:** ROMarrNG’s install and SeerrNG guides now explain the current DAT catalog, sandbox requirements, TLS options, YunoHost package, and image tags.
- **Ci Validation:** Adds source-bound pytest receipts and verifies the current test result before building a ROMarrNG container image.

## [0.14.2] - 2026-10-07

### User-facing changes

#### Fixed

- **Release Pipeline:** Encrypted backups now build across ROMarrNG's published container architectures, keeping the supported ARMv7 image available alongside AMD64 and ARM64.

#### Security

- **Backup:** ROMarr can now export and restore credential-inclusive backups as passphrase-encrypted AES-GCM envelopes, keeping API keys and download-client passwords unreadable in the saved file.

## [0.14.1] - 2026-10-06

### User-facing changes

#### Changed

- **Release Pipeline:** Both published container variants now generate their SBOMs with the updated, SHA-pinned Anchore action, keeping software inventory generation current across the release workflow.

## [0.14.0] - 2026-10-04

### User-facing changes

#### Added

- **Seerrng Integration:** SeerrNG can now browse ROMarrNG's loaded DAT catalogs without IGDB credentials. Titles are grouped by supported system, requests keep a stable DAT identity, and unmatched DAT systems are reported for review.
  - **Action required:** Load DAT files in ROMarrNG to make their matched systems available in SeerrNG.

## [0.13.1] - 2026-10-03

### User-facing changes

#### Added

- **System:** The System status page now includes a Ko-fi link for users who want to support ROMarrNG maintenance.

## [0.13.0] - 2026-10-03

### User-facing changes

#### Added

- **Browser Downloads:** ROMarrNG now publishes a Debian browser image with the Playwright client for sites that require a real browser. The browser server runs separately at the matching Playwright version; the default image and direct downloads are unchanged.
  - **Action required:** Use the ROMarrNG Browser template and configure a matching Playwright server for browser downloads.

#### Changed

- **Release Pipeline:** ROMarrNG release notes now include curated summaries and required upgrade actions, so people can see what changed without reading commit history.
- **Notifications:** The connection editor can test the values currently entered before saving and reports endpoint or network failure details. Masked secrets from saved connections are restored for the test when left unchanged.

#### Fixed

- **Collections:** The 1G1R collection planner now follows the configured library layout, including nested RomM libraries, so it recognizes games inside each platform's `roms` directory.

#### Security

- **Containers:** **Breaking:** The Docker Compose example now uses a read-only root filesystem, drops unnecessary capabilities, and enables no-new-privileges. Sunshine connections require a trusted CA or certificate pin; published images also carry signed provenance and SPDX SBOM attestations.
  - **Action required:** Configure MOONLIGHT_TLS_CA_FILE or MOONLIGHT_TLS_FINGERPRINT, or explicitly opt in to insecure TLS on a trusted LAN.
- **Integration:** SeerrNG can now use its own integration-only key. Concurrent submissions are deduplicated, request bodies and workers are bounded, and plugin operations stop when seccomp is unavailable unless an operator explicitly opts out.

## [0.12.3] - 2026-10-01

### User-facing changes

#### Fixed

- **Setup:** The setup guide now recognizes every configured download client. Users installing ROMarrNG alone or alongside SeerrNG will see an accurate status instead of a permanent “not set up” message.
  - **Action required:** Update ROMarrNG to the new release.

## [0.12.2] - 2026-10-01

ROMarrNG can now bind to a configured network address with `ROMARR_HOST`. The
container continues to listen on all interfaces; the YunoHost package binds
only to localhost so requests pass through YunoHost's access controls.

## [0.12.1] - 2026-10-01

The optional LaunchBox plugin and its proof harness now target
`net10.0-windows`, matching LaunchBox 14 and newer. Building the plugin requires
the .NET 10 SDK and the nonredistributable LaunchBox API assembly from the
operator's installation. The XML import path remains available for older
LaunchBox versions.

## [0.12.0] - 2026-10-01

### Added

- Remote download path mappings can target one configured download client. This
  lets SABnzbd and torrent clients use different local paths for the same
  reported remote path; existing mappings still apply to every client.

### Changed

- The Unraid Community Applications icon now displays the NG badge, with a
  refreshed cache version.
- Container images now use Python 3.14.

### Security

- Hardened Steam profile URL validation against untrusted destinations and
  made request-target credential redaction linear while preventing log-line
  injection. Removed attacker-controlled values from sensitive log messages.
- Enabled Dependabot updates and dependency review automation.

## [0.11.1] - 2026-09-29

The Unraid Community Applications template now uses the ROMarrNG 0.11.1 icon
cache version, allowing an older blank icon response to refresh.

## [0.11.0] - 2026-09-29

ROMarrNG's SeerrNG catalog endpoint can return the exact day-precision release
date for a requested IGDB platform. When IGDB has no complete date for that
platform, the endpoint returns `null` instead of using the game's global first
release date. Malformed and out-of-range platform IDs are rejected.

## [0.10.1] - 2026-09-28

This maintenance release republishes the verified ROMarrNG 0.10.0 codebase
with a new versioned image. It includes no application behavior changes.

## [0.10.0] - 2026-09-28

First GitHub Release for the existing ROMarrNG tag history through `v0.9.0`.
This version packages the fork's SeerrNG integration and the accumulated
improvements listed below.

ROMarrNG's update check now follows the Snapetech release feed, and this
release's versioned image is `ghcr.io/snapetech/romarrng:0.10.0`.

### Added

- SeerrNG can search ROMarrNG's game catalog, track acquisition requests, and
  retrieve request-scoped game files. Complete game archive downloads can
  resume after an interrupted transfer.
- The IGDB catalog can be filtered by platform, genre, and release year, and
  SeerrNG requests retain their catalog game and selected platform identity.
- Operators can check Prowlarr's management API and enabled indexer feeds
  separately when diagnosing search failures; diagnostics omit credentials and
  feed URLs.
- PS4, PS5, Vita, Xbox One, and Xbox Series requests can use the existing
  acquisition workflow for supported packages or folder dumps. In SeerrNG,
  assign these systems to **Modern** before requesting them.
- The Unraid Community Applications listing now has a ROMarrNG icon and
  setup guidance for storage paths and support. The icon URL is versioned so
  Community Applications can refresh a previously cached blank result.

### Fixed

- Incomplete multi-file imports and failed latest imports no longer make a game
  appear available or owned; successful retries restore ownership.
- New main-branch image builds supersede older runs, while versioned builds do
  not replace the `latest` image.
