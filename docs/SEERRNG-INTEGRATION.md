# SeerrNG integration API

ROMarrNG is a separate acquisition service with an authenticated API for
SeerrNG. SeerrNG owns catalog discovery, approval, and the user-facing request
workflow; ROMarrNG searches configured sources, hands releases to a download
client, imports files, and reports request status.
This guide is the route and payload reference. The
[upstream implementation report](UPSTREAM_IMPLEMENTATION_REPORT.md) explains
which fork changes feed this contract and links their verification evidence.

Use the generated **SeerrNG provider key** from ROMarrNG's Settings → General
page in SeerrNG's provider settings. It accepts `X-Api-Key` or
`Authorization: Bearer` and is limited to the integration routes under either
prefix. It cannot read settings or call the rest of ROMarrNG's admin API. The
main API key continues to work for existing setups; rotate the provider key
from the same page, or set `ROMARR_SEERRNG_API_KEY` to manage it in the
environment. The provider key is never accepted in a query string.

The canonical SeerrNG prefix is `/api/integration/seerrng/v1`. The legacy
`/api/v1/integration` routes remain available for existing clients. SeerrNG
checks `requestContractVersion` in the handshake, uses the legacy routes when
an older ROMarrNG omits that field, and refuses contract versions it does not
understand.

Integration request bodies are limited to 64 KiB. ROMarrNG rate-limits
integration calls to 120 requests per minute per client address. At most four
SeerrNG acquisitions run at once; when full, a new request receives `503` and
`Retry-After: 15` without creating a request row. Request creation and retry
are idempotent under concurrent calls, so one external ID cannot launch two
searches.

## Handshake and platforms

`GET /api/v1/integration/ping` reports `service: "ROMarrNG"`, the application
version, API and request-contract versions, and capabilities. Request contract
v2 adds the DAT catalog capability and stable DAT request identities while
remaining compatible with the existing v1 routes. The `catalog` capability is
true when an IGDB metadata provider with credentials is configured; catalog
requests return `503` when it is not configured. `datCatalog` is true when
ROMarrNG has loaded DAT entries to browse.

`GET /api/platforms` is the authoritative list of importable systems. Each
entry includes the stable `slug`, display name, aliases, directory layout,
media details, supported extensions, size limit, and playability information.
Use aliases to map catalog platform names to ROMarrNG slugs. SeerrNG decides
which systems are requestable and whether each belongs to Retro or Modern.
The same directory is served inside the integration scope at
`GET /api/integration/seerrng/v1/platforms` (legacy
`GET /api/v1/integration/platforms`), so the SeerrNG provider key can read it;
`/api/platforms` itself still requires the main key or a session.

The ROMarrNG browser UI uses the same bounded catalog handlers at
`/api/v1/catalog/...`. These aliases pass through the normal ROMarrNG session
or API-key gate; the browser never receives SeerrNG's integration credential.
Platform rows also include optional IGDB `generation` and `logoUrl` metadata.

`POST /api/v1/integration/library/lookup` accepts between 1 and 100
`{ "title": "...", "platform": "..." }` entries and returns whether those
games already exist in the configured library.

## Game catalog

The IGDB catalog endpoints use ROMarrNG's configured IGDB credentials. Catalog
game IDs are numeric IGDB IDs. Search and popular rows include a stable `id`
(`igdb-{id}`), `igdbId`, title, summary, cover URL, release date, platform
names and `{ id, name }` platform options, genres, rating, publishers,
developers, screenshots, and videos.

| Endpoint | Query | Response |
| --- | --- | --- |
| `GET /api/v1/integration/catalog/platforms` | — | IGDB platform `{ id, name, generation, logoUrl }` rows |
| `GET /api/v1/integration/catalog/search` | `q` required; `limit` 1–50, default 20; optional `platformIds` as comma-separated IDs, `genre`, `releaseYear` | Search result array |
| `GET /api/v1/integration/catalog/search-page` | Same as search, plus `cursor` (default `0`) | `{ results, nextCursor }`; cursor is the next IGDB offset or `null` |
| `GET /api/v1/integration/catalog/popular` | `limit` 1–50, default 20; optional `offset` (0–10000), `platformIds`, `genre`, `releaseYear` | Popular result array |
| `GET /api/v1/integration/catalog/popular-page` | Same as popular | `{ results, nextOffset }`; next offset is a number or `null` |
| `GET /api/v1/integration/catalog/games/{igdbId}` | Positive numeric IGDB ID; optional positive `platformId` | One catalog title; `404` if missing. With `platformId`, includes `platformReleaseDate` for that exact platform, or `null` if IGDB has no day-precision release date |

Genre filtering is case-insensitive. Release years must be between 1950 and
2200. Search cursors and popular offsets are bounded to keep catalog requests
finite. A failed upstream catalog request returns a generic error without
exposing provider credentials or request details. Platform release dates never
fall back to the game's global first-release date.

### DAT catalog

DAT browsing, platform counts, detail lookup, and acquisition use Media Management's
saved region mode and translation language policy. Strict mode omits disallowed regions.
The request retains its stable catalog key and display title while acquisition searches
the selected DAT variant. If that identity is no longer selected when dispatch runs,
the request fails rather than silently acquiring a different variant. `keep_both` remains
a Collections operation; the SeerrNG catalog exposes one selected identity per game.

Enabled Hub sources participate in these requests when a ROM Hub download client is
configured. Multiple external request IDs sharing one transfer receive independent
completion records and access to the same imported assets. Download IDs are scoped to
the configured client. Partial imports remain failed and are not exposed as deliverable.

When DAT files are loaded, the v2 contract exposes a preservation catalog that
does not require IGDB credentials. It reports the ROMarrNG systems it could
match and up to 100 unmatched DAT header names for operator review. Detection
uses declared platform names and aliases; ambiguous or unknown headers remain
unmatched rather than being assigned to a guessed system.

| Endpoint | Query | Response |
| --- | --- | --- |
| `GET /api/integration/seerrng/v1/catalog/dat/platforms` | — | `{ results: [{ slug, name, gameCount }], unmatchedDatNames }` |
| `GET /api/integration/seerrng/v1/catalog/dat/search-page` | `q` required; `limit` 1–50; optional `cursor` (bounded offset) and comma-separated `platformSlugs` | `{ results, nextCursor }` |
| `GET /api/integration/seerrng/v1/catalog/dat/browse-page` | `limit` 1–50; optional `offset` and comma-separated `platformSlugs` | `{ results, nextOffset }`, most widely released first (see below) |
| `GET /api/integration/seerrng/v1/catalog/dat/games/{catalogKey}` | Stable `dat-<sha256>` key | One DAT catalog title; `404` if it is no longer loaded |

DAT rows identify their source as `catalogProvider: "dat"` and include
`catalogId` as an opaque `dat-<sha256>` key, a platform slug option, DAT name
and version, the selected entry name, and variant count. The key is derived
from the normalized system slug, DAT name, and normalized title group; a DAT
version refresh does not change it. Entries use ROMarrNG's configured 1G1R
preferred regions and do not claim IGDB artwork, genre, rating, popularity, or
release-date metadata. Search matches titles. Browse, with no query, is the
nearest thing the DATs have to a popular list: titles with more retail dumps
(regions, revisions) first, then shorter titles, then alphabetical. Prototypes,
betas, demos, samples, kiosk and debug builds, pirate carts, BIOS and system
programs do not count as retail dumps. Titles with none, cheat devices, "N in
1" carts and the second and later discs of a set come after every other title.
Titles a DAT names only by a 16-hex title ID are left out of browse and search.

An operator can put the titles that actually sold first with a popularity
seed: a JSON file of titles per platform, with unit sales or a rank. Set
`ROMARR_POPULAR_SEED` to its path, or place it beside the `romarr` package as
`romarr/popular_seed.json` (an image can bake one in; `ROMARR_POPULAR_SEED=off`
ignores it). ROMarrNG ships none. Browse then lists the seeded titles of the
selected platforms first, most sales first, then ranked titles, then
everything else in the order above; a seeded title still never lifts a
non-retail or not-one-game title. A seed title matches the DAT title that
spells the same game: articles, punctuation, accents, "&"/"and", roman
numerals, "Version", a first-disc marker and long-vowel romanisation are
ignored, and the seed's `aliases` map covers names a DAT gives differently.
The format is in `romarr/popular_seed.py`. A missing or unreadable seed logs
one warning and leaves browse and search as without a seed. In search the
seed only breaks ties: within each match tier, seeded titles come first, in
the same seed order, ahead of titles with more variants. There are three match
tiers: the exact title, then titles where the query starts a word (the first or
a later one), then titles that hold it only inside a word.

`GET /catalog/dat/platforms` uses the same configured region preference as
browse and detail, so its game counts agree with the catalog SeerrNG can show.

## Submit and read requests

`POST /api/v1/integration/requests` accepts a stable caller-owned request ID:

```json
{
  "externalRequestId": "seerrng:request:123",
  "game": "Chrono Trigger",
  "platform": "snes",
  "identity": {
    "catalogProvider": "igdb",
    "catalogId": 1234,
    "platformId": 19
  }
}
```

`identity` is optional. For IGDB, `catalogProvider` is `igdb`, `catalogId` is a
positive IGDB ID, and `platformId` is the selected IGDB platform ID (or `0`
when the target has no catalog platform ID). For DAT, `catalogProvider` is
`dat`, `catalogKey` is the stable key returned by the DAT catalog, and
`platformSlug` is the selected ROMarrNG system. The title, platform and key
must resolve to the same loaded DAT entry. The request ID must contain 1 to
255 letters, digits, periods, underscores, colons, or hyphens; the title is
limited to 500 characters and the platform must resolve to a supported
ROMarrNG system. Invalid input returns `400`.

The first submission returns `202` while ROMarrNG processes the request. A
repeat submission with the same ID returns the existing record only when its
normalized title, ROMarrNG platform, and catalog identity match. Reusing an ID
for another game or platform returns `409`.

If ROMarrNG restarts while a request is still searching, it changes that row
to `failed` so SeerrNG can offer a deliberate retry. If the process stopped
during download-client handoff, the separate confirmation requirement below
still applies because a transfer may already exist.

`GET /api/v1/integration/requests/{externalRequestId}` returns status, title,
platform, catalog identity when present, whether imported files can be
delivered, a safe failure message, and available `actions.retry` and
`actions.cancel` flags. V2 also returns `stage`, nullable `percent`, and a
stable `failureCode`. ROMarrNG currently reports `percent: null` because its
acquisition pipeline does not have a truthful percentage to share. Failure
messages are generic; the request status response never includes local asset
paths. Status values include `searching`, `downloading`, `available`,
`failed`, and `cancelled`.

## Patch catalogue and patch requests

The handshake reports `capabilities.patchCatalog: true` when the patch catalogue is available. `GET /patches/search` accepts `q`, `platform`, `kind` (`translation`, `hack`, `improvement`), `language`, `completeOnly`, `catalogKey`, `limit`, and `cursor`, and returns projects with `versions[]`, `status`, optional `completeness`, and `base.available` per version. Download addresses are never returned.

`POST /requests` accepts `selection: { "kind": "patch", "projectId", "versionId", "keepOriginal" }`. The request is available only when the patched file exists; the base game alone never completes it. Status adds `selection.state` (`pending`, `preparing`, `prepared`, `failed`) and these failure codes: `BASE_MISSING`, `BASE_MISMATCH`, `BASE_UNSUPPORTED`, `PATCH_UNREACHABLE`, `PATCH_CORRUPT`, `PATCH_FORMAT`, `PATCH_UNKNOWN`, `PATCH_FAILED`. Catalogue format and behaviour: [patch-catalogue.md](./patch-catalogue.md).

## Retry and cancel

`POST /api/v1/integration/requests/{externalRequestId}/retry` retries a failed
request using its existing ID. Active or already available requests return
their current status. Cancelled requests cannot be retried. If the server
restarted during downloader handoff, first check the download client's queue
and history; retry only after confirming no matching transfer exists, and send:

```json
{ "confirmNoExistingDownload": true }
```

`POST /api/v1/integration/requests/{externalRequestId}/cancel` cancels a request
before ROMarrNG hands it to a downloader. Once a transfer is active, ROMarrNG
returns `409`; cancel it in the download client. An uncertain handoff also
requires explicit confirmation that no matching transfer exists.

## List and stream imported files

`GET /api/v1/integration/requests/{externalRequestId}/assets` lists files from
successful imports that still resolve beneath the configured library root.
The response includes opaque asset IDs, display names, sizes, and whether a
multi-file bundle is available. It does not expose filesystem paths.

Each asset also carries `datVerified` when the handshake reports the
`assetDatVerification` capability: `true` when the imported file's hash
matches the loaded DAT, `false` when it was hashed but is not in the DAT
(homebrew, hacks, translations, or dumps newer than the DAT), and `null` when
ROMarrNG never hashed it (for example a multi-file bundle, or an import made
without DATs loaded). Bad dumps are refused at import unless forced, so they do
not normally appear here.

`GET /api/v1/integration/requests/{externalRequestId}/assets/{assetId}` streams
an imported file or supported bundle. ROMarrNG checks the request and asset
again before opening it, refuses missing files and paths outside the configured
library root, and supports byte-range requests for resumable downloads.

SeerrNG should authorize access to its own request before calling either asset
endpoint, then proxy the stream without buffering the entire file. ROMarrNG
credentials and local paths stay server-side.

## Prowlarr diagnostics

`POST /api/v1/indexer/diagnose` separately checks Prowlarr's management API
and runs a bounded one-result search through each enabled torrent or usenet
feed. Results include the feed HTTP status, disabled-until time, and recent
failure detail when Prowlarr reports one. API keys and feed URLs are removed
from diagnostics. The Indexers page exposes the same check with per-indexer
results, which helps distinguish an invalid Prowlarr API key from an indexer
feed returning `401 Unauthorized`.

## Contract verification

The HTTP-level tests cover the authenticated handshake, DAT catalog browsing,
stable request identities, idempotent concurrent submission, rate and work
limits, and request-scoped asset responses in
[`tests/test_auth_http.py`](../tests/test_auth_http.py). DAT matching and its
saved region policy are covered in
[`tests/test_dat_catalog.py`](../tests/test_dat_catalog.py); request asset
ownership and persistence are covered in
[`tests/test_recent_consoles.py`](../tests/test_recent_consoles.py) and
[`tests/test_store.py`](../tests/test_store.py). The packaged proof exercises
two SeerrNG requests sharing one Hub transfer, then verifies that both can
stream the exact imported bytes:
[`scripts/prove_upstream_acquisition.py`](../scripts/prove_upstream_acquisition.py).
