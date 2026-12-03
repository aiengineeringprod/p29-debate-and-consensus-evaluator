"""Debater registry. Order is the order debaters speak in each round."""

from .base import DebaterSpec, build_messages, validate_position
from .proponent import SPEC as PROPONENT
from .skeptic import SPEC as SKEPTIC
from .verifier import SPEC as VERIFIER

DEBATERS: tuple[DebaterSpec, ...] = (PROPONENT, SKEPTIC, VERIFIER)
DEBATER_BY_NAME: dict[str, DebaterSpec] = {spec.name: spec for spec in DEBATERS}

__all__ = ["DEBATERS", "DEBATER_BY_NAME", "DebaterSpec", "build_messages", "validate_position"]
