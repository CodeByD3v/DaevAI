"""
Layered application configuration (base -> environment -> secrets).
Built on pydantic-settings; validated at import/startup so a bad config
fails fast instead of surfacing mid-trade. See docs/ARCHITECTURE.md §2.
"""
