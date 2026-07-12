"""
Composition root (Phase 0). Wires the platform layer explicitly --
no dependency-injection container, see docs/ARCHITECTURE.md §2.1.

Boot sequence: config -> database -> event bus -> (application
services, added from Phase 1 onward) -> clean shutdown in reverse.
"""
