"""ytm-organiser: rules-driven YAML organiser for YouTube Music libraries.

The package is structured around a single principle: the planner is pure.
Everything that talks to YouTube Music (``ytm_client``, ``library``,
``executor``) sits at the edges; everything that decides what should happen
(``planner``, ``rules``) takes typed inputs and returns typed outputs with no
I/O. This keeps the decision logic exhaustively unit-testable.

See :doc:`docs/architecture.md` for the full module breakdown.
"""

# Use the OS's system trust store for HTTPS rather than the certifi bundle
# bundled with the requests / httpx libraries. This is what makes
# ytm-organiser work transparently behind corporate VPNs that do TLS
# inspection: any CA the OS already trusts (Keychain on macOS, the Windows
# store on Windows, /etc/ssl on Linux) is automatically honoured. Must run
# before any module creates an SSLContext.
import truststore as _truststore

_truststore.inject_into_ssl()
del _truststore

from importlib.metadata import PackageNotFoundError, version  # noqa: E402

try:
    __version__ = version("ytm-organiser")
except PackageNotFoundError:  # pragma: no cover - only when running from source pre-install
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
