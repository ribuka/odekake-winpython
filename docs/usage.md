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

## 画面から実行する

`build-offline-gui.bat` をダブルクリックすると、対象フォルダ・依存グループ・設定を選ぶウィンドウが開きます。

1. Project の `Browse...` で、対象プロジェクトのフォルダを選びます(入力欄に直接書いて Enter でも読み込みます)。
2. name・版・Python の版が表示され、Groups と Extras にプロジェクトの依存グループと extras が並びます。
3. 必要な項目を選んで `Build` を押します。ログは下の Log 欄に流れます。
4. 終わると、Result 欄に出力先と SHA-256 が出ます。`Open folder` で出力先を開き、`Copy SHA-256` で SHA-256 をコピーできます。

- 各項目の初期値は、設定ファイル(`config\settings.toml` と `settings.local.toml`)の値です。
- 起動時にコンソールが一瞬だけ開き、すぐに閉じます。
- `uvw`(uv に付属)が PATH にないときは、環境変数 `UV_PROJECT_ENVIRONMENT` が未設定で、このリポジトリに `.venv\Scripts\pythonw.exe` があれば、それで開きます。どちらかを満たさなければ、理由を出して止まります。
- `Build` を押すと、そのプロジェクトに固有の値を覚え、次に同じプロジェクトを開いたときに戻します。
  - 覚える値: Groups、Extras、Exclude、Import name、Python の版、Source とリモートのブランチ
  - 覚えない値: Installer、Output の各項目、export-ignore の扱い。毎回、設定ファイルの値で始まります。変えたいときは設定ファイルに書きます。
  - 値を戻したときは、Project 欄に `Using the values from the last build of this project.` と出ます。隣の `Reset to settings` を押すと、初期値(設定ファイルと、起動時に渡したオプションの値)に戻り、覚えた値も消えます。
  - 別のプロジェクトに切り替えたとき、そのプロジェクトの覚えた値がなければ、覚える対象の値は初期値に戻ります。前のプロジェクトの値は引き継ぎません。
  - `--gui` と一緒に渡したオプションは、最初に開くプロジェクトについてだけ、覚えた値より優先します。
  - 覚えた値は `.build\window-state.json` にあります。`build-offline.bat` でのビルドには影響しません。
- Command 欄には、同じビルドになる `build-offline.bat` のコマンドが出ます(`Copy` でコピー)。すべての設定を引数で書くので、設定ファイルが違う PC でも同じ結果になります。
  - ただし、Python が `Auto` のときは `--python-version` を書きません。
  - コマンドプロンプト(cmd.exe)向けです。PowerShell では、`.\build-offline.bat` と書く必要があり、引用符の規則も違うので、そのままでは使えないことがあります。
  - `"` か `%` を含む値があると、コマンドが別の値になることがあるので、Command 欄の下に、該当する引数名を黄色で出します。画面からのビルドには影響しません。
- Groups と Extras:
  - `(default)` は、pyproject の `[tool.uv] default-groups` にあるグループです。目印だけで、チェックの有無には影響しません。最初にチェックが付くのは、覚えた値があればその選択、なければ設定ファイルの `groups` / `extras` にあるものです(起動時に渡したオプションの優先は上のとおり)。
  - 設定ファイルか覚えた値にあって、プロジェクトにない名前は、黄色で知らせ、ビルドには渡しません。
- Source を `Remote branch` にすると、グループや版は、最後に fetch した `<remote_ref>` の内容から読みます。画面では fetch しません(fetch はビルドの開始時に行います)。
  - その ref を読めないときや、フォルダがリポジトリの最上位でないときは、作業ツリーから読んで、理由を黄色で出します。
- `Advanced` を開くと、Python の版、Import name、Exclude(1行に1パターン)、export-ignore の扱いを変えられます。
  - Exclude のパターンにカンマがあると、`--exclude a,b` と同じく、カンマで分けた別々のパターンになります。該当するパターンを、欄の下に黄色で出します。
- 同じウィンドウで、何度でもビルドできます。
- `Cancel` を押すと、確認なしでビルドを止めます。止まると、Result 欄に `Cancelled.` とログのパスが出ます。
  - 途中で止まるもの: 実行中のコマンド(uv や git、`winpython.7z` を作る tar など)と、WinPython のダウンロード
  - 終わるのを待ってから止まるもの: WinPython の展開、`winpython.zip` と外側の ZIP の作成、Microsoft Defender のスキャンなど
  - 作業フォルダ(`.build\work\`)が残っていても、次のビルドで置き換わります。
  - ZIP を書き終えた後(スキャン中など)に止めたときは、ZIP が出力先に残ります。
- ビルド中にウィンドウを閉じると、確認のうえで、同じようにビルドを止めてから閉じます。10 秒待っても止まらないときは、そのまま閉じます。
- 起動できなかったとき:
  - uv の段階の失敗は、コンソールにエラーを出して止まります。
  - それより後の失敗(設定ファイルの誤りなど)は、メッセージボックスに出し、`logs\` にも書きます。
- `build-offline.bat` を引数なしで実行したときにも、このウィンドウを開くことができます。設定ファイルの `startup_ui` で切り替えます([設定](config.md#設定ファイル)を参照)。

## コマンドで実行する

```bat
build-offline.bat --project-root D:\work\myproject
```

主なオプション:

| オプション | 説明 |
|---|---|
| `--project-root <フォルダ>` | 対象プロジェクト。省略するとフォルダ選択ダイアログが出ます(`startup_ui = "window"` のときはウィンドウが開きます) |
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
| `--gui` | ウィンドウを開く。一緒に渡したオプションは、ウィンドウの初期値になります([画面から実行する](#画面から実行する)を参照) |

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
