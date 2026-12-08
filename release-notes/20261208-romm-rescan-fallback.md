---
category: fixed
audience: operators
area: romm
action: none
breaking: false
---
Post-import rescans now work on RomM 5.4.1. When `scan_library` is scheduled-only and refuses a manual run, ROMarrNG falls back to RomM's dedicated `/api/tasks/scan` endpoint, passing the platform through, instead of logging a rejected rescan.
