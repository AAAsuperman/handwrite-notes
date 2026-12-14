# -*- coding: utf-8 -*-
"""从手写体 TTF 里提取"笔画骨架"，替代印刷楷体的骨架。

为什么：汉字笔画数据（hanzi-writer-data）来自印刷楷体，骨架就是印刷结构，
再怎么抖动都像字体。用你自己的手写字体（青叶、华阳、悠哉…）做骨架，
字形本身就带手写的连笔和比例，再叠笔压，才像真的。

实现：
  1. PIL 渲染字形 -> 二值图
  2. Zhang-Suen 细化 -> 单像素骨架
  3. 沿骨架追踪成折线（端点/交叉点断开）
  4. Ramer-Douglas-Peucker 简化 -> em 坐标
"""
from __future__ import annotations

import json
import os
import pickle

import numpy as np
from PIL import Image, ImageDraw, ImageFont

CACHE = {}          # (font_path, ch, px) -> (strokes, adv)
DISK_DIR = None     # 可选：落盘缓存


def _normalize(p):
    return os.path.normcase(os.path.abspath(p))


def _thin(mask: np.ndarray, max_iter: int = 60) -> np.ndarray:
    """Zhang-Suen 细化，输入 0/1 二值图，返回 0/1 骨架。"""
    img = (mask > 0).astype(np.uint8)
    for _ in range(max_iter):
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1, mode="constant")
            P2 = p[:-2, 1:-1]
            P3 = p[:-2, 2:]
            P4 = p[1:-1, 2:]
            P5 = p[2:, 2:]
            P6 = p[2:, 1:-1]
            P7 = p[2:, :-2]
            P8 = p[1:-1, :-2]
            P9 = p[:-2, :-2]
            nb = P2 + P3 + P4 + P5 + P6 + P7 + P8 + P9
            seq = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
            trans = np.zeros_like(img, dtype=np.int16)
            for a, b in zip(seq[:-1], seq[1:]):
                trans += ((a == 0) & (b == 1)).astype(np.int16)
            if step == 0:
                cond = ((img == 1) & (nb >= 2) & (nb <= 6) & (trans == 1)
                        & ((P2 * P4 * P6) == 0) & ((P4 * P6 * P8) == 0))
            else:
                cond = ((img == 1) & (nb >= 2) & (nb <= 6) & (trans == 1)
                        & ((P2 * P4 * P8) == 0) & ((P2 * P6 * P8) == 0))
            if cond.any():
                img[cond] = 0
                changed = True
        if not changed:
            break
    return img


def _neighbors(y, x):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            yield y + dy, x + dx


def _trace(skel: np.ndarray):
    """骨架 -> 折线列表（像素坐标，y 向下）。"""
    pts = set(map(tuple, np.argwhere(skel > 0)))
    if not pts:
        return []

    def degree(p):
        return sum((n in pts) for n in _neighbors(*p))

    deg = {p: degree(p) for p in pts}
    nodes = {p for p in pts if deg[p] != 2}      # 端点(1) 或交叉点(>=3)
    visited_edges = set()
    paths = []

    def walk(start, first):
        path = [start, first]
        prev, cur = start, first
        while cur not in nodes:
            nxt = None
            for n in _neighbors(*cur):
                if n in pts and n != prev:
                    nxt = n
                    break
            if nxt is None:
                break
            path.append(nxt)
            prev, cur = cur, nxt
            if len(path) > 20000:
                break
        return path

    for node in nodes:
        for n in _neighbors(*node):
            if n not in pts or (node, n) in visited_edges:
                continue
            path = walk(node, n)
            for a, b in zip(path[:-1], path[1:]):
                visited_edges.add((a, b))
                visited_edges.add((b, a))
            if len(path) >= 2:
                paths.append(path)

    # 剩下的闭环
    seen = set()
    for path in paths:
        seen.update(path)
    for p in pts - seen:
        if any((p, n) in visited_edges for n in _neighbors(*p) if n in pts):
            continue
        path = [p]
        prev, cur = None, p
        for _ in range(20000):
            nxt = None
            for n in _neighbors(*cur):
                if n in pts and n != prev:
                    nxt = n
                    break
            if nxt is None or nxt == p:
                break
            path.append(nxt)
            prev, cur = cur, nxt
        if len(path) >= 3:
            paths.append(path)
            for a, b in zip(path[:-1], path[1:]):
                visited_edges.add((a, b))
                visited_edges.add((b, a))
    return paths


def _rdp(points, eps=1.2):
    """Ramer-Douglas-Peucker 折线简化。"""
    if len(points) < 3:
        return points
    pts = np.asarray(points, dtype=np.float32)
    start, end = pts[0], pts[-1]
    line = end - start
    norm = np.hypot(*line)
    if norm < 1e-6:
        d = np.hypot(*(pts - start).T)
    else:
        d = np.abs(np.cross(line, pts - start)) / norm
    idx = int(np.argmax(d))
    if d[idx] > eps:
        left = _rdp(points[:idx + 1], eps)
        right = _rdp(points[idx:], eps)
        return left[:-1] + right
    return [points[0], points[-1]]


def skeleton_strokes(font_path: str, ch: str, px: int = 320):
    """返回 (strokes_em, adv_em)。strokes 是折线列表，坐标单位 em、原点在基线左端。"""
    key = (_normalize(font_path), ch, px)
    if key in CACHE:
        return CACHE[key]

    font = ImageFont.truetype(font_path, px)
    ascent, descent = font.getmetrics()
    pad = int(px * 0.4)
    W = int(px * 2.2)
    H = int(ascent + descent + pad * 2)
    img = Image.new("L", (W, H), 0)
    baseline_y = pad + ascent
    ImageDraw.Draw(img).text((pad, baseline_y), ch, font=font, fill=255, anchor="ls")

    mask = (np.array(img) > 110).astype(np.uint8)
    if mask.sum() == 0:
        CACHE[key] = (None, None)
        return CACHE[key]

    skel = _thin(mask)
    paths = _trace(skel)
    strokes = []
    for path in paths:
        if len(path) < 3:
            continue
        simple = _rdp([(float(x), float(y)) for y, x in path], eps=1.1)
        if len(simple) < 2:
            continue
        em = [[(x - pad) / px, (baseline_y - y) / px] for x, y in simple]
        strokes.append(em)

    # 归一化：手写字体字身宽度差异很大（青叶 1.4em），统一缩到 0.86em 左右
    if strokes:
        xs = [p[0] for st in strokes for p in st]
        ys = [p[1] for st in strokes for p in st]
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
        if w > 1e-6:
            k = min(0.86 / w, 0.98 / max(h, 1e-6))
            x_mid = (max(xs) + min(xs)) / 2
            strokes = [[[(p[0] - x_mid) * k + 0.43, p[1] * k] for p in st] for st in strokes]

    CACHE[key] = (strokes or None, 0.90)
    return CACHE[key]
