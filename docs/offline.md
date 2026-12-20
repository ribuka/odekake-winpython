# 持ち出し先での準備

持ち出した ZIP の展開と確認、WinPython に入るプロジェクトのメタデータ(dist-info)について書きます。

## ZIP の展開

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
