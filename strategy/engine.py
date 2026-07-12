"""
Strategy Engine: pluggable strategy implementations (EMAStrategy,
BreakoutStrategy, ...) called by strategy_service.py. Orchestration
(event subscription) stays in the service; strategy logic lives here
so it's testable without the event bus. See docs/ARCHITECTURE.md §5.
"""
