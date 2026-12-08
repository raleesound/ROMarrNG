---
category: fixed
audience: users
area: catalog
action: none
breaking: false
---
IGDB catalogue text search no longer fails with HTTP 406. Queries keep IGDB's relevance order and apply the main-game, platform and year filters locally instead of combining `search` with `sort` or `where`, which IGDB rejects.
