"""CiteGuard: Free, open-source citation hallucination verifier and format cleaner."""

__version__ = "1.0.0"

from .models import (
    CitationEntry,
    FieldDiff,
    VerificationReport,
    VerificationResult,
    VerificationStatus,
)

__all__ = [
    "__version__",
    "CitationEntry",
    "FieldDiff",
    "VerificationReport",
    "VerificationResult",
    "VerificationStatus",
]
