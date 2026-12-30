# Independent coordinator admission review

Application revision `08007f70191634b7785339e034cf266b08c36d71`.
Native synthetic launcher tests ran from a fresh Git archive under
CPython 3.11.9 on Windows 10 build 26300.

```powershell
python -B -m pytest -p no:cacheprovider -q tests/test_p1d_deployment.py tests/test_p1d_runner.py -k 'deployment or power-preflight'
```

Native execution exited 0 with **3 passed, 27 deselected in 2.97 seconds**.
The original restricted tool sandbox attempt returned 2 passed, 1 failed
and 27 deselected in 4.24 seconds because Windows rejected creation of
the disposal-only test hard link with WinError 5. The approved native
rerun completed the hard-link and retained-root replacement assertions.
The same-path SQLite replacement assertion ran before that first link
failure. [Sandbox output](p1d-08007f7-launcher-audit.json) ·
[Native output](p1d-08007f7-launcher-audit-native.json)

At baseline `2e6361ae379b790a0d9e0777daf58a4e1b3c5ac7`, an independently
run startup-only synthetic probe accepted an unrelated existing SQLite
file and initialized a missing file. The fixture used an empty active
policy and invoked no research operations or source reads. The candidate
checks the separately pinned deployment record before admitting the
registry, refuses both replaced and hard-linked files and uses SQLite
`mode=rw` at runtime. The test spies on SQLite connection and verifies
wrong launcher paths and missing files never reach it. [Baseline probe](p1d_reviewed_registry_admission_probe.py) ·
[Baseline result](p1d_reviewed_registry_admission.json)

The actual frozen coordinator's registered-underpower test returns the
bounded denial before its source factory or one-shot consumption. The
fixture injects the typed planned-power result. Prior numerical and
coordinator development tests exercise the upstream evidence separately.
Synthetic enrollment remains distinct from official or real prospective
qualification.

Source review confirms the PostgreSQL query now constrains candles with
`mod(event_ms, :bar_ms) = 0` as well as the complete-candle bounds before
fetching payload. The new disposable native PostgreSQL fixture includes
an off-grid row within otherwise admissible bounds. The independent
launcher run did not execute that PostgreSQL fixture.

## Remaining deployment boundary

The active policy and deployment digests are trust roots supplied by the
owner-controlled launcher. They and the physical registry, SQLite
sidecars and parent directories require permissions excluding untrusted
writers. The launcher checks file identity around SQLite open but does
not protect against an actor permitted to rewrite owner pins, modify
the registry in place or repeatedly replace those directories. Such
privileges are outside the specified enrolled-worker boundary. The source
predicate proof concerns what enters the enrolled cursor, not PostgreSQL
storage-page access while scanning the enrolled relation.

The candidate's `evaluate-frozen` CLI still constructs its coordinator
without an enrolled PostgreSQL provider. The configured snapshot command
has a separate provider setup path. The previous successful restricted
PostgreSQL synthetic release directly injected its permitted provider.
It did not demonstrate that an enrolled synthetic+TCP freeze can run
through the bound CLI. Source review places the lookup for a frozen
provider after durable one-shot consumption, so missing provider setup
can spend the freeze before failing. Closing the integrated path requires
validating the enrolled provider's metadata before consumption and
opening its connection only after the authorized frozen lease exists.
Real protected access and official execution remain separate.
