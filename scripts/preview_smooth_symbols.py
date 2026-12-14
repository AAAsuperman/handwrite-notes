"""Generate the current pen-symbol study: python scripts/preview_smooth_symbols.py."""
import random
from PIL import Image, ImageDraw, ImageFont
import hw_engine as he
import hw_formula as hf

page = Image.new('RGB', (1200, 640), (255,255,255))
draw = ImageDraw.Draw(page)
draw.text((35, 15), '流畅笔画试样：运算符与复杂公式',
          font=ImageFont.truetype(he.FONT_CJK, 32), fill=(30,30,30))
formulas = [r'$x+x-x=2\times x\quad x\approx y\quad x\leq y\quad x\to y$',
            r'$\phi=\frac{\theta+\theta_1}{2}-\frac{\theta_0+\theta_{01}}{2}$',
            r'$\sigma=\sqrt{\frac{\sum_{i=1}^{n}(x_i-\bar{x})^2}{n-1}}$',
            r'$I=\int_0^1\frac{x^2+1}{\sqrt{1+x^2}}\mathrm{d}x$']
for index, tex in enumerate(formulas):
    a = hf.render_formula(tex, 23, random.Random(42))
    he.paste(page, a, 40, 85 + index*133)
page.save('smooth-symbols.png')
