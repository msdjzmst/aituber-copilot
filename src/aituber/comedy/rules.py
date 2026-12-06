from __future__ import annotations

from enum import Enum


class ComedyMode(str, Enum):
    ASSIST = "assist"
    COMEDY_LIGHT = "comedy_light"
    COMEDY_PLAY = "comedy_play"
    NO_COMEDY = "no_comedy"


def can_use_comedy(mode: ComedyMode | str) -> bool:
    return str(mode) in {ComedyMode.COMEDY_LIGHT.value, ComedyMode.COMEDY_PLAY.value}
