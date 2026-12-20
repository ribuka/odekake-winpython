# <img src="docs/icon.svg" alt="" width="40" align="top"> odekake-winpython

uv プロジェクトを、インターネットにつながらない Windows PC へ持ち出すための ZIP にするスクリプトです。
Python の実行環境には WinPython(dot 版)を使い、依存ライブラリを入れた状態で同梱します。

## Quickstart

```powershell
# 前提: Windows で、git と uv に PATH が通っていること(Python は uv が用意します)
git clone https://github.com/ribuka/odekake-winpython.git
cd odekake-winpython
# 対象プロジェクトの ZIP を作る(初回は WinPython をダウンロードします)
# build-offline.bat をダブルクリックすると、フォルダ選択ダイアログで対象を選べます
# build-offline-gui.bat をダブルクリックすると、依存グループや設定を選べるウィンドウが開きます
.\build-offline.bat --project-root <対象プロジェクトのフォルダ>
# 出力先(既定はダウンロードフォルダ)と SHA-256 が、最後に表示されます
```

## Docs

- [使い方](docs/usage.md): ZIP を作る PC の前提、対象プロジェクトの条件、実行のしかたとオプション、リモートのブランチから作る方法、出力される ZIP
- [設定](docs/config.md): 設定ファイルのキーと優先順位、依存のインストール方法、WinPython のアーカイブ形式・不要なファイルの削除・キャッシュ
- [持ち出し先での準備](docs/offline.md): ZIP の展開と確認、プロジェクトのメタデータ(dist-info)
- [Microsoft Defender によるスキャン](docs/virus-scan.md): 完成した ZIP のスキャンと証跡
- [開発](docs/development.md): このリポジトリを修正する人向けの、テストとチェックの実行
- [設計メモ](docs/spec.md): 設計の判断の理由と、調べて分かった事実
