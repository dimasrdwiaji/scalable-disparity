"""
End-to-end orchestration of the Stage 3 and Stage 4 pipelines for any region config.
"""

from .stage3 import run_stage3
from .stage4 import compute_stage4_composites, compute_stage4_inequality, run_stage4

__all__ = [
    "compute_stage4_composites",
    "compute_stage4_inequality",
    "run_stage3",
    "run_stage4",
]
