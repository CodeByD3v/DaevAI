# F05 server operational evidence (owner-reported, artifacts pending)

Status: PARTIAL. Values below are what the owner pasted from the server into the working session. They were not independently verified by the author of this record, and raw output files are not attached. Fields marked PENDING need the original artifact.

| Item | Reported value | Observed (UTC) | Source / artifact |
|---|---|---|---|
| Release deployed | main `d20e82d84e3b85446ea87f8e49685213eb8c305b` from a release tarball | 2026-12-11 16:05 | `VERSION`, `collection_runs.code_version`; archive SHA-256 verified with `sha256sum -c` (checksum value PENDING) |
| Restart | service restarted 2026-12-11 16:05:12 | 2026-12-11 | journal (output PENDING) |
| Service state | active, NRestarts=0 | 2026-12-12 morning | `daevai-status` / systemctl (output PENDING) |
| Health | OK, 6 services; paper trading 0 degraded | 2026-12-12 | `daevai-status` (output PENDING) |
| Errors | 0 error-level log lines since restart | 2026-12-12 | journalctl with an absolute `--since` (output PENDING); an earlier query with an invalid `--since` was discarded |
| Ledger | restored and saved: 9,354.41 / 10 positions (16:05:13), 9,355.57 / 10 (02:00 on 12-12) | see left | paper ledger log lines (PENDING) |
| Alembic head | `d7e2b4f9a601` | 2026-12-12 | backtest manifest `database_schema_revisions` |
| Disk | 404 GB used of 774 GB (53%), database 396 GB | 2026-12-13 19:04 IST | `df` / database size (output PENDING) |
| Memory | see Investigation M01 | 2026-12-13 | cron CSV (PENDING) |

Not done: backup readability check, restore rehearsal (owner deferred), rollback test, ARM resource trace. No paper exit has occurred since the restart, so the new `paper_exchange.position_closed` log line has not been seen live.

Evidence class: OWNER-REPORTED. Nothing in this record is an independently verified fact; no secrets, keys or connection strings are recorded here. Revisions: audited `d3745d2`, reported deployed `d20e82d`.
