"""Small, dependency-free helpers for preparing Shipd Olympus task submissions.

Three pieces:

``validate``   checks a task bundle for the failures that stay silent until
               the platform rejects it (missing files, blank metadata, a test
               that can never fail, placeholders in the prompt, hard-coded
               local paths, committed secrets).
``length``     measures a trajectory's token length against the 256k
               requirement and reports the margin.
``packaging``  turns a bundle into the submission layout with a manifest of
               sha256 hashes, deterministically.
"""

__version__ = "0.1.0"

from .length import DEFAULT_MIN_TOKENS, measure_trajectory
from .packaging import package_bundle
from .validate import Finding, has_errors, validate_bundle

__all__ = [
    "__version__",
    "DEFAULT_MIN_TOKENS",
    "Finding",
    "has_errors",
    "measure_trajectory",
    "package_bundle",
    "validate_bundle",
]
