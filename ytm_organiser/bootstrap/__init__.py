"""LLM-driven first-time setup.

Hands a compact representation of the user's YTM library to Claude with
prompt caching, asks for a draft :file:`rules.yaml`, and writes the proposal
to the cache directory for review before adoption.
"""

from ytm_organiser.bootstrap.prompt import (
    LIBRARY_SECTION_HEADER,
    SYSTEM_PROMPT,
    user_instruction_section,
)
from ytm_organiser.bootstrap.runner import (
    BootstrapResult,
    run_bootstrap,
    serialise_library,
)

__all__ = [
    "LIBRARY_SECTION_HEADER",
    "SYSTEM_PROMPT",
    "BootstrapResult",
    "run_bootstrap",
    "serialise_library",
    "user_instruction_section",
]
