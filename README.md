# Blender Parrot Node

Blender のシェーダーエディタに「Parrot」ノードを追加するアドオンです。
入力カラーに合わせて、ノードの中の party parrot が首を振り、体の色が変わります。
シェーディングには影響しない飾りのノードです。

- **Hue → ダンスの位相**（0〜360° で 1 周）
- **Saturation → 揺れの大きさ**（彩度 0 なら中間姿勢で静止）
- **体の色 = 入力色そのもの**
- 動くのは色が変わったときだけです（時間経過で勝手に踊ることはありません）

対象: Blender 5.2

## インストール

1. `parrot_node` フォルダを zip にまとめる（zip の中身が `parrot_node/__init__.py` になるようにする）
2. Blender の「編集 > プリファレンス > アドオン」の右上メニューから「ディスクからインストール」を選び、その zip を指定する
3. 「Parrot Node」を有効にする

開発中は、`%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons\parrot_node` に、このリポジトリの `parrot_node` フォルダへのジャンクションを張っています。

## 使い方

シェーダーエディタで「追加 > ユーティリティ > Parrot」を選びます。

- 何もつながっていなければ、ノードの `Color` ソケットの色で踊ります
- ほかのノードをつなぐと、そのノードの出す色で踊ります。プリンシプル BSDF のベースカラーにつないだときと同じ色になるように計算しています
  - 読めるノード: RGB、値、Mix（全合成モード）、HSV（色相/彩度/明度）、反転、ガンマ、明るさ/コントラスト、RGB カーブ、フロートカーブ、カラーランプ、カラー合成/分離、RGB to BW、Math、Map Range、Clamp、XYZ 合成/分離、ノードグループ、リルート（ミュートしたノードも素通しとして扱います）
- 画像テクスチャやノイズテクスチャなど、場所によって色が変わるノードが途中にある場合は、灰色・静止・右下の表示が `H ?` になります
- プレビューの下に、左下に色の HEX、右下に H（色相）/ S（彩度）/ V（明度）を表示します。ノードの幅が狭いときは HEX を省きます

## 補足

- ノードのヘッダー色は、Blender の用意した色から、モックの #3d4d63 に近い青（コンバーター用の色）を選んでいます。テーマによって見た目は変わります
- ノードを折りたたんだときや、オプションを隠したとき（ノードの「オプション切替」）は parrot を描きません
- parrot の絵はノードの上に重ねて描いているので、ほかのノードを Parrot ノードの上に重ねても、parrot は手前に見えます
- アドオンを無効にした環境で .blend を開くと、Parrot ノードは「未定義」ノードになりますが、マテリアルの結果は変わりません（確認済み）

## ライセンス

Apache License 2.0（[LICENSE](LICENSE)）

parrot のベクターと動きは [saka-naname/pgomocha-psparrot](https://github.com/saka-naname/pgomocha-psparrot)（Apache-2.0）の
`src/components/Parrot.jsx` を元にしています。変更点は `parrot_node/shape.py` と `docs/parrot_shape_reference.js` の冒頭に書いてあります。
