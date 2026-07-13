"""
SQLAlchemy ORM models (storage layer). Empty until Phase 2 -- Historical
Data Store -- defines the actual tables (candles, trades, funding_rates,
open_interest, signals, features, orders, positions, executions,
decision_audit, model_registry). See docs/ROADMAP.md Phase 2 and
docs/ARCHITECTURE.md §7.

Every model here extends core.database.Base so Alembic's autogenerate
picks it up automatically -- this file just needs to be imported
(storage/migrations/env.py already does this).
"""
