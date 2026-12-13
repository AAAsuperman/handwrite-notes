# -*- coding: utf-8 -*-
"""截图公式识别：调用 SimpleTex 开放 API，把图片转 LaTeX。
只用标准库（urllib），不引入 requests，打包更小。
"""
import json
import urllib.request
import urllib.error
import uuid

# 标准模型：累计免费 500 次；轻量模型：latex_ocr_turbo 累计免费 50 次
API_URL = 'https://server.simpletex.cn/api/latex_ocr'


def ocr_image(image_bytes, token, filename='note.png'):
    """上传图片字节，返回 LaTeX 字符串。失败抛 RuntimeError（中文提示）。"""
    if not token or not token.strip():
        raise RuntimeError('还没填 token。请先到 simpletex.cn 注册，在开放平台复制你的 token 填进来。')
    boundary = '----wb' + uuid.uuid4().hex
    parts = []
    parts.append(('--%s\r\n' % boundary).encode())
    parts.append(('Content-Disposition: form-data; name="file"; filename="%s"\r\n'
                  % filename).encode('utf-8'))
    parts.append(b'Content-Type: image/png\r\n\r\n')
    parts.append(image_bytes)
    parts.append(b'\r\n')
    parts.append(('--%s--\r\n' % boundary).encode())
    body = b''.join(parts)

    req = urllib.request.Request(
        API_URL, data=body, method='POST',
        headers={
            'token': token.strip(),
            'Content-Type': 'multipart/form-data; boundary=%s' % boundary,
        })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError('token 不对（401），请检查是否复制完整。')
        if e.code == 402:
            raise RuntimeError('免费次数用完了或余额不足（402），请到 SimpleTex 开放平台查看额度。')
        if e.code == 429:
            raise RuntimeError('请求太频繁（429），稍等几秒再试。')
        raise RuntimeError('识别服务返回错误：HTTP %d' % e.code)
    except Exception as e:
        raise RuntimeError('连不上识别服务，请检查网络：' + str(e))

    if not data.get('status'):
        raise RuntimeError('识别失败：' + str(data.get('error', data)))
    res = data.get('res') or {}
    latex = res.get('latex', '')
    if not latex:
        raise RuntimeError('图片里没识别到公式，换一张清晰点的截图试试。')
    return latex


def latex_to_lines(latex):
    """把识别出的 LaTeX 转成引擎可渲染的 (kind, text) 列表。
    SimpleTex 常返回多行/环境，逐段拆成整行公式，去掉引擎不支持的环境标记。
    """
    import re
    s = latex.strip()
    s = s.replace('$$', '\n').replace('\\[', '\n').replace('\\]', '\n')
    s = s.replace('\\(', '').replace('\\)', '')
    # 环境（aligned/cases/matrix 等）拆行
    s = re.sub(r'\\begin\{[^}]*\}', '', s)
    s = re.sub(r'\\end\{[^}]*\}', '', s)
    s = s.replace('\\\\', '\n').replace('&', ' ')
    lines = []
    for raw in s.split('\n'):
        t = raw.strip()
        if not t:
            continue
        if not (t.startswith('$') and t.endswith('$')):
            t = '$' + t + '$'
        lines.append(('f', t))
    return lines or [('f', '$' + s + '$')]
