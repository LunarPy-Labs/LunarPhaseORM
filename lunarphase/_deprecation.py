"""Deprecation warnings for names that are kept only for compatibility."""
import warnings

#: The release that removes the deprecated names.
REMOVAL_VERSION = "1.0.0"


def warn_deprecated(name: str, reason: str) -> None:
    """Warn that ``name`` is deprecated, pointing at the code that used it."""
    warnings.warn(
        f"{name} is deprecated and will be removed in {REMOVAL_VERSION}; {reason}",
        DeprecationWarning,
        stacklevel=3,  # this function, the module __getattr__, then the caller
    )
