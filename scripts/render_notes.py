# -*- coding: utf-8 -*-
"""手写笔记渲染入口。

用法：
  python3.11 render_notes.py spec.py  out.jpg            # spec.py 里定义 LINES
  python3.11 render_notes.py spec.json out.jpg           # JSON: [["h","题号"],["t","文字"],...]
  python3.11 render_notes.py spec.py  out.jpg --seed 21 --width 1650 --wrap 26

spec.py 写法：
  LINES = [
      ('h', '4-4 1.'),
      ('t', '解：设第 i 次掷骰子的点数为 X₁，则 X = X₁+X₂+X₃+X₄'),
      ('m', '由切比雪夫不等式，$P(|X-14|<4)\\geq 1-\\frac{D(X)}{4^2}$'),
      ('f', '$E(X)=14,\\quad D(X)=4\\times\\frac{35}{12}=\\frac{35}{3}$'),
      ('gap', ''),
  ]
"""
import os, sys, json, argparse, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from hw_engine import Handwriter
from writer_profile import list_profiles


def load_spec(path):
    if path.endswith('.json'):
        return [tuple(x) for x in json.load(open(path, encoding='utf-8'))]
    spec = importlib.util.spec_from_file_location('hw_spec', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.LINES)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('spec')
    ap.add_argument('out')
    ap.add_argument('--seed', type=int, default=21)
    ap.add_argument('--width', type=int, default=1650)
    ap.add_argument('--margin-l', type=int, default=120)
    ap.add_argument('--margin-r', type=int, default=100)
    ap.add_argument('--wrap', type=int, default=26, help='每行最多字数（仅对 t 行生效）')
    ap.add_argument('--profile', default='HN01', choices=list_profiles(),
                    help='手写风格配置 ID（默认：HN01）')
    a = ap.parse_args()

    lines = load_spec(a.spec)
    hw = Handwriter(page_w=a.width, margin_l=a.margin_l, margin_r=a.margin_r,
                    seed=a.seed, wrap_chars=a.wrap, profile=a.profile)
    for kind, text in lines:
        hw.add(kind, text)
    size = hw.render(a.out)
    print(f'输出: {a.out} {size[0]}x{size[1]}  seed={a.seed}  profile={a.profile}')


if __name__ == '__main__':
    main()
