# Collector memory investigation M01 (registered, not started)

Status: PENDING. Defined in doc 13 section 4 (Investigation M01).

Observed so far (owner-reported): RSS about 100 MB right after the 2026-12-11 16:05 UTC restart, 682 MB after about 45.5 h (about 13 MB/h average); 428 MB available and 362 MB swap in use on the 2 GB host at 2026-12-13 19:04 IST. A cron job appends RSS every 10 minutes to `/home/ubuntu/backups/rss_daevai.csv`. The CSV has not been attached or analysed.

Sampling method: RSS only (cron, 10 min). PSS/USS, `tracemalloc`, object counts and queue/task sizes: not collected.

Hypotheses (none tested): bounded cache growth; queued workload or backpressure; asyncio task or subscription accumulation across reconnects; recovery-window or aggregator cardinality; allocator retention; a genuine leak. `_funding_done` is considered unlikely to account for it alone, not quantified.

Acceptance: growth classified, and stable memory shown under a representative workload, before operational qualification is declared. Any in-process diagnostic needs the owner's approval first.

Evidence class: OWNER-REPORTED observation plus a design plan (doc 13 Investigation M01). No profiling has been run and no root cause is claimed. No secrets recorded.
