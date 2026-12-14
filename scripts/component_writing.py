"""Experimental ink-component layout, independent of the default renderer.

Connected ink regions are not assumed to be semantic radicals or pen strokes.
We retain their outlines but vary their relative placement and proportions.
This is an experiment, not a source of genuinely new handwritten glyphs.
"""
import cv2
import numpy as np


def vary_components(alpha, rng):
    """Keep canvas and source intact; independently move each ink region.

    Very small marks keep their outline. Each transformed region is constrained
    to the canvas. Thin mathematical structure should use the default renderer;
    this experiment is intended for body text only.
    """
    if alpha.ndim != 2:
        raise ValueError('Expected a two-dimensional ink mask')
    h, w = alpha.shape
    binary = (alpha > 0.15).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    if count <= 1:
        return alpha.copy()
    result = np.zeros_like(alpha)
    for label in range(1, count):
        x, y, width, height, area = stats[label]
        # Include antialiasing around the component, excluding other ink.
        mask = cv2.dilate((labels == label).astype(np.uint8),
                          np.ones((3, 3), np.uint8)).astype(bool)
        mask &= (labels == 0) | (labels == label)
        source = np.where(mask, alpha, 0).astype(np.float32)
        if area < 4:
            np.maximum(result, source, out=result)
            continue
        sx, sy = rng.uniform(0.91, 1.06), rng.uniform(0.93, 1.05)
        # Individual components can lean differently without rotating the word.
        shear = rng.uniform(-0.06, 0.06)
        cx, cy = x + (width - 1) / 2, y + (height - 1) / 2
        dx = rng.uniform(-0.025, 0.025) * w
        dy = rng.uniform(-0.025, 0.025) * h
        transform = np.array([[sx, shear, cx * (1-sx) - shear*cy + dx],
                              [0, sy, cy * (1-sy) + dy]], np.float32)
        # Translate transformed bounds back into the canvas before sampling.
        corners = np.array([[x-1, y-1, 1], [x+width, y-1, 1],
                            [x-1, y+height, 1], [x+width, y+height, 1]])
        bounds = corners @ transform.T
        for axis, extent in enumerate((w, h)):
            low, high = bounds[:, axis].min(), bounds[:, axis].max()
            if low < 0:
                transform[axis, 2] -= low
            elif high > extent - 1:
                transform[axis, 2] -= high - extent + 1
        moved = cv2.warpAffine(source, transform, (w, h),
                               flags=cv2.INTER_LINEAR, borderValue=0)
        np.maximum(result, moved, out=result)
    # Reject damaging layouts rather than silently losing a small component.
    mass = float(alpha.sum())
    if result.sum() < mass * 0.80 or result.sum() > mass * 1.20:
        return alpha.copy()
    return np.clip(result, 0, 1)
