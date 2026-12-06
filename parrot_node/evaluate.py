# シェーダーノードの値を Python で計算する（Parrot ノードの入力色を求めるため）
#
# Python からシェーダーグラフは評価できないので、色や数値だけで決まるノードの計算を
# Blender（Cycles の SVM）の式どおりに書き直している。
# 目標は「同じ色を Principled BSDF のベースカラーにつないだときに使われる色」と一致すること。
#
# 読めないノード（画像テクスチャ、座標・属性・ライトパスなど、場所やレンダーで値が変わるもの）が
# 途中にあれば Unknown を投げ、呼び出し側は「読めない」として扱う。

import math

# シーンリニア（Rec.709）の輝度係数。色 → 数値の暗黙の変換と RGB to BW で使う
LUMA = (0.2126, 0.7152, 0.0722)

MAX_DEPTH = 256


class Unknown(Exception):
    """Python では値が決まらない入力。"""


# ---------------------------------------------------------------------------
# 入口

def input_color(sock):
    """入力ソケットに入る色（シーンリニア RGBA のタプル）。読めないときは None。"""
    try:
        v = _Evaluator().input(sock, (), 'RGBA')
    except (Unknown, RecursionError):
        return None
    except Exception:
        return None
    return v


# ---------------------------------------------------------------------------
# 色の計算（Blender の intern/cycles/util/color.h などと同じ式）

def _rgb_to_hsv(r, g, b):
    cmax = max(r, g, b)
    cmin = min(r, g, b)
    cdelta = cmax - cmin
    v = cmax
    if cmax != 0.0:
        s = cdelta / cmax
    else:
        s = 0.0
    if s != 0.0:
        cr = (cmax - r) / cdelta
        cg = (cmax - g) / cdelta
        cb = (cmax - b) / cdelta
        if r == cmax:
            h = cb - cg
        elif g == cmax:
            h = 2.0 + cr - cb
        else:
            h = 4.0 + cg - cr
        h /= 6.0
        if h < 0.0:
            h += 1.0
    else:
        h = 0.0
    return h, s, v


def _hsv_to_rgb(h, s, v):
    if s == 0.0:
        return v, v, v
    if h == 1.0:
        h = 0.0
    h *= 6.0
    i = math.floor(h)
    f = h - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    if i == 0:
        return v, t, p
    if i == 1:
        return q, v, p
    if i == 2:
        return p, v, t
    if i == 3:
        return p, q, v
    if i == 4:
        return t, p, v
    return v, p, q


def _rgb_to_hsl(r, g, b):
    cmax = max(r, g, b)
    cmin = min(r, g, b)
    l = min(1.0, (cmax + cmin) / 2.0)
    if cmax == cmin:
        return 0.0, 0.0, l
    d = cmax - cmin
    s = d / (2.0 - cmax - cmin) if l > 0.5 else d / (cmax + cmin)
    if cmax == r:
        h = (g - b) / d + (6.0 if g < b else 0.0)
    elif cmax == g:
        h = (b - r) / d + 2.0
    else:
        h = (r - g) / d + 4.0
    return h / 6.0, s, l


def _hsl_to_rgb(h, s, l):
    nr = _sat(abs(h * 6.0 - 3.0) - 1.0)
    ng = _sat(2.0 - abs(h * 6.0 - 2.0))
    nb = _sat(2.0 - abs(h * 6.0 - 4.0))
    chroma = (1.0 - abs(2.0 * l - 1.0)) * s
    return ((nr - 0.5) * chroma + l, (ng - 0.5) * chroma + l, (nb - 0.5) * chroma + l)


def _sat(x):
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def _lerp(a, b, t):
    return a * (1.0 - t) + b * t


def _lerp3(a, b, t):
    return tuple(_lerp(x, y, t) for x, y in zip(a, b))


def _luma(c):
    return LUMA[0] * c[0] + LUMA[1] * c[1] + LUMA[2] * c[2]


def mix_blend(blend, t, c1, c2):
    """Mix ノード（カラー）の合成。c1, c2 は RGB の 3 要素。Cycles の svm_mix と同じ式。"""
    tm = 1.0 - t
    if blend == 'MIX':
        return _lerp3(c1, c2, t)
    if blend == 'ADD':
        return tuple(a + t * b for a, b in zip(c1, c2))
    if blend == 'MULTIPLY':
        return tuple(a * (tm + t * b) for a, b in zip(c1, c2))
    if blend == 'SCREEN':
        return tuple(1.0 - (tm + t * (1.0 - b)) * (1.0 - a) for a, b in zip(c1, c2))
    if blend == 'OVERLAY':
        return tuple(a * (tm + 2.0 * t * b) if a < 0.5 else 1.0 - (tm + 2.0 * t * (1.0 - b)) * (1.0 - a)
                     for a, b in zip(c1, c2))
    if blend == 'SUBTRACT':
        return tuple(a - t * b for a, b in zip(c1, c2))
    if blend == 'DIVIDE':
        return tuple(tm * a + t * a / b if b != 0.0 else a for a, b in zip(c1, c2))
    if blend == 'DIFFERENCE':
        return tuple(_lerp(a, abs(a - b), t) for a, b in zip(c1, c2))
    if blend == 'EXCLUSION':
        return tuple(_lerp(a, max(0.0, a + b - 2.0 * a * b), t) for a, b in zip(c1, c2))
    if blend == 'DARKEN':
        return tuple(_lerp(a, min(a, b), t) for a, b in zip(c1, c2))
    if blend == 'LIGHTEN':
        return tuple(_lerp(a, max(a, b), t) for a, b in zip(c1, c2))
    if blend == 'DODGE':
        out = []
        for a, b in zip(c1, c2):
            if a != 0.0:
                tmp = 1.0 - t * b
                if tmp <= 0.0:
                    a = 1.0
                else:
                    a = min(1.0, a / tmp)
            out.append(a)
        return tuple(out)
    if blend == 'BURN':
        out = []
        for a, b in zip(c1, c2):
            tmp = tm + t * b
            out.append(0.0 if tmp <= 0.0 else _sat(1.0 - (1.0 - a) / tmp))
        return tuple(out)
    if blend == 'HUE':
        h2, s2, _v2 = _rgb_to_hsv(*c2)
        if s2 != 0.0:
            _h, s, v = _rgb_to_hsv(*c1)
            return _lerp3(c1, _hsv_to_rgb(h2, s, v), t)
        return tuple(c1)
    if blend == 'SATURATION':
        h, s, v = _rgb_to_hsv(*c1)
        if s != 0.0:
            _h2, s2, _v2 = _rgb_to_hsv(*c2)
            return _hsv_to_rgb(h, tm * s + t * s2, v)
        return tuple(c1)
    if blend == 'VALUE':
        h, s, v = _rgb_to_hsv(*c1)
        _h2, _s2, v2 = _rgb_to_hsv(*c2)
        return _hsv_to_rgb(h, s, tm * v + t * v2)
    if blend == 'COLOR':
        h2, s2, _v2 = _rgb_to_hsv(*c2)
        if s2 != 0.0:
            _h, _s, v = _rgb_to_hsv(*c1)
            return _lerp3(c1, _hsv_to_rgb(h2, s2, v), t)
        return tuple(c1)
    if blend == 'SOFT_LIGHT':
        out = []
        for a, b in zip(c1, c2):
            scr = 1.0 - (1.0 - b) * (1.0 - a)
            out.append(tm * a + t * ((1.0 - a) * b * a + a * scr))
        return tuple(out)
    if blend == 'LINEAR_LIGHT':
        return tuple(a + t * (2.0 * b - 1.0) for a, b in zip(c1, c2))
    raise Unknown(blend)


# ---------------------------------------------------------------------------
# Math ノード

def _safe_div(a, b):
    return a / b if b != 0.0 else 0.0


def _safe_pow(a, b):
    if a < 0.0 and b != math.floor(b):
        return 0.0
    try:
        return math.pow(a, b)
    except (OverflowError, ValueError, ZeroDivisionError):
        return 0.0


def _safe_log(a, b):
    if a <= 0.0 or b <= 0.0:
        return 0.0
    lb = math.log(b)
    return math.log(a) / lb if lb != 0.0 else 0.0


def _smoothmin(a, b, c):
    if c != 0.0:
        h = max(c - abs(a - b), 0.0) / c
        return min(a, b) - h * h * h * c * (1.0 / 6.0)
    return min(a, b)


def _wrap(v, vmax, vmin):
    r = vmax - vmin
    return v - r * math.floor((v - vmin) / r) if r != 0.0 else vmin


def _pingpong(a, b):
    if b == 0.0:
        return 0.0
    x = (a - b) / (b * 2.0)
    return abs((x - math.floor(x)) * b * 2.0 - b)


def _clamp_unit(x, lo=-1.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def _exp(a):
    try:
        return math.exp(a)
    except OverflowError:
        return float('inf')


MATH_OPS = {
    'ADD': lambda a, b, c: a + b,
    'SUBTRACT': lambda a, b, c: a - b,
    'MULTIPLY': lambda a, b, c: a * b,
    'DIVIDE': lambda a, b, c: _safe_div(a, b),
    'MULTIPLY_ADD': lambda a, b, c: a * b + c,
    'POWER': lambda a, b, c: _safe_pow(a, b),
    'LOGARITHM': lambda a, b, c: _safe_log(a, b),
    'SQRT': lambda a, b, c: math.sqrt(a) if a > 0.0 else 0.0,
    'INVERSE_SQRT': lambda a, b, c: 1.0 / math.sqrt(a) if a > 0.0 else 0.0,
    'ABSOLUTE': lambda a, b, c: abs(a),
    'EXPONENT': lambda a, b, c: _exp(a),
    'MINIMUM': lambda a, b, c: min(a, b),
    'MAXIMUM': lambda a, b, c: max(a, b),
    'LESS_THAN': lambda a, b, c: 1.0 if a < b else 0.0,
    'GREATER_THAN': lambda a, b, c: 1.0 if a > b else 0.0,
    'SIGN': lambda a, b, c: 1.0 if a > 0.0 else -1.0 if a < 0.0 else 0.0,
    'COMPARE': lambda a, b, c: 1.0 if abs(a - b) <= max(c, 1e-5) else 0.0,
    'SMOOTH_MIN': lambda a, b, c: _smoothmin(a, b, c),
    'SMOOTH_MAX': lambda a, b, c: -_smoothmin(-a, -b, c),
    'ROUND': lambda a, b, c: math.floor(a + 0.5),
    'FLOOR': lambda a, b, c: math.floor(a),
    'CEIL': lambda a, b, c: math.ceil(a),
    'TRUNC': lambda a, b, c: float(math.trunc(a)),
    'FRACT': lambda a, b, c: a - math.floor(a),
    'MODULO': lambda a, b, c: math.fmod(a, b) if b != 0.0 else 0.0,
    'FLOORED_MODULO': lambda a, b, c: a - math.floor(a / b) * b if b != 0.0 else 0.0,
    'WRAP': lambda a, b, c: _wrap(a, b, c),
    'SNAP': lambda a, b, c: math.floor(a / b) * b if b != 0.0 else 0.0,
    'PINGPONG': lambda a, b, c: _pingpong(a, b),
    'SINE': lambda a, b, c: math.sin(a),
    'COSINE': lambda a, b, c: math.cos(a),
    'TANGENT': lambda a, b, c: math.tan(a),
    'ARCSINE': lambda a, b, c: math.asin(_clamp_unit(a)),
    'ARCCOSINE': lambda a, b, c: math.acos(_clamp_unit(a)),
    'ARCTANGENT': lambda a, b, c: math.atan(a),
    'ARCTAN2': lambda a, b, c: math.atan2(a, b),
    'SINH': lambda a, b, c: math.sinh(a),
    'COSH': lambda a, b, c: math.cosh(a),
    'TANH': lambda a, b, c: math.tanh(a),
    'RADIANS': lambda a, b, c: math.radians(a),
    'DEGREES': lambda a, b, c: math.degrees(a),
}


def _smoothstep(e0, e1, x):
    if x <= e0:
        return 0.0
    if x >= e1:
        return 1.0
    t = (x - e0) / (e1 - e0)
    return t * t * (3.0 - 2.0 * t)


def _smootherstep(e0, e1, x):
    if e1 == e0:
        return 0.0
    t = _sat((x - e0) / (e1 - e0))
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


# ---------------------------------------------------------------------------
# ソケットの型の変換（Blender の暗黙の変換と同じ）

def _convert(v, src, dst):
    if src == dst:
        return v
    if src in ('INT', 'BOOLEAN'):
        v, src = float(v), 'VALUE'
    if dst in ('INT', 'BOOLEAN'):
        dst = 'VALUE'
    if src == dst:
        return v
    if src == 'VALUE':
        f = float(v)
        if dst == 'RGBA':
            return (f, f, f, 1.0)
        if dst == 'VECTOR':
            return (f, f, f)
    elif src == 'RGBA':
        if dst == 'VALUE':
            return _luma(v)
        if dst == 'VECTOR':
            return tuple(v[:3])
    elif src == 'VECTOR':
        if dst == 'VALUE':
            return (v[0] + v[1] + v[2]) / 3.0
        if dst == 'RGBA':
            return (v[0], v[1], v[2], 1.0)
    raise Unknown("convert %s -> %s" % (src, dst))


def _socket_value(sock):
    t = sock.type
    if t == 'RGBA':
        return tuple(sock.default_value)
    if t == 'VECTOR':
        return tuple(sock.default_value)[:3]
    if t in ('VALUE', 'INT', 'BOOLEAN'):
        return float(sock.default_value)
    raise Unknown("socket type " + t)


def _by_id(sockets, identifier):
    for s in sockets:
        if s.identifier == identifier:
            return s
    raise Unknown("socket " + identifier)


# ---------------------------------------------------------------------------
# グラフをたどる

class _Evaluator:
    def __init__(self):
        self.depth = 0
        self.memo = {}

    def input(self, sock, ctx, want):
        """入力ソケットの値を want 型（'RGBA' / 'VALUE' / 'VECTOR'）で返す。

        ctx はグループノードの入れ子（外側から順のタプル）。
        """
        links = [l for l in sock.links if not l.is_muted] if sock.is_linked else []
        if not links:
            return _convert(_socket_value(sock), sock.type, want)
        link = links[0]
        if not link.is_valid:
            raise Unknown("invalid link")
        out = link.from_socket
        v = self.output(link.from_node, out, ctx)
        v = _convert(v, out.type, sock.type)
        return _convert(v, sock.type, want)

    def output(self, node, out, ctx):
        key = (tuple(n.as_pointer() for n in ctx), out.as_pointer())
        if key in self.memo:
            return self.memo[key]
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unknown("too deep")
        try:
            v = self._output(node, out, ctx)
        finally:
            self.depth -= 1
        self.memo[key] = v
        return v

    def _in(self, node, identifier, ctx, want):
        return self.input(_by_id(node.inputs, identifier), ctx, want)

    def _output(self, node, out, ctx):
        if node.mute:
            # ミュートしたノードは内部リンクで入力がそのまま出力に流れる
            for l in node.internal_links:
                if l.to_socket.identifier == out.identifier:
                    return self.input(l.from_socket, ctx, out.type)
            raise Unknown("muted node without pass-through")

        t = node.type
        fn = getattr(self, "_node_" + t, None)
        if fn is None:
            raise Unknown("node " + t)
        return fn(node, out, ctx)

    # ---- 値をそのまま持つノード ----

    def _node_RGB(self, node, out, ctx):
        return tuple(node.outputs[0].default_value)

    def _node_VALUE(self, node, out, ctx):
        return float(node.outputs[0].default_value)

    def _node_REROUTE(self, node, out, ctx):
        return self.input(node.inputs[0], ctx, out.type)

    # ---- ノードグループ ----

    def _node_GROUP(self, node, out, ctx):
        tree = node.node_tree
        if tree is None:
            raise Unknown("empty group")
        outs = [n for n in tree.nodes if n.type == 'GROUP_OUTPUT']
        if not outs:
            raise Unknown("no group output")
        gout = next((n for n in outs if n.is_active_output), outs[0])
        sock = _by_id(gout.inputs, out.identifier)
        return self.input(sock, ctx + (node,), out.type)

    def _node_GROUP_INPUT(self, node, out, ctx):
        if ctx:
            # 外側のグループノードの、同じ識別子の入力をたどる
            group_node = ctx[-1]
            sock = _by_id(group_node.inputs, out.identifier)
            return self.input(sock, ctx[:-1], out.type)
        # 一番外側（ノードグループの中を直接編集しているとき）はインターフェースの既定値
        tree = node.id_data
        for item in tree.interface.items_tree:
            if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.identifier == out.identifier:
                dv = getattr(item, "default_value", None)
                if dv is None:
                    raise Unknown("no default")
                if out.type in ('RGBA', 'VECTOR'):
                    return tuple(dv)[:4 if out.type == 'RGBA' else 3]
                return float(dv)
        raise Unknown("group input")

    # ---- カラー ----

    def _node_MIX(self, node, out, ctx):
        dt = node.data_type
        if dt == 'RGBA':
            t = self._in(node, "Factor_Float", ctx, 'VALUE')
            if node.clamp_factor:
                t = _sat(t)
            a = self._in(node, "A_Color", ctx, 'RGBA')
            b = self._in(node, "B_Color", ctx, 'RGBA')
            rgb = mix_blend(node.blend_type, t, a[:3], b[:3])
            if node.clamp_result:
                rgb = tuple(_sat(c) for c in rgb)
            return (*rgb, a[3])
        if dt == 'FLOAT':
            t = self._in(node, "Factor_Float", ctx, 'VALUE')
            if node.clamp_factor:
                t = _sat(t)
            a = self._in(node, "A_Float", ctx, 'VALUE')
            b = self._in(node, "B_Float", ctx, 'VALUE')
            return _lerp(a, b, t)
        if dt == 'VECTOR':
            a = self._in(node, "A_Vector", ctx, 'VECTOR')
            b = self._in(node, "B_Vector", ctx, 'VECTOR')
            if node.factor_mode == 'NON_UNIFORM':
                t = self._in(node, "Factor_Vector", ctx, 'VECTOR')
                if node.clamp_factor:
                    t = tuple(_sat(x) for x in t)
                return tuple(_lerp(x, y, f) for x, y, f in zip(a, b, t))
            t = self._in(node, "Factor_Float", ctx, 'VALUE')
            if node.clamp_factor:
                t = _sat(t)
            return _lerp3(a, b, t)
        raise Unknown("mix " + dt)

    def _node_MIX_RGB(self, node, out, ctx):
        # 古いファイルの MixRGB ノード
        t = _sat(self._in(node, "Fac", ctx, 'VALUE'))
        a = self._in(node, "Color1", ctx, 'RGBA')
        b = self._in(node, "Color2", ctx, 'RGBA')
        rgb = mix_blend(node.blend_type, t, a[:3], b[:3])
        if node.use_clamp:
            rgb = tuple(_sat(c) for c in rgb)
        return (*rgb, a[3])

    def _node_HUE_SAT(self, node, out, ctx):
        hue = self._in(node, "Hue", ctx, 'VALUE')
        sat = self._in(node, "Saturation", ctx, 'VALUE')
        val = self._in(node, "Value", ctx, 'VALUE')
        fac = self._in(node, "Fac", ctx, 'VALUE')
        col = self._in(node, "Color", ctx, 'RGBA')
        h, s, v = _rgb_to_hsv(*col[:3])
        h = h + hue + 0.5
        h -= math.floor(h)
        s = _sat(s * sat)
        v *= val
        rgb = _hsv_to_rgb(h, s, v)
        rgb = tuple(max(0.0, fac * n + (1.0 - fac) * o) for n, o in zip(rgb, col[:3]))
        return (*rgb, col[3])

    def _node_INVERT(self, node, out, ctx):
        fac = self._in(node, "Fac", ctx, 'VALUE')
        col = self._in(node, "Color", ctx, 'RGBA')
        return (*_lerp3(col[:3], tuple(1.0 - c for c in col[:3]), fac), col[3])

    def _node_GAMMA(self, node, out, ctx):
        col = self._in(node, "Color", ctx, 'RGBA')
        g = self._in(node, "Gamma", ctx, 'VALUE')
        return (*(_safe_pow(c, g) if c > 0.0 else c for c in col[:3]), col[3])

    def _node_BRIGHTCONTRAST(self, node, out, ctx):
        col = self._in(node, "Color", ctx, 'RGBA')
        bright = self._in(node, "Bright", ctx, 'VALUE')
        contrast = self._in(node, "Contrast", ctx, 'VALUE')
        a = 1.0 + contrast
        b = bright - contrast * 0.5
        return (*(max(a * c + b, 0.0) for c in col[:3]), col[3])

    def _node_RGBTOBW(self, node, out, ctx):
        return _luma(self._in(node, "Color", ctx, 'RGBA'))

    def _node_VALTORGB(self, node, out, ctx):
        fac = self._in(node, "Fac", ctx, 'VALUE')
        c = tuple(node.color_ramp.evaluate(fac))
        if out.identifier == "Alpha":
            return c[3]
        return c

    def _node_CURVE_RGB(self, node, out, ctx):
        fac = self._in(node, "Fac", ctx, 'VALUE')
        col = self._in(node, "Color", ctx, 'RGBA')
        mapping = node.mapping
        if tuple(mapping.black_level) != (0.0, 0.0, 0.0) or tuple(mapping.white_level) != (1.0, 1.0, 1.0):
            raise Unknown("curve black/white level")
        curves = mapping.curves
        rgb = tuple(mapping.evaluate(curves[i], mapping.evaluate(curves[3], c))
                    for i, c in enumerate(col[:3]))
        return (*_lerp3(col[:3], rgb, fac), col[3])

    def _node_CURVE_FLOAT(self, node, out, ctx):
        fac = self._in(node, "Factor", ctx, 'VALUE')
        v = self._in(node, "Value", ctx, 'VALUE')
        mapping = node.mapping
        return _lerp(v, mapping.evaluate(mapping.curves[0], v), fac)

    def _node_COMBINE_COLOR(self, node, out, ctx):
        a = self._in(node, "Red", ctx, 'VALUE')
        b = self._in(node, "Green", ctx, 'VALUE')
        c = self._in(node, "Blue", ctx, 'VALUE')
        mode = node.mode
        if mode == 'HSV':
            rgb = _hsv_to_rgb(a, b, c)
        elif mode == 'HSL':
            rgb = _hsl_to_rgb(a, b, c)
        else:
            rgb = (a, b, c)
        return (*rgb, 1.0)

    def _node_SEPARATE_COLOR(self, node, out, ctx):
        col = self._in(node, "Color", ctx, 'RGBA')
        mode = node.mode
        if mode == 'HSV':
            vals = _rgb_to_hsv(*col[:3])
        elif mode == 'HSL':
            vals = _rgb_to_hsl(*col[:3])
        else:
            vals = col[:3]
        idx = {"Red": 0, "Green": 1, "Blue": 2}.get(out.identifier)
        if idx is None:
            raise Unknown("separate color " + out.identifier)
        return vals[idx]

    # ---- 数値・ベクトル ----

    def _node_MATH(self, node, out, ctx):
        op = MATH_OPS.get(node.operation)
        if op is None:
            raise Unknown("math " + node.operation)
        ins = [s for s in node.inputs]
        a = self.input(ins[0], ctx, 'VALUE')
        b = self.input(ins[1], ctx, 'VALUE') if len(ins) > 1 else 0.0
        c = self.input(ins[2], ctx, 'VALUE') if len(ins) > 2 else 0.0
        try:
            r = float(op(a, b, c))
        except (ValueError, OverflowError, ZeroDivisionError):
            r = 0.0
        if node.use_clamp:
            r = _sat(r)
        return r

    def _node_CLAMP(self, node, out, ctx):
        v = self._in(node, "Value", ctx, 'VALUE')
        lo = self._in(node, "Min", ctx, 'VALUE')
        hi = self._in(node, "Max", ctx, 'VALUE')
        if node.clamp_type == 'RANGE' and lo > hi:
            lo, hi = hi, lo
        return min(max(v, lo), hi)

    def _node_MAP_RANGE(self, node, out, ctx):
        if node.data_type != 'FLOAT':
            raise Unknown("map range vector")
        v = self._in(node, "Value", ctx, 'VALUE')
        fmin = self._in(node, "From Min", ctx, 'VALUE')
        fmax = self._in(node, "From Max", ctx, 'VALUE')
        tmin = self._in(node, "To Min", ctx, 'VALUE')
        tmax = self._in(node, "To Max", ctx, 'VALUE')
        it = node.interpolation_type
        if it in ('LINEAR', 'STEPPED'):
            f = (v - fmin) / (fmax - fmin) if fmax != fmin else 0.0
            if it == 'STEPPED':
                steps = self._in(node, "Steps", ctx, 'VALUE')
                f = math.floor(f * (steps + 1.0)) / steps if steps > 0.0 else 0.0
        elif it == 'SMOOTHSTEP':
            f = 1.0 - _smoothstep(fmax, fmin, v) if fmin > fmax else _smoothstep(fmin, fmax, v)
        elif it == 'SMOOTHERSTEP':
            f = 1.0 - _smootherstep(fmax, fmin, v) if fmin > fmax else _smootherstep(fmin, fmax, v)
        else:
            raise Unknown("map range " + it)
        r = tmin + f * (tmax - tmin)
        if node.clamp and it in ('LINEAR', 'STEPPED'):
            r = min(max(r, tmin), tmax) if tmax > tmin else min(max(r, tmax), tmin)
        return r

    def _node_COMBXYZ(self, node, out, ctx):
        return tuple(self._in(node, k, ctx, 'VALUE') for k in ("X", "Y", "Z"))

    def _node_SEPXYZ(self, node, out, ctx):
        v = self._in(node, "Vector", ctx, 'VECTOR')
        return v[{"X": 0, "Y": 1, "Z": 2}[out.identifier]]
