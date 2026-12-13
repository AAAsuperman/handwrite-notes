# -*- coding: utf-8 -*-
"""Validated, data-driven handwriting style profiles.

Profiles control the existing renderer. They do not claim to reproduce a
specific person's handwriting and do not include detection-evasion behavior.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping


PROFILE_DIR = Path(__file__).resolve().parent.parent / "profiles"
_PROFILE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def _finite_number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _pair(value: Any, name: str, default: tuple[float, float]) -> tuple[float, float]:
    if value is None:
        value = default
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{name} must contain exactly two numbers")
    low = _finite_number(value[0], f"{name}[0]")
    high = _finite_number(value[1], f"{name}[1]")
    if low > high:
        raise ValueError(f"{name} lower bound must not exceed upper bound")
    return low, high


@dataclass(frozen=True)
class WriterVariation:
    cjk_warp_px: float = 0.42
    latin_warp_px: float = 0.18
    scale_x: tuple[float, float] = (0.975, 1.025)
    scale_y: tuple[float, float] = (0.985, 1.015)
    ink_alpha: tuple[float, float] = (0.96, 1.0)
    line_slope: tuple[float, float] = (-0.0012, 0.0012)
    line_wave_px: float = 0.35
    glyph_x_jitter_px: tuple[float, float] = (-0.35, 0.35)
    glyph_y_jitter_px: tuple[float, float] = (-0.4, 0.4)
    cjk_spacing_jitter_px: tuple[float, float] = (-0.35, 0.45)
    formula_warp_px: float = 0.55

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "WriterVariation":
        defaults = cls()
        result = cls(
            cjk_warp_px=_finite_number(raw.get("cjk_warp_px", defaults.cjk_warp_px), "cjk_warp_px"),
            latin_warp_px=_finite_number(raw.get("latin_warp_px", defaults.latin_warp_px), "latin_warp_px"),
            scale_x=_pair(raw.get("scale_x"), "scale_x", defaults.scale_x),
            scale_y=_pair(raw.get("scale_y"), "scale_y", defaults.scale_y),
            ink_alpha=_pair(raw.get("ink_alpha"), "ink_alpha", defaults.ink_alpha),
            line_slope=_pair(raw.get("line_slope"), "line_slope", defaults.line_slope),
            line_wave_px=_finite_number(raw.get("line_wave_px", defaults.line_wave_px), "line_wave_px"),
            glyph_x_jitter_px=_pair(raw.get("glyph_x_jitter_px"), "glyph_x_jitter_px", defaults.glyph_x_jitter_px),
            glyph_y_jitter_px=_pair(raw.get("glyph_y_jitter_px"), "glyph_y_jitter_px", defaults.glyph_y_jitter_px),
            cjk_spacing_jitter_px=_pair(raw.get("cjk_spacing_jitter_px"), "cjk_spacing_jitter_px", defaults.cjk_spacing_jitter_px),
            formula_warp_px=_finite_number(raw.get("formula_warp_px", defaults.formula_warp_px), "formula_warp_px"),
        )
        for name in ("cjk_warp_px", "latin_warp_px", "line_wave_px", "formula_warp_px"):
            if getattr(result, name) < 0:
                raise ValueError(f"{name} must not be negative")
        for name in ("scale_x", "scale_y"):
            if min(getattr(result, name)) <= 0:
                raise ValueError(f"{name} values must be positive")
        if not (0.0 <= result.ink_alpha[0] <= result.ink_alpha[1] <= 1.0):
            raise ValueError("ink_alpha values must be within [0, 1]")
        return result


@dataclass(frozen=True)
class WriterProfile:
    id: str
    name: str
    description: str
    variation: WriterVariation

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "WriterProfile":
        if raw.get("schema_version") != 1:
            raise ValueError("unsupported writer profile schema_version")
        profile_id = str(raw.get("id", "")).strip()
        if not _PROFILE_ID.fullmatch(profile_id):
            raise ValueError("profile id may contain only letters, digits, '_' and '-'")
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ValueError("profile name must not be empty")
        description = str(raw.get("description", "")).strip()
        variation_raw = raw.get("variation", {})
        if not isinstance(variation_raw, Mapping):
            raise ValueError("variation must be an object")
        return cls(
            id=profile_id,
            name=name,
            description=description,
            variation=WriterVariation.from_mapping(variation_raw),
        )


@lru_cache(maxsize=32)
def load_profile(profile_id: str = "HN01") -> WriterProfile:
    """Load a profile JSON file from the repository's profiles directory."""
    if not _PROFILE_ID.fullmatch(profile_id):
        raise ValueError("invalid profile id")
    path = PROFILE_DIR / f"{profile_id}.json"
    if not path.is_file():
        available = ", ".join(list_profiles()) or "(none)"
        raise ValueError(f"unknown profile {profile_id!r}; available: {available}")
    with path.open("r", encoding="utf-8") as stream:
        raw = json.load(stream)
    profile = WriterProfile.from_mapping(raw)
    if profile.id != profile_id:
        raise ValueError(f"profile id mismatch: requested {profile_id}, file declares {profile.id}")
    return profile


def list_profiles() -> tuple[str, ...]:
    """Return available profile IDs in stable order."""
    if not PROFILE_DIR.is_dir():
        return ()
    return tuple(sorted(path.stem for path in PROFILE_DIR.glob("*.json")))


def get_profile(profile: str | WriterProfile | None = None) -> WriterProfile:
    if isinstance(profile, WriterProfile):
        return profile
    return load_profile(profile or "HN01")


def stable_seed(seed: int, *parts: object) -> int:
    """Derive a process-independent seed; never use Python's salted hash()."""
    payload = json.dumps(
        [int(seed), *(str(part) for part in parts)],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), "big")


def make_rng(seed: int, *parts: object) -> random.Random:
    """Create a deterministic independent random stream for a render component."""
    return random.Random(stable_seed(seed, *parts))
