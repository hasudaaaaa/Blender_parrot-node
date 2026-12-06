# Blender Parrot Node

A decorative Blender shader node: a party parrot that dances to the input color (hue → dance phase, saturation → swing, body = the color itself). Blender 4.2+. Install the zip from [Releases](https://github.com/hasudaaaaa/Blender_parrot-node/releases) via *Preferences > Add-ons > Install from Disk*.

Blender のシェーダーエディタに「Parrot」ノードを追加するアドオンです。
入力カラーに合わせて、ノードの中の party parrot が首を振り、体の色が変わります。
シェーディングには影響しない飾りのノードです。

- **Hue → ダンスの位相**（0〜360° で 1 周）
- **Saturation → 揺れの大きさ**（彩度 0 なら中間姿勢で静止）
- **体の色 = 入力色そのもの**
- 動くのは色が変わったときだけです（時間経過で勝手に踊ることはありません）

対象: Blender 4.2 以上（4.2 / 4.5 / 5.0 / 5.1 / 5.2 で動作確認）

- Blender 4.2〜4.5 では「追加 > コンバーター > Parrot」にあります（5.0 以降は「ユーティリティ」）
- Blender 5.0 以前では、ノードのヘッダーの色が青ではなく、ノードグループの色（赤紫）になります

## インストール

1. [Releases](https://github.com/hasudaaaaa/Blender_parrot-node/releases) から `parrot_node-x.y.z.zip` をダウンロードする（zip は展開しない）
2. Blender の「編集 > プリファレンス > アドオン」右上の「∨」メニューから「ディスクからインストール」を選び、その zip を指定する
   - zip を Blender のウィンドウにドラッグ＆ドロップしても入れられます
3. 一覧に「Parrot Node」が出て有効になっていれば完了

## 配布用 zip の作り方（開発者向け）

アドオンは Blender の拡張機能（Extension）の形式です。設定は `parrot_node/blender_manifest.toml` にあります。
バージョンを上げるときは、ここの `version` と `__init__.py` の `bl_info` の `version` を揃えます。

```
mkdir dist
blender --command extension validate parrot_node
blender --command extension build --source-dir parrot_node --output-dir dist
```

`dist/parrot_node-<version>.zip` ができます（`dist/` は git に入れません）。

開発中は、`%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons\parrot_node` に、このリポジトリの `parrot_node` フォルダへのジャンクションを張っています。
配布用 zip を同じ Blender に入れて試すときは、先にこちらを無効にしてください（同じノードが 2 回登録されてぶつかります）。

## 使い方

シェーダーエディタで「追加 > ユーティリティ > Parrot」を選びます（Blender 4.x では「追加 > コンバーター > Parrot」）。

- 何もつながっていなければ、ノードの `Color` ソケットの色で踊ります
- ほかのノードをつなぐと、そのノードの出す色で踊ります。プリンシプル BSDF のベースカラーにつないだときと同じ色になるように計算しています
  - 読めるノード: RGB、値、Mix（全合成モード）、HSV（色相/彩度/明度）、反転、ガンマ、明るさ/コントラスト、RGB カーブ、フロートカーブ、カラーランプ、カラー合成/分離、RGB to BW、Math、Map Range、Clamp、XYZ 合成/分離、ノードグループ、リルート（ミュートしたノードも素通しとして扱います）
- 画像テクスチャやノイズテクスチャなど、場所によって色が変わるノードが途中にある場合は、灰色・静止・右下の表示が `H ?` になります
- プレビューの下に、左下に色の HEX、右下に H（色相）/ S（彩度）/ V（明度）を表示します。ノードの幅が狭いときは HEX を省きます
- ノードの幅を広げると、parrot も比例して大きくなります（標準の幅 260 で今までと同じ大きさ）

## 補足

- ノードのヘッダー色は、Blender の用意した色から、モックの #3d4d63 に近い青（コンバーター用の色）を選んでいます。テーマによって見た目は変わります
- ノードを折りたたんだときや、オプションを隠したとき（ノードの「オプション切替」）は parrot を描きません
- parrot の絵はノードの上に重ねて描いているので、ほかのノードを Parrot ノードの上に重ねても、parrot は手前に見えます
- アドオンを無効にした環境で .blend を開くと、Parrot ノードは「未定義」ノードになりますが、マテリアルの結果は変わりません（確認済み）

## ライセンス

Apache License 2.0（[LICENSE](LICENSE)）

parrot のベクターと動きは [saka-naname/pgomocha-psparrot](https://github.com/saka-naname/pgomocha-psparrot)（Apache-2.0）の
`src/components/Parrot.jsx` を元にしています。変更点は `parrot_node/shape.py` と `docs/parrot_shape_reference.js` の冒頭に書いてあります。
