"""Custom exception hierarchy for ytm-organiser.

Every error the tool raises inherits from :class:`YTMOrganiserError` so the
CLI's top-level handler can render them with Rich and return appropriate
exit codes without catching ``Exception``.

The hierarchy is shallow on purpose. Add a new subclass only when a caller
genuinely needs to react to the kind of failure (e.g. retry on
``RateLimitedError``); for one-off failures, raise the existing parent with a
descriptive message.
"""

from __future__ import annotations


class YTMOrganiserError(Exception):
    """Base class for every exception raised by this package."""

    exit_code: int = 1


class ConfigError(YTMOrganiserError):
    """A configuration or rules-file problem the user can fix.

    Examples: missing ``rules.yaml``, YAML syntax error, schema validation
    failure. Raised with a message that already includes enough context for
    the user to act on it.
    """

    exit_code = 2


class AuthError(YTMOrganiserError):
    """OAuth credentials are missing, invalid, or refused by the server."""

    exit_code = 3


class YTMClientError(YTMOrganiserError):
    """A YouTube Music API call failed in a way the wrapper couldn't recover from.

    Wraps the underlying :mod:`ytmusicapi` exception so callers don't need to
    import the third-party type.
    """

    exit_code = 4


class RateLimitedError(YTMClientError):
    """YouTube Music is throttling us. The wrapper will back off and retry.

    Reaches the CLI only when the per-run retry budget is exhausted.
    """

    exit_code = 5


class CacheError(YTMOrganiserError):
    """The local SQLite cache is missing, corrupt, or locked by another run."""

    exit_code = 6


class PlanError(YTMOrganiserError):
    """The planner cannot produce a valid sync plan.

    Examples: a playlist would exceed the 5000-track cap, ``--strict`` was
    set and stale rule IDs were found.
    """

    exit_code = 7


class BootstrapError(YTMOrganiserError):
    """The LLM bootstrap workflow failed.

    Examples: API key missing, validation-retry budget exhausted, network
    failure during the call.
    """

    exit_code = 8
