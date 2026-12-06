# Blender Parrot Node

Blender のシェーダーエディタに「Parrot」ノードを追加するアドオン。
入力されたカラーに合わせて、ノード内に描かれた party parrot（ベクター）が首を振り、色が変わる。

下の仕様と決定事項は、claude.ai のチャットで UI を詰めた結果をまとめたもの。

## 仕様

- ノード名は `Parrot`。ソケットは **カラー入力 1 つだけ**（出力なし）。
- ノード本体にプレビュー領域（モックでは約 240×180 px）を持ち、そこに parrot を描く。
- 入力色と見た目の対応:
  - **Hue → ダンスの位相**（0〜360° で 1 周）。Hue を変えると首が振れる
  - **Saturation → 揺れの大きさ**（彩度 0 なら中間姿勢で静止）
  - **体の塗り＝入力色そのもの**（Value は体の明るさとしてそのまま反映）
- **色が変わったときだけ動く**。時間経過で自動的に踊る機能（Animate / Speed）は入れない。これがこのノードの面白さなので、勝手に足さないこと。
- 入力色の取得:
  - 未接続 → ソケットの `default_value`
  - 接続あり → 上流ノードの値を読む（RGB ノードならその出力値）。Python からシェーダーグラフは評価できないので、読めない入力（画像テクスチャなど）の扱いは要検討

## 実装方針（チャットで合意したもの）

- ノード型は `ShaderNodeCustomGroup` を継承（中身は空のノードグループ）。シェーディングには影響しない飾りノード。
- ノード内に任意の描画はできないので、`draw_buttons` で空行などを入れてスペースを確保し、`SpaceNodeEditor.draw_handler_add` からその位置に `gpu` で描く。
  - ノード座標 → 画面座標は `region.view2d.view_to_region` と UI スケール（`preferences.system.ui_scale` / dpi）の補正が必要。
- parrot の形状は `docs/parrot_shape_reference.js` の `shape(hue, amp)` を Python に移植する。
  - SVG パス（`M` / `c` / `C` / `H` / `z`、相対・絶対混在）を点列に展開する処理を書く。ベジェは適当な分割数で折れ線化。
  - 塗りは `mathutils.geometry.tessellate_polygon` で三角形分割して描く。
  - 黒い輪郭（線幅 12〜14 / viewBox 480）は `gpu` の太線シェーダー（`POLYLINE_UNIFORM_COLOR` 系）で描く。
- 再描画は入力色が変わったときだけでよい（色の変化を検知して `area.tag_redraw()`）。

## アドオンがない環境での互換性

- 未登録のカスタムノードは「Undefined」ノードとして読み込まれるが、Parrot ノードは出力を持たず Material Output への経路に入らないので、マテリアルの結果は変わらない想定。
- 実装後に「アドオンを無効化して .blend を開き、レンダー結果が同じか」を確認すること。
- 代替案（未採用）: 空のふつうのノードグループ＋マーカーで判定する方式。未定義ノードにはならないが、ノード内にプレビュー領域を確保できないので見送った。

## 参照

- parrot のベクターと動きの元: https://github.com/saka-naname/pgomocha-psparrot （Photoshop UXP プラグイン、Apache-2.0）
  - `src/components/Parrot.jsx`: 480×480 の SVG。`mat1`〜`mat8` で hue に応じて座標を変形
  - `src/panels/PsParrot.jsx`: Photoshop の描画色を 30fps でポーリングして hue と塗り色を渡している
  - 流用するので、ライセンス表記を残し、変更点を明記すること（`docs/parrot_shape_reference.js` の冒頭に記載済み）。
- UI モック: `docs/mockup/`（元は claude.ai のデザインキャンバス https://claude.ai/artifact/MgL5vWuD3U7Crn9CKcx4g7 ）
  - `index.html`: ブラウザで直接開けるスタンドアロン版。hue / saturation スライダーと未接続ノードの色を動かして、parrot の動きを確認できる。見た目の正解はこれ。
  - `Main.dc.html` / `canvas.json`: キャンバス上のソースそのまま（キャンバス専用の形式なので単体では開けない。記録用）。
  - Blender ダークテーマ風。RGB ノード → Parrot ノード（接続あり）と、未接続の Parrot ノードの 2 例。
  - ノード構成は上から: ヘッダー（`Parrot`、色 #3d4d63）→ プレビュー領域（背景 #232323）→ `Color` 入力ソケット（未接続時は色見本）。

## 決定事項（実装時）

- 開発の主対象は Blender 5.2（5.2.2 LTS）。配布版は 4.2 以上で入る（`blender_version_min = "4.2.0"`。拡張機能の形式が 4.2 からなので、これより下げられない）。
  - 4.2 / 4.5 / 5.0 / 5.1 / 5.2 で、インストール・有効化・上流ノードの計算・画面への描画・色を変えたときの再描画・フレーム内の位置を確認済み。
  - 4.x の違いへの対応: 「追加」メニューに「ユーティリティ」がないので「コンバーター」に入れる（`_add_menu()`）。`location_absolute` は 4.4 からなので、ない場合は親フレームの位置を足して求める（`_location_absolute()`）。
  - 5.0 以前はヘッダー色に `color_tag` が効かず、ノードグループの色（赤紫）になる。見た目だけなので放置。
  - 新しい API を使うときは、古いバージョンにもあるか確かめ、ない場合の代わりを用意すること。
- 実装は `parrot_node/`（`__init__.py` = ノード・描画・再描画、`shape.py` = 形状と SVG パスの点列化、`evaluate.py` = 上流ノードの値の計算）。
- Hue / Saturation は、入力色（シーンリニア）を sRGB に変換してから HSV で求める（カラーピッカーの表示と揃えるため）。モックは HSL で明度を 25〜70% に制限しているが、仕様どおり体の色は入力色そのもの。
- 再描画は `depsgraph_update_post` / `frame_change_post` で Parrot ノードの入力色を比べ、変わったときだけノードエディタを `tag_redraw()` する。
- 上流ノードは `evaluate.py` で計算する。目標は「同じ線をプリンシプル BSDF のベースカラーにつないだときの色」と一致すること。式は Cycles（SVM）に合わせ、Cycles で実際にレンダーした色と比べて一致を確認済み（Mix の全合成モード、旧 MixRGB、HSV（色相/彩度/明度）、反転、ガンマ、明るさ/コントラスト、RGB カーブ、フロートカーブ、カラーランプ、カラー合成/分離、RGB to BW、Math、Map Range（フロート）、Clamp、XYZ 合成/分離、ノードグループ、リルート、ミュート、型の暗黙変換）。EEVEE との比較はしていない。
  - ノードを足すときは `_Evaluator` に `_node_<node.type>` を書き、Cycles のレンダー結果と比べること。
- 上流値を読めない入力（画像テクスチャ、テクスチャ座標・属性など、場所やレンダーで値が変わるノード）は、ひとまず灰色・静止・`H ?` 表示にした（暫定。変えたければ `parrot_state()` / `UNKNOWN_FILL`）。
- プレビュー下端の表示: 左下に HEX（sRGB）、右下に H / S / V（カラーピッカーと同じ sRGB 基準。V は 1 を超えることがある）。幅が足りないときは HEX を省く。
- プレビューの大きさはノードの幅に比例する（`preview_size_ui()`）。標準の幅 260 で高さ 180・parrot 160。上下の余白 20 は幅によらず一定（下端の文字のため）。
- ヘッダー色は空のノードグループの `color_tag = 'CONVERTER'`（青系）で付ける。
- ノードの位置・大きさ（`location_absolute` × UI スケール、`dimensions`）はビュー座標で、UI スケール 1.0 / 1.5 とズームを変えて位置が合うことを確認済み。
- 開発中は Blender 5.2 の `scripts/addons/parrot_node` にこのリポジトリの `parrot_node` へのジャンクションを張っている。コード変更後は、アドオンの無効化→`sys.modules` から削除→有効化で再読み込みする。
- parrot は 4 倍の解像度で画像（GPUOffScreen）に描き、自作シェーダーで 4×4 ピクセルの平均を取って等倍で貼る（輪郭と目のギザギザ対策）。太線は Blender の太線シェーダーを使わず、線分の長方形＋頂点の円を三角形で作っている。画像はノードごとにとっておき、色か大きさが変わったときだけ描き直す。
- **画面の描画中（draw handler の中）で GPUOffScreen / GPUFrameBuffer を bind しないこと。** 抜けたあと Blender の描画先が戻らず、そのフレームの parrot が消える（チラつきの原因、検証済み）。画像は `depsgraph_update_post` / `frame_change_post`（色が変わった直後、再描画の前）で `prerender_visible()` が作る。描画中に画像がないとき（ズーム直後など）は、そのフレームだけ直接描いて、タイマーで画像を作る。
- 計測（Blender 5.2.2、この PC）: 色 1 回の変更あたり、画像の準備 約 5.8 ms（うち形状の計算 約 3.5 ms）＋ノードエディタの再描画 約 1.3 ms。60fps の 1 フレーム（16.7 ms）に収まる。
- 配布は拡張機能（Extension）形式。`parrot_node/blender_manifest.toml`（id `parrot_node`、Apache-2.0）。`blender --command extension build --source-dir parrot_node --output-dir dist` で zip を作る（`dist/` が無いと失敗するので先に作る）。`parrot_node/LICENSE` はルートの LICENSE のコピー（zip に同梱するため）。バージョンは manifest と `bl_info` の両方を上げる。
  - 拡張機能として入れるとモジュール名は `bl_ext.user_default.parrot_node` になる。コード内でモジュール名 `parrot_node` を決め打ちしないこと（import は相対で）。
  - 別環境での動作確認は `BLENDER_USER_RESOURCES` を一時フォルダにして `extension install-file` → `-b --python` で確認した（普段の Blender の設定を汚さない）。
- プレビュー位置の調整値は `HEADER_HEIGHT` / `PREVIEW_TOP_GAP` / `PREVIEW_SIDE_PAD`（UI スケール 1 の px）。

## 未確定

- 読めない入力の見せ方（上の暫定案でよいか）。

## 開発者について

- 開発者はプログラマーではなく、Claude Code で vibe coding している。説明は日本語で、何をしたか・どう試せばいいかを具体的に書くこと。
