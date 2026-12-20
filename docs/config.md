# 設定

設定ファイルのキーと優先順位、依存のインストール方法、WinPython の扱い(アーカイブ形式、不要なファイルの削除、キャッシュ)について書きます。

## 設定ファイル

毎回同じオプションを使う場合は、設定ファイルに書けます。キー名は、オプション名の `-` を `_` にした形です(`initial_dir` と `startup_ui` にはオプションがありません)。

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
| `startup_ui` | (なし) |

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

`build-offline.bat` を引数なしで実行したときに、フォルダ選択ダイアログの代わりにウィンドウを開くには、`startup_ui` を `"window"` にします(既定は `"folder_dialog"`)。ウィンドウについては[画面から実行する](usage.md#画面から実行する)を参照してください。

```toml
startup_ui = "window"
```

- `--project-root` を指定したときは、`startup_ui` にかかわらず、ウィンドウを開かずにビルドします。
- オプションはありません。その回だけウィンドウを開くには `--gui` を指定します(または `build-offline-gui.bat` を使います)。

## 依存のインストール方法

既定では、`uv sync` で WinPython に依存を入れます(`installer = "uv"`)。
`[tool.uv.sources]` と `[[tool.uv.index]]`(`explicit = true`)で指定した非公開の index にあるパッケージも入ります。
index の認証は、普段の `uv sync` と同じもの(`UV_INDEX_<NAME>_USERNAME` などの環境変数、keyring、`uv auth` など)を使います。

uv で問題が出たときは、従来の pip でも入れられます。

```toml
installer = "pip"
```

pip では、PyPI 以外の index にあるパッケージは入りません。そうした依存があると、WinPython をダウンロードする前にエラーで止まります。
どちらの方法でも、依存の一覧は `uv export` で uv.lock から書き出し、ログに残します。

## WinPython のアーカイブ形式

既定では、WinPython を `winpython.zip` にして外側の ZIP に入れます。
`winpython_archive_format = "7z"` にすると、代わりに `winpython.7z` を入れます。zip より 4 割ほど小さくなります。

```toml
winpython_archive_format = "7z"
```

- 7z は Windows 標準の `C:\Windows\System32\tar.exe` で作ります。7-Zip は要りません。
- この PC の `tar.exe` が 7z を作れないとき(古い Windows など)は、WinPython をダウンロードする前にエラーで止まります。zip に切り替わることはありません。
- 持ち出し先で 7z を展開する手段(7-Zip など)が要ります。`Expand-Archive` では展開できません([持ち出し先での準備](offline.md)を参照)。

## WinPython の不要なファイルの削除

`config\settings.toml` で `prune_winpython = true` にしているので、通常は WinPython の最上位から次のファイルとフォルダを削除します。
展開したときに、使わないファイルが目に入らないようにするためです。

- 削除する: `Jupyter Lab.exe`, `Jupyter Notebook.exe`, `Spyder.exe`, `Spyder reset.exe`, `VS Code.exe`, `notebooks\`, `wheelhouse\`
- 残す: `python\`, `scripts\`, `IDLE (Python GUI).exe`, `WinPython Command Prompt.exe` など

削除したくないときは、`config\settings.local.toml` に `prune_winpython = false` と書くか、`--no-prune-winpython` を付けます。

## WinPython のキャッシュ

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
