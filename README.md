# <img src="docs/icon.svg" alt="" width="40" align="top"> odekake-winpython

uv プロジェクトを、インターネットにつながらない Windows PC へ持ち出すための ZIP にするスクリプトです。
Python の実行環境には WinPython(dot 版)を使い、依存ライブラリを入れた状態で同梱します。

設計の判断の理由や、調べて分かった事実は [docs/spec.md](docs/spec.md) にまとめています。

## 必要なもの(ZIP を作る PC)

- Windows
- `git` と `uv` に PATH が通っていること
  - スクリプト自体は Python(3.11 以上)で書かれていますが、Python は uv が用意するので、別に入れる必要はありません。
- インターネット接続(初回に WinPython をダウンロードするため。2回目以降は `.build\` のキャッシュを使います)

## 対象プロジェクトの条件

- `pyproject.toml` と `uv.lock` がある
- git リポジトリである
- 作業ツリーから作る場合は、未コミットの変更や未 add のファイルがないこと(gitignore の対象は除く)
- 自分のコードが `src\` の下にある(`[build-system]` を持つ構成)
- `uv build --wheel` で wheel を作れる(ZIP に入れるファイルだけで作れること。下の「プロジェクトのメタデータ(dist-info)」を参照)
- `src\odekake\cli.py` の `WINPYTHON_TABLE` に載っている版(現在は 3.12 / 3.13 / 3.14 など)を使う(`.python-version` などで指定)。ほかの版は URL と SHA-256 を追加すれば使える

## 使い方

### ダブルクリックで実行する

1. `build-offline.bat` をダブルクリックします。
2. フォルダ選択ダイアログで、対象プロジェクトのフォルダを選びます。
3. 終わると、ポップアップに出力先と SHA-256 が表示されます。

出力先は、既定ではダウンロードフォルダです。

### コマンドで実行する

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
| `--installer uv` / `--installer pip` | 依存を入れる方法(既定は `uv`。下の「依存のインストール方法」を参照) |
| `--winpython-archive-format zip` / `--winpython-archive-format 7z` | WinPython を入れるアーカイブの形式(既定は `zip`。下の「WinPython のアーカイブ形式」を参照) |
| `--prune-winpython` / `--no-prune-winpython` | WinPython の不要なファイルを削除する / しない(下の「WinPython の不要なファイルの削除」を参照) |
| `--virus-scan` / `--no-virus-scan` | 完成した ZIP を Microsoft Defender でスキャンし、証跡を保存する(既定は無効) |
| `--no-popup` | 終了時のポップアップを出さない |
| `--config-path <ファイル>` | 設定ファイル(既定は `config\settings.toml`。同じフォルダの `settings.local.toml` も読みます) |

- `--groups` などの複数の値は、`--groups a b`、`--groups a --groups b`、`--groups a,b` のどれでも指定できます。
- 真偽値のオプションは、`--prune-winpython` / `--no-prune-winpython` のように、`--no-` を付けると設定ファイルの値を打ち消せます。
- すべてのオプションは `build-offline.bat --help` で確認できます。

0.1.x(PowerShell 版)からは、オプションの名前が変わりました(`-ProjectRoot` → `--project-root` など)。設定ファイルは、廃止した `trackedOnly` を除けばそのまま使えます。

### 設定ファイル

毎回同じオプションを使う場合は、設定ファイルに書けます。キー名は、オプション名の `-` を `_` にした形です(`initial_dir` にはオプションがありません)。

| キー | オプション |
|---|---|
| `output_dir` | `--output-dir` |
| `source` | `--source` |
| `remote_ref` | `--remote-ref` |
| `groups` / `extras` / `exclude` | `--groups` / `--extras` / `--exclude` |
| `include_export_ignored` | `--include-export-ignored` |
| `python_version` | `--python-version` |
| `import_name` | `--import-name` |
| `installer` | `--installer` |
| `winpython_archive_format` | `--winpython-archive-format` |
| `prune_winpython` | `--prune-winpython` |
| `virus_scan` | `--virus-scan` |
| `no_popup` | `--no-popup` |
| `initial_dir` | (なし) |

- `config\settings.toml` … 共通の設定(コミットされるので個人のパスは書かない)
- `config\settings.local.toml` … 個人用の設定(git の管理外)

例(`config\settings.local.toml`):

```toml
output_dir = 'D:\export'
```

0.2.1 から設定形式を TOML、キー名を snake_case に変更しました。旧 JSON 設定は読み込みません(残っていても警告しません)。個人用設定は `settings.local.toml` に書き直してください。古い camelCase キーは未知のキーとしてエラーになります。

優先順位は「オプション > settings.local.toml > settings.toml > 既定値」です。

フォルダ選択ダイアログの初期位置は、`initial_dir` で指定できます(オプションはありません)。
個人のパスなので `config\settings.local.toml` に書きます。`%USERPROFILE%` などの環境変数が使えます。
絶対パスで書いてください。フォルダがないときは、警告を出して初期位置なしでダイアログを開きます。

```toml
initial_dir = '%USERPROFILE%\repos'
```

### リモートのブランチから作る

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

### 依存のインストール方法

既定では、`uv sync` で WinPython に依存を入れます(`installer = "uv"`)。
`[tool.uv.sources]` と `[[tool.uv.index]]`(`explicit = true`)で指定した非公開の index にあるパッケージも入ります。
index の認証は、普段の `uv sync` と同じもの(`UV_INDEX_<NAME>_USERNAME` などの環境変数、keyring、`uv auth` など)を使います。

uv で問題が出たときは、従来の pip でも入れられます。

```toml
installer = "pip"
```

pip では、PyPI 以外の index にあるパッケージは入りません。そうした依存があると、WinPython をダウンロードする前にエラーで止まります。
どちらの方法でも、依存の一覧は `uv export` で uv.lock から書き出し、ログに残します。

### WinPython のアーカイブ形式

既定では、WinPython を `winpython.zip` にして外側の ZIP に入れます。
`winpython_archive_format = "7z"` にすると、代わりに `winpython.7z` を入れます。zip より 4 割ほど小さくなります。

```toml
winpython_archive_format = "7z"
```

- 7z は Windows 標準の `C:\Windows\System32\tar.exe` で作ります。7-Zip は要りません。
- この PC の `tar.exe` が 7z を作れないとき(古い Windows など)は、WinPython をダウンロードする前にエラーで止まります。zip に切り替わることはありません。
- 持ち出し先で 7z を展開する手段(7-Zip など)が要ります。`Expand-Archive` では展開できません(下の「持ち出し先での準備」を参照)。

### WinPython の不要なファイルの削除

`config\settings.toml` で `prune_winpython = true` にしているので、通常は WinPython の最上位から次のファイルとフォルダを削除します。
展開したときに、使わないファイルが目に入らないようにするためです。

- 削除する: `Jupyter Lab.exe`, `Jupyter Notebook.exe`, `Spyder.exe`, `Spyder reset.exe`, `VS Code.exe`, `notebooks\`, `wheelhouse\`
- 残す: `python\`, `scripts\`, `IDLE (Python GUI).exe`, `WinPython Command Prompt.exe` など

削除したくないときは、`config\settings.local.toml` に `prune_winpython = false` と書くか、`--no-prune-winpython` を付けます。

### WinPython のキャッシュ

ダウンロードした WinPython の zip は、このリポジトリの `.build\downloads\` に保存されます。
2回目以降は、ファイルの SHA-256 が一致すれば、ダウンロードせずにこれを使います。

```
odekake-winpython\
└─ .build\
   └─ downloads\
      └─ WinPython64-3.13.15.0dot.zip
```

`.build\` は git の管理外なので、別の PC に clone したときや `.build\` を消したときは、ダウンロードし直しになります。
また、古い版の WinPython は、いずれ配布元から取れなくなるかもしれません。

そのため、この zip は別の場所(NAS など)に控えておくことを勧めます。
控えた zip を `.build\downloads\` に同じファイル名で置けば、ダウンロードせずに使います。
ファイル名は、`src\odekake\cli.py` の `WINPYTHON_TABLE` にある URL の末尾と同じです。
置いたファイルが正しいかは SHA-256 で照合し、一致しなければダウンロードし直します。

## 出力される ZIP

ファイル名は `<name>-<version>_yyyymmddTHHmmss.zip` です。中身は次のとおりです。

```
myproject-1.0.0_20261006T120000.zip
├─ winpython.zip   ← WinPython と依存ライブラリ(7z を選んだときは winpython.7z)
├─ src\            ← 自分のコード
└─ (その他、gitignore されていないファイル。`.gitattributes` で export-ignore のものを除く)
```

SHA-256 は ZIP には入りません。画面・ポップアップ・ログ(`logs\`)に出るので、必要なら控えてください。

## 持ち出し先での準備

1. 外側の ZIP を、好きなフォルダ(例: `D:\apps\myproject\`)に展開します。
2. その中の `winpython.zip` を、同じフォルダの `winpython\` に展開します(フォルダ名は小文字の `winpython`)。
   - `winpython.7z` のときは、7-Zip で展開するか、次のように Windows 標準の `tar.exe` で展開します(Windows 10 や古いビルドの `tar.exe` では展開できないことがあります)。

     ```powershell
     mkdir winpython
     tar.exe -C winpython -xf winpython.7z
     ```

```
D:\apps\myproject\
├─ winpython\
│  ├─ python\python.exe
│  └─ scripts\ ...
├─ src\
└─ ...
```

3. `winpython\python\python.exe` で、自分のコードを import できます(`src\` は自動で読み込まれます)。

アプリの起動用 .bat などは作られません。起動方法は持ち出し先で用意してください。

ZIP が壊れていないか確かめるには、持ち出し先で次を実行し、控えた SHA-256 と比べます。

```powershell
Get-FileHash .\myproject-1.0.0_20261006T120000.zip -Algorithm SHA256
```

## プロジェクトのメタデータ(dist-info)

自分のコードはインストールしませんが、`importlib.metadata.version("<name>")` などで自分の版を読めるように、プロジェクトの dist-info だけを `winpython\python\Lib\site-packages\` に入れます。PyInstaller の `copy_metadata("<name>")` も使えます。

- ZIP を作るときに、ZIP に入れるファイルを作業用フォルダにコピーし、`uv build --wheel` で wheel を作って、その dist-info だけを取り出します。対象プロジェクトのフォルダには何も書きません。
  - export-ignore や `--exclude` で除いたファイルがビルドに要る場合(`readme` に指定したファイルなど)は、エラーで止まります。
  - ビルドに要るパッケージ(hatchling など)は、ZIP を作る PC でだけ使います。WinPython には入らず、持ち出し先でも要りません。
- dist-info の版は、ZIP を作ったときのものです。**持ち出し先で `VERSION` などを書き換えても、dist-info の版は変わりません**。版を変えるときは、ZIP を作り直してください。
- `RECORD` には dist-info のファイルだけが載っています。`pip uninstall <name>` で消えるのは dist-info だけで、`src\` には触れません。
- `[project.scripts]` の exe(`Scripts\<name>.exe`)は作りません。

## テスト(このリポジトリを修正する人向け)

`src\odekake\*.py` の一部に、pytest の単体テストがあります(`tests\`)。WinPython のダウンロードもネットワークも使わず、数秒で終わります。`git` は使います。

リポジトリのフォルダで次を実行します(初回は uv が pytest、ruff、ty を入れます)。

```powershell
uv run pytest
uv run ruff check
uv run ruff format --check
uv run ty check
```

PR では、GitHub Actions(ubuntu)で `ruff check`、`ty check`、pytest が走ります。Windows でしか動かないテストは、ubuntu では飛ばします。

## Microsoft Defender によるスキャン

`--virus-scan` または `virus_scan = true` で有効にします。Defender が Normal モードで有効であることが必要です。ビルドの開始時に確認し、無効なら停止します。

完成した ZIP を一時フォルダへ展開し、内側の WinPython も展開してスキャンします。証跡は ZIP の隣の `<ZIP名>.scan.txt` に UTF-8(BOM なし)で保存します。標準出力と関連する Defender イベントの本文を含み、ユーザー名やパスもそのまま記録されます。持ち出し申請には ZIP とこのファイルを添付してください。

脅威、判定の不一致、証跡の不足、実行エラーはビルド失敗となります。失敗時も取得できた証跡を保存し、外側 ZIP はスクリプトでは削除しません。ただし Defender 自身が ZIP を隔離する可能性があります。一時フォルダは成功・失敗にかかわらず削除します。
