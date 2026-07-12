"""
The event bus: typed, async, in-process pub/sub for v1 (no middleware,
replay, or DLQ yet -- see docs/ARCHITECTURE.md §2.3 for why those are
deferred). Also home to the base Event schema every event type extends.
"""
