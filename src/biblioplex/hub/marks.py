"""The 56 spots and four strokes of the printed stencil, as data."""

from __future__ import annotations

from collections.abc import Iterable

# Clockwise from spot 1; copied from `wheel()` in docs/sleeve-kit/generate.py.
_RING = """
W WB WB WUBG WU WU WUR WUR WUB WUB U UR UR WUBR UB UB UBG UBG UBR UBR B BG BG C C C UBRG
BR BR WBR WBR WUBRG WUBRG WUBRG BRG BRG R WR WR URG URG RG RG WBRG WRG WRG G UG UG WBG
WBG WG WG WURG WUG WUG
"""
RING: tuple[str, ...] = tuple(_RING.split())
STROKES: tuple[str, ...] = ("|", "—", "(", ")")


def identity(colours: Iterable[str]) -> str:
    found = set(colours)
    return "".join(c for c in "WUBRG" if c in found) or "C"


def suggest(colour_identity: str, taken: set[tuple[int, str]]) -> tuple[int, str] | None:
    """First free mark of the identity, else of the nearest spot. None when all 224 are used."""
    own = [i for i, name in enumerate(RING) if name == colour_identity]

    def distance(i: int) -> int:
        return min(min((i - j) % 56, (j - i) % 56) for j in own)

    others = sorted((i for i in range(56) if i not in own), key=lambda i: (distance(i), i))
    for group in ([own], [[i] for i in others]):
        for spots in group:
            for stroke in STROKES:
                for i in spots:
                    if (i + 1, stroke) not in taken:
                        return i + 1, stroke
    return None
