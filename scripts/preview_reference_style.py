"""Run: python scripts/preview_reference_style.py [output-directory]."""
from pathlib import Path
import sys
from hw_engine import Handwriter, FONT_CJK


def preview(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, font in [('行书', 'XinYeNianTi.ttf'), ('清秀', 'QingYeHand.ttf'),
                       ('圆润', 'HuaYangHand.ttf')]:
        writer = Handwriter(page_w=1100, margin_l=65, margin_r=65,
                            seed=42, wrap_chars=24, font_scale=0.88,
                            line_gap=0.84, char_gap=1.04, weight=-1,
                            paper=(255, 255, 255),
                            cjk_font=str(Path(FONT_CJK).parent / font))
        writer.add('h', '一、分光计与角度测量')
        writer.add('t', '分光计主要由准直管、望远镜、载物台和刻度盘组成。测量前应先调节仪器，使光路清晰。')
        writer.add('t', '准直管用来产生平行光，望远镜用于观察像的位置。每次读数都应记录并检查。')
        writer.add('m', r'若两次读数为 $\theta$ 和 $\theta_1$，则转角为：')
        writer.add('f', r'$\phi=\frac{\theta+\theta_1}{2}-\frac{\theta_0+\theta_{01}}{2}$')
        writer.add('t', '在实际测量过程中，需要注意零点误差，重复测量后再计算平均值。')
        writer.add('h', '二、公式与误差分析')
        writer.add('f', r'$\bar{x}=\frac{1}{n}\sum_{i=1}^{n}x_i\quad\sigma=\sqrt{\frac{\sum_{i=1}^{n}(x_i-\bar{x})^2}{n-1}}$')
        writer.add('f', r'$I=\int_0^1\frac{x^2}{\sqrt{1+x^2}}\mathrm{d}x$')
        writer.add('t', '同一次记录保持统一的字风，字形和字距允许有自然的细小差异。')
        writer.render(str(directory / (name + '.png')))


if __name__ == '__main__':
    preview(sys.argv[1] if len(sys.argv) > 1 else 'reference-style-preview')
