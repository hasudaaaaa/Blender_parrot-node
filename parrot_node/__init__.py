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
    "version": (0, 1, 0),
    "blender": (5, 2, 0),
    "location": "Shader Editor > Add > Utilities > Parrot",
    "description": "入力カラーに合わせて party parrot が踊る飾りノード",
    "category": "Node",
}

import colorsys
import math
import traceback

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader
from mathutils.geometry import tessellate_polygon

from . import shape as parrot_shape

NODE_IDNAME = "ShaderNodeParrot"
TREE_NAME = ".Parrot Node"          # 中身が空のノードグループ（先頭の . で一覧から隠れる）
NODE_WIDTH = 260
PREVIEW_HEIGHT = 180                 # プレビュー領域の高さ（UI スケール 1 のときの px）
PARROT_SIZE = 160                    # プレビュー内の parrot の大きさ（同上）
DEFAULT_COLOR = (0.807, 0.175, 0.044, 1.0)   # #e8743b（シーンリニア）
UNKNOWN_FILL = (0.45, 0.45, 0.45)    # 上流の色が読めないときの体の色

# ---- レイアウト調整値（UI スケール 1 のときの px。スクリーンショットで合わせた値） ----
HEADER_HEIGHT = 20                   # ノード上端からヘッダー下端まで
PREVIEW_TOP_GAP = 6                  # ヘッダー下端からプレビュー上端まで
PREVIEW_SIDE_PAD = 10                # ノード左右端からプレビューまで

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
        col = layout.column()
        col.scale_y = PREVIEW_HEIGHT / 20.0
        col.label(text="")

    def draw_buttons_ext(self, context, layout):
        pass

    def draw_label(self):
        return "Parrot"


# ---------------------------------------------------------------------------
# 入力色の取得

def read_input_color(node):
    """ノードに入っている色（シーンリニア RGBA）。読めないときは None。"""
    if not node.inputs:
        return None
    sock = node.inputs[0]
    links = [l for l in sock.links if not l.is_muted] if sock.is_linked else []
    if not links:
        return tuple(sock.default_value)
    link = links[0]
    for _ in range(64):  # リルートの連鎖をたどる
        from_node = link.from_node
        if from_node.mute:
            return None
        if from_node.type == 'RGB':
            return tuple(from_node.outputs[0].default_value)
        if from_node.type == 'REROUTE':
            inp = from_node.inputs[0]
            nxt = [l for l in inp.links if not l.is_muted] if inp.is_linked else []
            if not nxt:
                return None
            link = nxt[0]
            continue
        return None  # 画像テクスチャなど、Python から値を評価できない入力
    return None


def _lin_to_srgb(c):
    c = min(max(c, 0.0), 1.0)
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def parrot_state(node):
    """(hue[deg], amp, fill_srgb, known)"""
    col = read_input_color(node)
    if col is None:
        return 0.0, 0.0, UNKNOWN_FILL, False
    srgb = tuple(_lin_to_srgb(c) for c in col[:3])
    h, s, _v = colorsys.rgb_to_hsv(*srgb)
    return h * 360.0, s, srgb, True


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


def _ellipse(cx, cy, rx, ry, n=24):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
            for i in range(n)]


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
        'line': line,
        'eyes': [(e, _triangulate(e)) for e in eyes],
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


def _stroke(line_shader, pts, width, color, viewport, closed):
    if closed:
        pts = list(pts) + [pts[0], pts[1]]
    batch = batch_for_shader(line_shader, 'LINE_STRIP', {"pos": [(x, y, 0.0) for x, y in pts]})
    line_shader.uniform_float("viewportSize", viewport)
    line_shader.uniform_float("lineWidth", width)
    line_shader.uniform_float("color", color)
    batch.draw(line_shader)
    # 鋭い角と線の端を丸い点で埋める（stroke-linejoin / linecap: round の代わり）
    dots = _round_spots(pts, closed)
    if dots and width >= 2:
        ps = _shaders()['point']
        dot = batch_for_shader(ps, 'POINTS', {"pos": dots})
        ps.uniform_float("color", color)
        gpu.state.point_size_set(width)
        dot.draw(ps)


def _round_spots(pts, closed, min_turn_deg=35.0):
    spots = [] if closed else [pts[0], pts[-1]]
    n = len(pts)
    cos_lim = math.cos(math.radians(min_turn_deg))
    rng = range(n) if closed else range(1, n - 1)
    for i in rng:
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        ux, uy = b[0] - a[0], b[1] - a[1]
        vx, vy = c[0] - b[0], c[1] - b[1]
        lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
        if lu < 1e-6 or lv < 1e-6:
            continue
        if (ux * vx + uy * vy) / (lu * lv) < cos_lim:
            spots.append(b)
    return spots


_shader_cache = {}


def _shaders():
    if not _shader_cache:
        _shader_cache['fill'] = gpu.shader.from_builtin('UNIFORM_COLOR')
        _shader_cache['line'] = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        _shader_cache['point'] = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    return _shader_cache


def preview_rect_view(node, scale):
    """プレビュー領域のビュー座標 (x0, y0, x1, y1)。y は上向き。"""
    loc = node.location_absolute
    left = loc.x * scale
    top = loc.y * scale
    width = node.dimensions.x
    x0 = left + PREVIEW_SIDE_PAD * scale
    x1 = left + width - PREVIEW_SIDE_PAD * scale
    y1 = top - (HEADER_HEIGHT + PREVIEW_TOP_GAP) * scale
    y0 = y1 - PREVIEW_HEIGHT * scale
    return x0, y0, x1, y1


def draw_one(context, region, node, scale):
    v2d = region.view2d
    vx0, vy0, vx1, vy1 = preview_rect_view(node, scale)
    rx0, ry0 = v2d.view_to_region(vx0, vy0, clip=False)
    rx1, ry1 = v2d.view_to_region(vx1, vy1, clip=False)
    if rx1 < 0 or ry1 < 0 or rx0 > region.width or ry0 > region.height:
        return
    zoom = (rx1 - rx0) / max(vx1 - vx0, 1e-6)   # 画面 px / ビュー単位
    px = zoom * scale                            # 画面 px / UI px

    sh = _shaders()
    fill = sh['fill']
    line = sh['line']
    viewport = (region.width, region.height)

    # 背景
    bg = _rounded_rect(rx0, ry0, rx1, ry1, 4 * px)
    fill.bind()
    _fill(fill, bg, [(0, i, i + 1) for i in range(1, len(bg) - 1)], BG_COLOR)

    hue, amp, srgb, known = parrot_state(node)
    g = parrot_geometry(hue, amp)

    size = PARROT_SIZE * px
    cx, cy = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    k = size / parrot_shape.VIEWBOX
    ox, oy = cx - size / 2, cy + size / 2

    def tr(pts):
        return [(ox + x * k, oy - y * k) for x, y in pts]

    body = tr(g['body'])
    nose = tr(g['nose'])
    fill.bind()
    _fill(fill, body, g['body_tris'], (*srgb, 1.0))
    _stroke(line, body, 14 * k, INK, viewport, closed=True)
    _stroke(line, tr(g['line']), 12 * k, INK, viewport, closed=False)
    fill.bind()
    for e, tris in g['eyes']:
        _fill(fill, tr(e), tris, INK)
    _fill(fill, nose, g['nose_tris'], NOSE_COLOR)
    _stroke(line, nose, 12 * k, INK, viewport, closed=True)

    # 右下の読み値
    font_px = 11 * px
    if font_px >= 6:
        text = ("H %d°" % round(hue)) if known else "H ?"
        blf.size(0, font_px)
        blf.color(0, *READOUT_COLOR)
        tw, _th = blf.dimensions(0, text)
        blf.position(0, rx1 - 8 * px - tw, ry0 + 6 * px, 0)
        blf.draw(0, text)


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
            draw_one(context, region, node, scale)
        gpu.state.blend_set('NONE')
        gpu.state.point_size_set(1.0)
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
    bpy.types.NODE_MT_category_shader_utilities.append(menu_func)
    _remove_draw_handler()
    bpy.app.driver_namespace[_NS_KEY] = bpy.types.SpaceNodeEditor.draw_handler_add(
        draw_parrots, (), 'WINDOW', 'POST_PIXEL')
    _remove_app_handlers()
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    bpy.app.handlers.frame_change_post.append(_on_frame_change)


def unregister():
    _remove_app_handlers()
    _remove_draw_handler()
    bpy.types.NODE_MT_category_shader_utilities.remove(menu_func)
    bpy.utils.unregister_class(ShaderNodeParrot)
