# IR27 two-market snapshot byte oracle

Passed at `537b14757d5ea89e191e6ac9a220be617a535e02` on CPython 3.11.9.
The literal bytes exercise independently assigned market IDs, exact decimal text,
binary64 and signed-zero round trips, nullable fields, invalid version clocks, row
limits, malformed UTF-8, duplicate fields and physical ordering. The temporary
fixture contains synthetic inputs only. Copy the code to a temporary file and run
with the project interpreter and repository on `PYTHONPATH`.

```python
"""Independent byte examples for two market IDs and malformed JSONL rows."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from research.contracts import BAR_MS, MAX_RECORD_BYTES, ReadWindow, ResearchError, Span
from research.datasets import SourceRow, _decode_row, _read_lines

W = BAR_MS
windows = ReadWindow(family="trade", event=Span(start=0, end=W), evidence=Span(start=0, end=2 * W))
ids = {"AAA": 0, "BBB": 1}
data = ("100.0010", 103.5, 99.5, 100.25, -0.0, 0, None, None, 1, "COMPLETE", 1, 1, "proof", False, None, None)
rows = tuple(SourceRow("trade", market, 0, "candle", "row", W, W, W, "clock", data) for market in ids)
suffix = b',0,0,"row",14400000,14400000,14400000,"clock","100.0010",103.5,99.5,100.25,-0.0,0,null,null,1,"COMPLETE",1,1,"proof",false,null,null]}\n'
golden = (b'{"v":[0' + suffix, b'{"v":[1' + suffix)


def rejects(reason, call):
    try:
        call()
    except ResearchError as exc:
        assert exc.reason == reason, exc.reason
    else:
        raise AssertionError(f"expected {reason}")


for market_id, original in enumerate(rows):
    original.verify(windows, ids)
    assert original.encode(market_id) == golden[market_id]
    admitted = _decode_row(golden[market_id], windows, tuple(ids), ids)
    assert admitted.symbol == original.symbol and admitted.payload[0] == "100.0010"
    assert admitted.payload[1].hex() == "0x1.9e00000000000p+6"
    assert admitted.payload[4].hex() == "-0x0.0p+0"
    assert admitted.encode(market_id) == golden[market_id]
for malformed in (golden[0].replace(b"-0.0", b"NaN"), b'{"v":[],' + golden[0][1:],
                  golden[0].replace(b"clock", bytes([0xff])), b" " + golden[0]):
    rejects("snapshot_integrity", lambda: _decode_row(malformed, windows, tuple(ids), ids))
rejects("source_version_unproved", lambda: replace(rows[0], received_ms=None).verify(windows, ids))
rejects("invalid_record", lambda: replace(rows[0], payload=(*data[:8], True, *data[9:])).verify(windows, ids))
with TemporaryDirectory() as temp:
    path = Path(temp) / "rows.jsonl"
    path.write_bytes(golden[0] + golden[1])
    assert list(_read_lines(path, windows, tuple(ids))) == list(rows)
    for malformed in (golden[1] + golden[0], golden[0] * 2, b" " * (MAX_RECORD_BYTES + 1)):
        path.write_bytes(malformed)
        rejects("snapshot_integrity", lambda: tuple(_read_lines(path, windows, tuple(ids))))
print("2 independent market records, UTF-8, ordering, size, duplicate and finite guards")
```
