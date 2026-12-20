# 使い方

ZIP を作る PC の前提、対象プロジェクトの条件、実行のしかたとオプション、出力される ZIP について書きます。

## 必要なもの(ZIP を作る PC)

- Windows
- `git` と `uv` に PATH が通っていること
  - スクリプト自体は Python(3.11 以上)で書かれていますが、Python は uv が用意するので、別に入れる必要はありません。動かすときは、このリポジトリの `.python-version` の版を使います。
- インターネット接続(初回に WinPython をダウンロードするため。2回目以降は `.build\` のキャッシュを使います)

## 対象プロジェクトの条件

- `pyproject.toml` と `uv.lock` がある
- git リポジトリである
- 作業ツリーから作る場合は、未コミットの変更や未 add のファイルがないこと(gitignore の対象は除く)
- 自分のコードが `src\` の下にある(`[build-system]` を持つ構成)
- `uv build --wheel` で wheel を作れる(ZIP に入れるファイルだけで作れること。[プロジェクトのメタデータ(dist-info)](offline.md#プロジェクトのメタデータdist-info)を参照)
- `src\odekake\cli.py` の `WINPYTHON_TABLE` に載っている版(現在は 3.12 / 3.13 / 3.14 など)を使う(`.python-version` などで指定)。ほかの版は URL と SHA-256 を追加すれば使える

## ダブルクリックで実行する

1. `build-offline.bat` をダブルクリックします。
2. フォルダ選択ダイアログで、対象プロジェクトのフォルダを選びます。
3. 終わると、ポップアップに出力先と SHA-256 が表示されます。

出力先は、既定ではダウンロードフォルダです。

## コマンドで実行する

```bat
build-offline.bat --project-root D:\work\myproject
```

主なオプション:

| オプション | 説明 |
|---|---|
| `--project-root <フォルダ>` | 対象プロジェクト。省略するとフォルダ選択ダイアログが出ます |
| `--source worktree` / `--source remote` | 作業ツリー / fetch したリモートのブランチから作る(既定は `worktree`) |
| `--remote-ref origin/main` | `remote` のときに使うリモートのブランチ(既定は `origin/main`) |
| `--output-dir <フォルダ>` | 出力先(既存のフォルダを指定) |
| `--groups a b` | 含める依存グループ。既定では dev も含めません |
| `--extras a b` | 含める extras |
| `--exclude "docs/**" tests` | ZIP から除外するファイル(git pathspec の書式) |
| `--include-export-ignored` | `.gitattributes` で `export-ignore` が付いたファイルも入れる(既定では入れない) |
| `--python-version 3.13` | Python のバージョンを指定(`.python-version` より優先) |
| `--import-name <名前>` | 動作確認で import するパッケージ名(既定は pyproject の name) |
| `--installer uv` / `--installer pip` | 依存を入れる方法(既定は `uv`。[依存のインストール方法](config.md#依存のインストール方法)を参照) |
| `--winpython-archive-format zip` / `--winpython-archive-format 7z` | WinPython を入れるアーカイブの形式(既定は `zip`。[WinPython のアーカイブ形式](config.md#winpython-のアーカイブ形式)を参照) |
| `--prune-winpython` / `--no-prune-winpython` | WinPython の不要なファイルを削除する / しない([WinPython の不要なファイルの削除](config.md#winpython-の不要なファイルの削除)を参照) |
| `--virus-scan` / `--no-virus-scan` | 完成した ZIP を Microsoft Defender でスキャンし、証跡を保存する(既定は無効) |
| `--no-popup` | 終了時のポップアップを出さない |
| `--config-path <ファイル>` | 設定ファイル(既定は `config\settings.toml`。同じフォルダの `settings.local.toml` も読みます) |

- `--groups` などの複数の値は、`--groups a b`、`--groups a --groups b`、`--groups a,b` のどれでも指定できます。
- 真偽値のオプションは、`--prune-winpython` / `--no-prune-winpython` のように、`--no-` を付けると設定ファイルの値を打ち消せます。
- すべてのオプションは `build-offline.bat --help` で確認できます。

0.1.x(PowerShell 版)からは、オプションの名前が変わりました(`-ProjectRoot` → `--project-root` など)。設定ファイルは、廃止した `trackedOnly` を除けばそのまま使えます。

## リモートのブランチから作る

```bat
build-offline.bat --project-root D:\work\myproject --source remote --remote-ref origin/main
```

選んだ手元のリポジトリで指定リモートを fetch し、`.build\work\source\` にローカル clone して、そのブランチのコミットから ZIP を作ります。手元のファイルやブランチは変更しませんが、元のリポジトリの remote-tracking ref は更新します。未コミットの変更や未 add のファイルは含めません。名前・バージョン・Python の版・依存・`.gitattributes` も、そのコミットの内容を使います。

毎回リモートから作るには、`config\settings.local.toml` に次を書きます。ダブルクリックでも同じ設定が使われ、ダイアログでは clone 元の手元のリポジトリを選びます。

```toml
source = "remote"
remote_ref = "origin/main"
```

- 一度だけ作業ツリーから作るには `--source worktree` を指定します。
- `origin/master` や `upstream/main` も指定できます。タグ、手元のブランチ、`origin/HEAD` は指定できません。
- `remote` はリポジトリ最上位のプロジェクトだけに対応します。サブフォルダを選ぶと fetch 前にエラーにします。作業ツリーモードでは従来どおりサブフォルダも選べます。
- fetch が失敗した場合は停止します。保存済みの古い ref では続けません。
- `exclude` と `include_export_ignored` は通常どおり使えます。
- clone 外を指す `uv.lock` の path 依存はエラーにします。リポジトリ内の相対パスのワークスペースメンバーは使えます。
  clone に存在しない path 依存(gitignore された wheel など)も事前にエラーにします。
- サブモジュールの中身は含みません。Git LFS はポインタファイルが入る可能性があります。
- 作業用 clone は成功時に削除し、失敗時には調査用に残します。

どちらの source でもコミット SHA をログに出し、完了ポップアップにも source と SHA(remote では ref も)を表示します。作業ツリーでは clean / dirty も記録します。作業ツリーが clean でない場合は、WinPython の準備より前にエラーで停止します。`git status --porcelain --untracked-files=all` の出力が空であることが必須で、未コミットの変更と未 add のファイルが対象です。Git の未追跡ファイルの表示設定にかかわらず検査します。gitignore の対象は数えません。エラーには概要とファイル件数だけを出し、ファイル名や差分は出しません。サブフォルダを選んだ場合もリポジトリ全体を確認します。コミットがないプロジェクトも、必須ファイルが未コミットのため停止します。

`trackedOnly` 設定と `--tracked-only` / `--no-tracked-only` は廃止しました。以前の設定ファイルに `trackedOnly` がある場合は削除してください。clean の条件を解除するオプションはありません。

## 出力される ZIP

ファイル名は `<name>-<version>_yyyymmddTHHmmss.zip` です。中身は次のとおりです。

```
myproject-1.0.0_20261006T120000.zip
├─ winpython.zip   ← WinPython と依存ライブラリ(7z を選んだときは winpython.7z)
├─ src\            ← 自分のコード
└─ (その他、gitignore されていないファイル。`.gitattributes` で export-ignore のものを除く)
```

SHA-256 は ZIP には入りません。画面・ポップアップ・ログ(`logs\`)に出るので、必要なら控えてください。
