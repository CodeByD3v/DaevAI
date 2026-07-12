"""
Exception hierarchy so failures are handled by severity/category, not
caught generically. See docs/ARCHITECTURE.md §2.
"""


class DaevAIError(Exception):
    """Base class for all DaevAI-raised exceptions."""


class ConfigError(DaevAIError):
    """Invalid or missing configuration. Should fail fast at startup."""


class MarketDataError(DaevAIError):
    """Problem fetching or parsing exchange data (REST or WebSocket)."""


class RateLimitError(MarketDataError):
    """Binance rate limit hit. Caller should back off, not retry immediately."""


class RiskViolation(DaevAIError):
    """A signal was rejected by the Risk Service, or a live limit was breached."""


class ExecutionError(DaevAIError):
    """Order placement or fill tracking failed."""


class InsufficientDataError(DaevAIError):
    """Not enough historical/feature data to make a reliable decision."""
