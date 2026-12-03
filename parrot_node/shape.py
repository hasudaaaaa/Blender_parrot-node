# Parrot の形状計算と SVG パスの点列化（bpy に依存しない純 Python）
#
# 出典: https://github.com/saka-naname/pgomocha-psparrot  src/components/Parrot.jsx
# License: Apache-2.0（元リポジトリの LICENSE を参照）
#
# 元コードからの変更点:
#   - JSX の SVG テンプレートを Python の関数に書き直した（docs/parrot_shape_reference.js からの移植）
#   - sin/cos に amp（入力色の彩度 0〜1）を掛けた。amp=1 で元と同じ動き、amp=0 で中間姿勢のまま静止
#   - SVG パス文字列を折れ線（点列）に展開する処理を追加した
#
# viewBox は 0 0 480 480（y は下向き）。

import math
import re

VIEWBOX = 480.0


def _f(v):
    # JS の +v.toFixed(2) 相当
    return round(v + 0.0, 2)


def _num(v):
    # パス文字列に埋め込むための数値表記（JS の Number→String に近い形）
    v = _f(v)
    if v == int(v):
        return str(int(v))
    return repr(v)


def shape(hue, amp):
    """hue: 度（0〜360）, amp: 0〜1。

    戻り値: dict(body, line, nose = SVG パス文字列, eyeL, eyeR, eyeY = 数値)
    """
    R = math.pi / 180.0

    def sinD(d):
        return amp * math.sin(d * R)

    def cosD(d):
        return amp * math.cos(d * R)

    def m1(x):
        return x * (1 - (cosD(hue - 40) + 1) / 2.7)

    def m2(x, adj):
        return x + 65 * ((cosD(hue - 60) + 1) / 1.2) + adj * (cosD(hue - 60) + 1) / 0.7

    def m3(x):
        return x + 83 * ((cosD(hue - 55) + 1) / 1.2)

    def m4(x):
        return x * (1 - (cosD(hue - 40) + 1) / 3)

    def m5(x):
        return x * (1 - (cosD(hue - 40) + 1) / 30)

    def m6(x, adj):
        return x + adj * (cosD(hue - 60) + 1) * 0.15

    def m7(y):
        return y - abs(y) * (sinD(hue - 45) / 18)

    def m8(y):
        return y - 400 * (sinD(hue - 45) / 18)

    seg1_src = [
        (m1, -2.6, -2.9), (m1, -6.4, -7.1), (m1, -11.3, -12), (m1, -27.1, -27), (m1, -52.4, -41.3),
        (m1, -64.7, -48.7), (m1, -19, -11.4), (m1, -45.3, -29.2), (m1, -76, -57.3),
        (m4, 1.3, -7.3), (m4, 2.3, -15.6), (m4, 2.7, -24.7), (m4, 0.6, -15.7), (m4, 1.3, -29.5),
        (m4, -3, -40.6), (m4, -1.3, -4.7), (m4, -4, -12), (m4, -9.7, -19.4), (m4, -7.3, -9.5),
        (m4, -15.9, -14.4), (m4, -20.7, -16.7), (m4, -0.4, -2.2), (m4, -0.9, -4.4), (m4, -1.3, -6.7),
        (m4, -2.2, -10.8), (m4, -4.5, -21.5),
        (m5, -7, -31.9), (m4, -5.2, -9.2), (m5, -22.3, -36.8), (m5, -57.7, -51.4), (m5, -5.8, -2.4),
        (m5, -45.6, -18.2), (m5, -88, -0.7),
    ]
    seg1 = ' '.join(_num(fn(x)) + ' ' + _num(m7(y)) for fn, x, y in seg1_src)

    seg2_src = [(89.4, 13.8, 129.6), (75.6, 11.3, 143.9), (70, 11.3, 149.9),
                (58.2, 8.7, 162.4), (52, 8.7, 174.2), (43.3, 6.7, 190.5)]
    seg2 = ' '.join(_num(m2(x, adj)) + ' ' + _num(m8(y)) for x, adj, y in seg2_src)

    seg3_src = [
        (-6.7, 12.7, 12.7), (-13.8, 0, 28.3), (-20, 46.7, 46.7), (-1.9, -1.1, 1.1), (-6, -3.7, 3.7),
        (-9, -8.8, 8.8), (-3.4, -5.8, 5.8), (-3.4, -11.3, 11.3), (-3.3, -13.5, 13.5), (-0.1, -8.8, 8.8),
        (0.5, -19.3, 19.3), (2.5, -31, 31),
        (1.6, -9.1, 9.1), (3.7, -17.1, 17.1), (6, -24, 24), (2.4, -5.4, 5.4), (5, -9, 9.1),
        (7, -11.5, 11.5), (1.3, -1.6, 1.6), (2.3, -2.6, 2.6), (3.5, -4.5, 4.5), (2.3, -3.7, 3.7),
        (3, -7.4, 7.4), (3.3, -10, 10),
    ]
    seg3 = ' '.join(_num(m6(x, adj)) + ' ' + _num(m7(y)) for x, adj, y in seg3_src)

    right = _num(448 + sinD(hue - 40) * 20)
    body = ('M' + right + ' 430.5c' + seg1 + 'C' + seg2 + 'c' + seg3 + 'C'
            + _num(m2(10.1, 3)) + ' 380 ' + _num(m2(8, 2)) + ' 360 15 430.5H' + right + 'z')
    line = ('M' + _num(m2(32.8, 4.5)) + ' ' + _num(m8(350.6) * 0.98)
            + 'c21.9 22.2 42.9 35.2 54.4 39.5 8.9 3.3 18.6 5.4 18.6 5.4 5.6 1.2 10.6 1.9 14.5 2.4 '
              '4.2 0 11.9.5 19.5 5 2.5 1.5 4.5 3.1 6.1 4.6')
    nose = ('M' + _num(m3(181.7)) + ' ' + _num(m8(323.8))
            + 'c-.9-.3-1.7-.6-2.6-.9-2.2-1-4.2-2.3-5.9-3.9-4.3-5.8-8.4-12-11.9-18.3-5-8.8-9.3-18.2-12.7-27.8'
              '-1.8-12.2-2.8-24.6-3.2-36.7-.1-4.6-.1-6.2 0-10.1.1-3.2.2-8.1.3-17.3 0-2.5.1-6.7.9-12.1'
              '.2-1.4.5-2.9.8-4.3.6-.4 1.3-.8 2-1.1 1.7-.7 3.2-.8 4.3-.9 5.4-.3 11.3-.5 17-.7h29.2'
              'c3 2.5 5.6 5.4 7.8 8.6 2 3.1 3.6 6.4 4.8 9.9.5 4.5.8 8.9.9 13.2v4.6c0 1.5-.1 2.9 0 5.9'
              '.1 1.9.2 3.5.3 4.8.2 2.5.3 3.9.1 6.2-.2 2-.5 4-1 6-3.3 6.6-6.3 13.3-8.9 20-1.9 5-3.5 8.9'
              '-4.9 14.4-.8 3.2-1.2 5.2-1.5 7.1-.3 1.7-.6 3.4-1.2 5.9l-.2.9c-.7 3.1-1.9 8.2-4 12.5'
              '-2.7 5.3-6.2 10-10.4 14.1z')
    return {
        'body': body,
        'line': line,
        'eyeL': _f(m3(111)),
        'eyeR': _f(m3(234)),
        'eyeY': _f(m8(188.3)),
        'nose': nose,
    }


# ---------------------------------------------------------------------------
# SVG パス → 点列

_TOKEN = re.compile(r'[MmCcHhVvLlZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?')
_ARGC = {'M': 2, 'L': 2, 'C': 6, 'H': 1, 'V': 1, 'Z': 0}


def _cubic(p0, p1, p2, p3, steps):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def flatten(path, steps=8):
    """SVG パス文字列を点列のリストに展開する。

    対応コマンド: M m L l C c H h V v Z z（ベジェは steps 分割の折れ線）。
    戻り値: [(points, closed), ...]  points は [(x, y), ...]
    """
    tokens = _TOKEN.findall(path)
    subpaths = []
    pts = []
    closed = False
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    cmd = None
    i = 0

    def finish():
        if len(pts) > 1:
            subpaths.append((list(pts), closed))

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in 'Zz':
                closed = True
                cur = start
                finish()
                pts = []
                closed = False
                continue
        upper = cmd.upper()
        n = _ARGC[upper]
        args = [float(v) for v in tokens[i:i + n]]
        if len(args) < n:
            break
        i += n
        rel = cmd.islower()
        if upper == 'M':
            finish()
            x, y = args
            cur = (cur[0] + x, cur[1] + y) if rel else (x, y)
            start = cur
            pts = [cur]
            closed = False
            # M の後に続く座標は L として扱う（SVG 仕様）
            cmd = 'l' if rel else 'L'
        elif upper == 'L':
            x, y = args
            cur = (cur[0] + x, cur[1] + y) if rel else (x, y)
            pts.append(cur)
        elif upper == 'H':
            cur = (cur[0] + args[0] if rel else args[0], cur[1])
            pts.append(cur)
        elif upper == 'V':
            cur = (cur[0], cur[1] + args[0] if rel else args[0])
            pts.append(cur)
        elif upper == 'C':
            if rel:
                ox, oy = cur
                p1 = (ox + args[0], oy + args[1])
                p2 = (ox + args[2], oy + args[3])
                p3 = (ox + args[4], oy + args[5])
            else:
                p1, p2, p3 = (args[0], args[1]), (args[2], args[3]), (args[4], args[5])
            pts.extend(_cubic(cur, p1, p2, p3, steps))
            cur = p3
    finish()
    return subpaths
