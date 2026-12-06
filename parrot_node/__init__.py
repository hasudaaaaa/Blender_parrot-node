# Blender Parrot Node
#
# シェーダーエディタに「Parrot」ノードを追加する。入力カラーに合わせて、
# ノード内の party parrot が首を振り（Hue → 位相、Saturation → 揺れ幅）、体の色が変わる。
# シェーディングには影響しない飾りノード。
#
# parrot の形状は https://github.com/saka-naname/pgomocha-psparrot （Apache-2.0）由来。
# 詳細と変更点は shape.py の冒頭を参照。

bl_info = {
    "name": "Parrot Node",
    "author": "Blender Parrot Node contributors",
    "version": (0, 3, 1),
    "blender": (4, 2, 0),
    "location": "Shader Editor > Add > Utilities > Parrot",
    "description": "入力カラーに合わせて party parrot が踊る飾りノード",
    "category": "Node",
}

import colorsys
import math
import threading
import traceback

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix
from mathutils.geometry import tessellate_polygon

from . import evaluate as parrot_eval
from . import shape as parrot_shape

NODE_IDNAME = "ShaderNodeParrot"
TREE_NAME = ".Parrot Node"          # 中身が空のノードグループ（先頭の . で一覧から隠れる）
NODE_WIDTH = 260
PREVIEW_HEIGHT = 180                 # 標準の幅（NODE_WIDTH）のときのプレビュー領域の高さ（UI スケール 1 の px）
PARROT_SIZE = 160                    # 同じく、プレビュー内の parrot の大きさ。幅を変えると比例して変わる
DEFAULT_COLOR = (0.807, 0.175, 0.044, 1.0)   # #e8743b（シーンリニア）
UNKNOWN_FILL = (0.45, 0.45, 0.45)    # 上流の色が読めないときの体の色

# ---- レイアウト調整値（UI スケール 1 のときの px。スクリーンショットで合わせた値） ----
HEADER_HEIGHT = 20                   # ノード上端からヘッダー下端まで
PREVIEW_TOP_GAP = 6                  # ヘッダー下端からプレビュー上端まで
PREVIEW_SIDE_PAD = 10                # ノード左右端からプレビューまで


def preview_size_ui(node_width):
    """ノードの幅（UI スケール 1 の px）から (プレビューの高さ, parrot の大きさ)。

    標準の幅のとき PREVIEW_HEIGHT / PARROT_SIZE になり、parrot は幅に比例して大きくなる。
    上下の余白（下端の文字の場所）は幅によらず同じ。
    """
    k = (node_width - 2 * PREVIEW_SIDE_PAD) / (NODE_WIDTH - 2 * PREVIEW_SIDE_PAD)
    size = PARROT_SIZE * k
    return size + (PREVIEW_HEIGHT - PARROT_SIZE), size

BG_COLOR = (0x23 / 255, 0x23 / 255, 0x23 / 255, 1.0)
NOSE_COLOR = (0x7b / 255, 0x8c / 255, 0x68 / 255, 1.0)
INK = (0.0, 0.0, 0.0, 1.0)
READOUT_COLOR = (0xa8 / 255, 0xa8 / 255, 0xa8 / 255, 1.0)

HEADER_COLOR_TAG = 'CONVERTER'

draw_count = 0                       # 描画回数（再描画が起きているかの確認用）
_NS_KEY = "_parrot_node_draw_handle"  # 再読み込み時に古い描画ハンドラを確実に外すための置き場
last_error = None                    # 描画中の例外（デバッグ用）


# ---------------------------------------------------------------------------
# 中身が空のノードグループ

def get_parrot_tree():
    tree = bpy.data.node_groups.get(TREE_NAME)
    if tree is None or tree.bl_idname != 'ShaderNodeTree':
        tree = bpy.data.node_groups.new(TREE_NAME, 'ShaderNodeTree')
    if not any(item.item_type == 'SOCKET' and item.in_out == 'INPUT'
               for item in tree.interface.items_tree):
        sock = tree.interface.new_socket("Color", in_out='INPUT', socket_type='NodeSocketColor')
        sock.default_value = DEFAULT_COLOR
    if tree.color_tag != HEADER_COLOR_TAG:
        tree.color_tag = HEADER_COLOR_TAG   # ヘッダーの色（モックの #3d4d63 に近い青系）
    return tree


class ShaderNodeParrot(bpy.types.ShaderNodeCustomGroup):
    """入力カラーに合わせて parrot が踊る飾りノード（シェーディングには影響しない）"""
    bl_idname = NODE_IDNAME
    bl_label = "Parrot"
    bl_width_default = NODE_WIDTH
    bl_width_min = 160
    bl_width_max = 600

    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == 'ShaderNodeTree'

    def init(self, context):
        self.node_tree = get_parrot_tree()

    def draw_buttons(self, context, layout):
        # ノード内に自由に描けないので、空のラベルでプレビュー用のスペースだけ確保する。
        # 実際の絵は draw_handler（draw_parrots）で、この位置に重ねて描く。
        # 高さはノードの幅に合わせて変わる（parrot の大きさも幅に比例する）
        col = layout.column()
        col.scale_y = preview_size_ui(self.width)[0] / 20.0
        col.label(text="")

    def draw_buttons_ext(self, context, layout):
        pass

    def draw_label(self):
        return "Parrot"


# ---------------------------------------------------------------------------
# 入力色の取得

def read_input_color(node):
    """ノードに入っている色（シーンリニア RGBA）。読めないときは None。

    上流のノード（RGB、Mix、Hue/Saturation/Value、Color Ramp、Math、ノードグループなど）は
    evaluate.py で Blender と同じ式で計算する。画像テクスチャなど、場所やレンダーで値が
    変わるノードが途中にあれば None。
    """
    if not node.inputs:
        return None
    return parrot_eval.input_color(node.inputs[0])


def _lin_to_srgb(c):
    c = max(c, 0.0)
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def parrot_state(node):
    """(hue[deg], amp, fill_srgb, known, readout)

    readout は表示用の (H[deg], S, V, HEX)。V はカラーピッカーと同じく 1 を超えることがある。
    """
    col = read_input_color(node)
    if col is None:
        return 0.0, 0.0, UNKNOWN_FILL, False, None
    disp = tuple(_lin_to_srgb(c) for c in col[:3])          # 1 を超える明るさもそのまま
    srgb = tuple(min(c, 1.0) for c in disp)                 # 塗り用（0〜1）
    h, s, _v = colorsys.rgb_to_hsv(*srgb)
    _h, _s, v = colorsys.rgb_to_hsv(*disp)
    hexstr = "#%02X%02X%02X" % tuple(int(round(c * 255)) for c in srgb)
    return h * 360.0, s, srgb, True, (h * 360.0, s, v, hexstr)


# ---------------------------------------------------------------------------
# 形状（viewBox 480 の座標）。hue/amp ごとにキャッシュ

_geom_cache = {}


def _polygon(path):
    pts, _closed = parrot_shape.flatten(path)[0]
    if len(pts) > 2 and math.dist(pts[0], pts[-1]) < 1e-6:
        pts = pts[:-1]
    return pts


def _triangulate(pts):
    return tessellate_polygon([[(x, y, 0.0) for x, y in pts]])


def _ellipse(cx, cy, rx, ry, n=48):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
            for i in range(n)]


def _stroke_tris(pts, width, closed, disc_n=16):
    """太線を三角形の並びにする（線分ごとの長方形＋各頂点の円＝角と端が丸い線）。

    戻り値: 頂点 (x, y) のリスト。3 つずつで 1 枚の三角形。
    """
    r = width / 2.0
    out = []
    segs = list(zip(pts, pts[1:]))
    if closed:
        segs.append((pts[-1], pts[0]))
    for (ax, ay), (bx, by) in segs:
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy)
        if ln < 1e-9:
            continue
        nx, ny = -dy / ln * r, dx / ln * r
        p1, p2 = (ax + nx, ay + ny), (ax - nx, ay - ny)
        p3, p4 = (bx - nx, by - ny), (bx + nx, by + ny)
        out += [p1, p2, p3, p1, p3, p4]
    ring = [(r * math.cos(2 * math.pi * i / disc_n), r * math.sin(2 * math.pi * i / disc_n))
            for i in range(disc_n)]
    for cx, cy in pts:
        for i in range(disc_n):
            (ux, uy), (vx, vy) = ring[i], ring[(i + 1) % disc_n]
            out += [(cx, cy), (cx + ux, cy + uy), (cx + vx, cy + vy)]
    return out


def parrot_geometry(hue, amp):
    key = (round(hue, 1), round(amp, 3))
    g = _geom_cache.get(key)
    if g is not None:
        return g
    sh = parrot_shape.shape(key[0], key[1])
    body = _polygon(sh['body'])
    nose = _polygon(sh['nose'])
    line = parrot_shape.flatten(sh['line'])[0][0]
    eyes = [_ellipse(sh['eyeL'], sh['eyeY'], 13, 21), _ellipse(sh['eyeR'], sh['eyeY'], 13, 21)]
    g = {
        'body': body, 'body_tris': _triangulate(body),
        'nose': nose, 'nose_tris': _triangulate(nose),
        'eyes': [(e, _triangulate(e)) for e in eyes],
        # 黒い輪郭（線幅は viewBox 480 での値）。体と口の線は下に、鼻の輪郭は鼻の塗りの上に描く
        'ink_under': _stroke_tris(body, 14, closed=True) + _stroke_tris(line, 12, closed=False),
        'ink_over': _stroke_tris(nose, 12, closed=True),
    }
    if len(_geom_cache) > 512:
        _geom_cache.clear()
    _geom_cache[key] = g
    return g


# ---------------------------------------------------------------------------
# 描画

def _ui_scale(context):
    return context.preferences.system.dpi / 72.0


def _rounded_rect(x0, y0, x1, y1, r, n=6):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = []
    for cx, cy, a0 in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180), (x1 - r, y0 + r, 270)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _fill(shader, pts, tris, color):
    batch = batch_for_shader(shader, 'TRIS', {"pos": pts}, indices=tris)
    shader.uniform_float("color", color)
    batch.draw(shader)


SUPERSAMPLE = 4                      # parrot を何倍の解像度で描いてから縮小するか（輪郭のギザギザ対策）
MAX_OFFSCREEN = 2048                 # 拡大描画用の画像の一辺の上限（px）

_shader_cache = {}


def _shaders():
    if not _shader_cache:
        _shader_cache['fill'] = gpu.shader.from_builtin('UNIFORM_COLOR')
        _shader_cache['down'] = _make_downsample_shader()
    return _shader_cache


def _make_downsample_shader():
    """拡大描画した画像を、ss×ss ピクセルの平均を取りながら等倍で貼るシェーダー。"""
    iface = gpu.types.GPUStageInterfaceInfo("parrot_down_iface")
    iface.smooth('VEC2', "uv")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('INT', "ss")
    info.push_constant('INT', "outSize")
    # Blender が描画先に合わせて自動で設定する値（sRGB の値をそのまま書くと色が薄くなる描画先では true）
    info.push_constant('BOOL', "srgbTarget")
    info.sampler(0, 'FLOAT_2D', "image")
    info.vertex_in(0, 'VEC2', "pos")
    info.vertex_in(1, 'VEC2', "texCoord")
    info.vertex_out(iface)
    info.fragment_out(0, 'VEC4', "FragColor")
    info.vertex_source(
        "void main() {"
        "  uv = texCoord;"
        "  gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0);"
        "}")
    info.fragment_source(
        "void main() {"
        "  ivec2 dst = clamp(ivec2(floor(uv * float(outSize))), ivec2(0), ivec2(outSize - 1));"
        "  vec4 acc = vec4(0.0);"
        "  for (int j = 0; j < ss; j++) {"
        "    for (int i = 0; i < ss; i++) {"
        "      acc += texelFetch(image, dst * ss + ivec2(i, j), 0);"
        "    }"
        "  }"
        "  vec4 c = acc / float(ss * ss);"
        "  if (srgbTarget && c.a > 0.0) {"
        "    vec3 v = c.rgb / c.a;"
        "    v = mix(v / 12.92, pow((v + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), v));"
        "    c.rgb = v * c.a;"
        "  }"
        "  FragColor = c;"
        "}")
    return gpu.shader.create_from_info(info)


# ノードごとに、拡大描画した parrot の画像をとっておく（色や大きさが変わったときだけ描き直す）
_offscreen_cache = {}   # (node.as_pointer(), 大きさ px) -> (key, GPUOffScreen)


def _free_offscreens():
    for _key, off in _offscreen_cache.values():
        try:
            off.free()
        except Exception:
            pass
    _offscreen_cache.clear()


def _render_parrot(g, body_color, size_px, ss):
    """parrot を (size_px * ss) 四方の画像に描く。背景は透明（色はアルファ乗算済みになる）。"""
    n = size_px * ss
    off = gpu.types.GPUOffScreen(n, n, format='RGBA8')
    fill = _shaders()['fill']
    s = 2.0 / parrot_shape.VIEWBOX
    # viewBox (0..480, y 下向き) → 画像全体
    proj = Matrix(((s, 0, 0, -1), (0, -s, 0, 1), (0, 0, 1, 0), (0, 0, 0, 1)))
    with off.bind():
        fb = gpu.state.active_framebuffer_get()
        fb.clear(color=(0.0, 0.0, 0.0, 0.0))
        with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
            gpu.matrix.load_matrix(Matrix.Identity(4))
            gpu.matrix.load_projection_matrix(proj)
            gpu.state.blend_set('NONE')
            fill.bind()
            _fill(fill, g['body'], g['body_tris'], body_color)
            _fill_raw(fill, g['ink_under'], INK)
            for e, tris in g['eyes']:
                _fill(fill, e, tris, INK)
            _fill(fill, g['nose'], g['nose_tris'], NOSE_COLOR)
            _fill_raw(fill, g['ink_over'], INK)
    return off


def _fill_raw(shader, verts, color):
    batch = batch_for_shader(shader, 'TRIS', {"pos": verts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _location_absolute(node):
    """フレームの中でも使える、ノードエディタ全体での位置。"""
    loc = getattr(node, "location_absolute", None)   # 4.4 以降
    if loc is not None:
        return loc.x, loc.y
    # 4.2 / 4.3: location はフレーム（親）からの相対位置なので、親をたどって足す
    x, y = node.location.x, node.location.y
    parent = node.parent
    while parent is not None:
        x += parent.location.x
        y += parent.location.y
        parent = parent.parent
    return x, y


def preview_rect_view(node, scale):
    """プレビュー領域のビュー座標 (x0, y0, x1, y1)。y は上向き。"""
    lx, ly = _location_absolute(node)
    left = lx * scale
    top = ly * scale
    width = node.dimensions.x
    x0 = left + PREVIEW_SIDE_PAD * scale
    x1 = left + width - PREVIEW_SIDE_PAD * scale
    y1 = top - (HEADER_HEIGHT + PREVIEW_TOP_GAP) * scale
    y0 = y1 - preview_size_ui(node.width)[0] * scale
    return x0, y0, x1, y1


def _preview_layout(region, node, scale):
    """プレビュー領域の画面座標 (rx0, ry0, rx1, ry1) と倍率 px（画面 px / UI px）。画面外なら None。"""
    v2d = region.view2d
    vx0, vy0, vx1, vy1 = preview_rect_view(node, scale)
    rx0, ry0 = v2d.view_to_region(vx0, vy0, clip=False)
    rx1, ry1 = v2d.view_to_region(vx1, vy1, clip=False)
    if rx1 < 0 or ry1 < 0 or rx0 > region.width or ry0 > region.height:
        return None
    zoom = (rx1 - rx0) / max(vx1 - vx0, 1e-6)   # 画面 px / ビュー単位
    return rx0, ry0, rx1, ry1, zoom * scale


def _parrot_request(node, px, state=None):
    """この大きさ・この色の parrot を描くのに必要な情報。小さすぎて描かないときは None。"""
    size_px = int(round(preview_size_ui(node.width)[1] * px))
    if size_px < 8:
        return None
    size_px = min(size_px, MAX_OFFSCREEN)
    ss = max(1, min(SUPERSAMPLE, MAX_OFFSCREEN // size_px))
    hue, amp, srgb, _known, _ro = state if state is not None else parrot_state(node)
    key = (round(hue, 1), round(amp, 3), tuple(round(c, 4) for c in srgb), size_px, ss)
    return key, hue, amp, (*srgb, 1.0), size_px, ss


def _cache_get(node, req):
    hit = _offscreen_cache.get((node.as_pointer(), req[4]))
    if hit is not None and hit[0] == req[0]:
        return hit[1]
    return None


def _cache_render(node, req):
    """parrot の画像を作ってとっておく。画面の描画中には呼ばないこと（描画先が戻らなくなる）。"""
    key, hue, amp, body_color, size_px, ss = req
    ck = (node.as_pointer(), size_px)
    old = _offscreen_cache.pop(ck, None)
    if old is not None:
        old[1].free()
    elif len(_offscreen_cache) > 64:
        _free_offscreens()
    _offscreen_cache[ck] = (key, _render_parrot(parrot_geometry(hue, amp), body_color, size_px, ss))


def _visible_parrots():
    """いま表示されているノードエディタの (region, node, scale) を列挙する。"""
    wm = bpy.context.window_manager
    if wm is None:
        return
    scale = _ui_scale(bpy.context)
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != 'NODE_EDITOR':
                continue
            space = area.spaces.active
            tree = getattr(space, "edit_tree", None)
            if tree is None or tree.bl_idname != 'ShaderNodeTree':
                continue
            for region in area.regions:
                if region.type != 'WINDOW':
                    continue
                for node in tree.nodes:
                    if node.bl_idname == NODE_IDNAME and not node.hide and node.show_options:
                        yield area, region, node, scale


def prerender_visible():
    """表示中の Parrot ノードのうち、画像が古いものを作り直す。作り直したエリアを返す。"""
    if bpy.app.background or threading.current_thread() is not threading.main_thread():
        return set()
    areas = set()
    for area, region, node, scale in list(_visible_parrots()):
        lay = _preview_layout(region, node, scale)
        if lay is None:
            continue
        req = _parrot_request(node, lay[4])
        if req is not None and _cache_get(node, req) is None:
            _cache_render(node, req)
            areas.add(area)
    return areas


_timer_pending = False


def _prerender_timer():
    global _timer_pending, last_error
    _timer_pending = False
    try:
        for area in prerender_visible():
            area.tag_redraw()
    except Exception:
        last_error = traceback.format_exc()
        bpy.app.driver_namespace["_parrot_node_last_error"] = last_error
    return None


def _request_prerender():
    global _timer_pending
    if not _timer_pending:
        _timer_pending = True
        bpy.app.timers.register(_prerender_timer, first_interval=0.0)


def _draw_direct(fill, g, body_color, x0, y0, size):
    """画像がまだないときの代わりの描き方（なめらかさは落ちるが、すぐ描ける）。"""
    k = size / parrot_shape.VIEWBOX
    oy = y0 + size

    def tr(pts):
        return [(x0 + x * k, oy - y * k) for x, y in pts]

    fill.bind()
    _fill(fill, tr(g['body']), g['body_tris'], body_color)
    _fill_raw(fill, tr(g['ink_under']), INK)
    for e, tris in g['eyes']:
        _fill(fill, tr(e), tris, INK)
    _fill(fill, tr(g['nose']), g['nose_tris'], NOSE_COLOR)
    _fill_raw(fill, tr(g['ink_over']), INK)


def draw_one(region, node, scale):
    lay = _preview_layout(region, node, scale)
    if lay is None:
        return
    rx0, ry0, rx1, ry1, px = lay

    sh = _shaders()
    fill = sh['fill']

    # 背景
    bg = _rounded_rect(rx0, ry0, rx1, ry1, 4 * px)
    fill.bind()
    _fill(fill, bg, [(0, i, i + 1) for i in range(1, len(bg) - 1)], BG_COLOR)

    state = parrot_state(node)
    readout = state[4]
    req = _parrot_request(node, px, state)
    if req is not None:
        size_px = req[4]
        # 画面のピクセルにぴったり合わせる（ずれると平均の取り方がくずれる）
        x0 = round((rx0 + rx1) / 2 - size_px / 2)
        y0 = round((ry0 + ry1) / 2 - size_px / 2)
        off = _cache_get(node, req)
        if off is None:
            # ここ（描画中）で画像を作ると Blender の描画先が戻らずチラつくので、
            # このフレームは直接描いて、画像は描画のあとで作る
            _draw_direct(fill, parrot_geometry(req[1], req[2]), req[3], x0, y0, size_px)
            draw_stats["direct"] += 1
            _request_prerender()
        else:
            # SUPERSAMPLE 倍で描いておいた画像を、平均を取りながら等倍で貼る
            x1, y1 = x0 + size_px, y0 + size_px
            down = sh['down']
            batch = batch_for_shader(down, 'TRI_FAN', {
                "pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)],
            })
            down.bind()
            down.uniform_sampler("image", off.texture_color)
            down.uniform_int("ss", req[5])
            down.uniform_int("outSize", size_px)
            gpu.state.blend_set('ALPHA_PREMULT')
            batch.draw(down)
            gpu.state.blend_set('ALPHA')

    _draw_readout(readout, rx0, ry0, rx1, px)


def _readout_texts(readout):
    """(左下の文字, 右下の文字)。読めないときは右下だけ "H ?"。"""
    if readout is None:
        return None, "H ?"
    h, s, v, hexstr = readout
    return hexstr, "H %d°  S %d%%  V %d%%" % (round(h) % 360, round(s * 100), round(v * 100))


def _draw_readout(readout, rx0, ry0, rx1, px):
    font_px = 11 * px
    if font_px < 6:
        return
    left, right = _readout_texts(readout)
    blf.size(0, font_px)
    blf.color(0, *READOUT_COLOR)
    pad = 8 * px
    y = ry0 + 6 * px
    rw, _h = blf.dimensions(0, right)
    blf.position(0, rx1 - pad - rw, y, 0)
    blf.draw(0, right)
    if left:
        lw, _h = blf.dimensions(0, left)
        # 幅が足りないとき（ノードを細くしたとき）は HEX を出さない
        if rx0 + pad + lw + 8 * px <= rx1 - pad - rw:
            blf.position(0, rx0 + pad, y, 0)
            blf.draw(0, left)


draw_stats = {"direct": 0}   # 代わりの描き方を使った回数（確認用）


def draw_parrots():
    global last_error
    try:
        context = bpy.context
        space = context.space_data
        region = context.region
        if space is None or space.type != 'NODE_EDITOR' or region is None or region.type != 'WINDOW':
            return
        tree = space.edit_tree
        if tree is None or tree.bl_idname != 'ShaderNodeTree':
            return
        # 折りたたみ（hide）やオプション非表示のときはプレビュー用のスペースがないので描かない
        nodes = [n for n in tree.nodes
                 if n.bl_idname == NODE_IDNAME and not n.hide and n.show_options]
        if not nodes:
            return
        global draw_count
        draw_count += 1
        scale = _ui_scale(context)
        gpu.state.blend_set('ALPHA')
        for node in nodes:
            draw_one(region, node, scale)
        gpu.state.blend_set('NONE')
    except Exception:
        last_error = traceback.format_exc()
        bpy.app.driver_namespace["_parrot_node_last_error"] = last_error


# ---------------------------------------------------------------------------
# 色が変わったときだけ再描画する

_last_signature = None


def _shader_trees():
    for coll in (bpy.data.materials, bpy.data.worlds, bpy.data.lights):
        for idb in coll:
            if idb.node_tree is not None:
                yield idb.node_tree
    for ng in bpy.data.node_groups:
        if ng.bl_idname == 'ShaderNodeTree':
            yield ng


def _signature():
    sig = []
    for tree in _shader_trees():
        for n in tree.nodes:
            if n.bl_idname == NODE_IDNAME:
                col = read_input_color(n)
                sig.append(None if col is None else tuple(round(c, 5) for c in col[:3]))
    return tuple(sig)


def _check_and_redraw():
    global _last_signature
    sig = _signature()
    if sig == _last_signature:
        return
    _last_signature = sig
    # 画面を描く前に新しい色の parrot の画像を作っておく（描画中に作るとチラつくため）
    try:
        prerender_visible()
    except Exception:
        pass
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'NODE_EDITOR':
                area.tag_redraw()


@persistent
def _on_depsgraph_update(scene, depsgraph):
    try:
        _check_and_redraw()
    except Exception:
        pass


@persistent
def _on_frame_change(scene, depsgraph=None):
    try:
        _check_and_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 登録

def menu_func(self, context):
    op = self.layout.operator("node.add_node", text="Parrot", icon='NODE')
    op.type = NODE_IDNAME
    op.use_transform = True


def _add_menu():
    # 「追加」メニューの入れ先。5.0 以降は「ユーティリティ」、4.x にはないので「コンバーター」
    for name in ("NODE_MT_category_shader_utilities", "NODE_MT_category_shader_converter"):
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            return menu
    return None


def _remove_draw_handler():
    handle = bpy.app.driver_namespace.pop(_NS_KEY, None)
    if handle is not None:
        try:
            bpy.types.SpaceNodeEditor.draw_handler_remove(handle, 'WINDOW')
        except Exception:
            pass


def _remove_app_handlers():
    for lst in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.frame_change_post):
        for h in list(lst):
            if getattr(h, "__name__", "") in ("_on_depsgraph_update", "_on_frame_change") \
                    and getattr(h, "__module__", "").startswith(__name__):
                lst.remove(h)


def register():
    bpy.utils.register_class(ShaderNodeParrot)
    menu = _add_menu()
    if menu is not None:
        menu.append(menu_func)
    _remove_draw_handler()
    bpy.app.driver_namespace[_NS_KEY] = bpy.types.SpaceNodeEditor.draw_handler_add(
        draw_parrots, (), 'WINDOW', 'POST_PIXEL')
    _remove_app_handlers()
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    bpy.app.handlers.frame_change_post.append(_on_frame_change)


def unregister():
    _remove_app_handlers()
    if bpy.app.timers.is_registered(_prerender_timer):
        bpy.app.timers.unregister(_prerender_timer)
    _remove_draw_handler()
    _free_offscreens()
    menu = _add_menu()
    if menu is not None:
        menu.remove(menu_func)
    bpy.utils.unregister_class(ShaderNodeParrot)
