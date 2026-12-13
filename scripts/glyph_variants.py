# -*- coding: utf-8 -*-
"""Deterministic selection of authored glyph variants.

The selector is intentionally asset-agnostic: future HN handwriting packs may
provide raster/vector glyph assets, while the current font-outline renderer
continues to work unchanged when no variants are installed.
"""
from __future__ import annotations

from typing import Generic, Mapping, Sequence, TypeVar

T = TypeVar("T")


class GlyphVariantSelector(Generic[T]):
    """Choose a glyph variant without repeating the previous variant for a glyph.

    Pass a dedicated random.Random instance (for example make_rng(seed, "glyphs"))
    to keep selection deterministic and independent from page layout randomness.
    """

    def __init__(self, catalog: Mapping[str, Sequence[T]]):
        normalized: dict[str, tuple[T, ...]] = {}
        for glyph, variants in catalog.items():
            if not isinstance(glyph, str) or not glyph:
                raise ValueError("glyph keys must be non-empty strings")
            items = tuple(variants)
            if items:
                normalized[glyph] = items
        self._catalog = normalized
        self._last_index: dict[str, int] = {}

    def has_variants(self, glyph: str) -> bool:
        return bool(self._catalog.get(glyph))

    def variant_count(self, glyph: str) -> int:
        return len(self._catalog.get(glyph, ()))

    def choose(self, glyph: str, rng) -> T | None:
        """Return a variant, or None when the glyph has no authored variants."""
        variants = self._catalog.get(glyph, ())
        if not variants:
            return None
        if len(variants) == 1:
            self._last_index[glyph] = 0
            return variants[0]

        previous = self._last_index.get(glyph)
        candidates = [index for index in range(len(variants)) if index != previous]
        chosen_index = candidates[rng.randrange(len(candidates))]
        self._last_index[glyph] = chosen_index
        return variants[chosen_index]

    def reset(self) -> None:
        """Clear repeat history before starting a new document."""
        self._last_index.clear()
