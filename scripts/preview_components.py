"""Run: python scripts/preview_components.py [output.png]."""
import random
import sys
from PIL import Image, ImageDraw, ImageFont
import hw_engine as he
from component_writing import vary_components


def preview(destination):
    page = Image.new('RGB', (1380, 590), he.PAPER)
    draw = ImageDraw.Draw(page)
    font = ImageFont.truetype(he.FONT_CJK, 31)
    for column, experimental in enumerate((False, True)):
        left = column * 690
        draw.text((left + 25, 15), '部件独立变化（实验）' if experimental else '当前默认效果',
                  fill=(38, 61, 88), font=font)
        rng = random.Random(42)
        for row, ch in enumerate('概率函数'):
            for index in range(7):
                if experimental:
                    a = he.char_alpha(ch, 72, rng, jitter=False)
                    a = vary_components(a, rng)
                else:
                    a = he.char_alpha(ch, 72, rng)
                he.paste(page, a, left + 25 + index * 94, 90 + row * 122)
    page.save(destination)


if __name__ == '__main__':
    preview(sys.argv[1] if len(sys.argv) > 1 else 'component-comparison.png')
