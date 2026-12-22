# odekake-winpython 設計メモ

コードやテストからは読み取れないことだけを書く。次の2種類である。

- **設計の判断**: なぜそうしたか。検討して採らなかった案も含む。
- **確かめた事実**: 調べ直すと高くつくもの。日付を付ける。

ほかの情報は、次の場所にある。

- 利用者向けの使い方、オプションと設定の一覧: `docs\` の利用者向けのファイル(README.md の Docs から辿れる)
- 細かな挙動: コード(`src\odekake\*.py`)とテスト(`tests\`)
- 作業の経緯、確認の記録、未着手の課題: GitHub の issue と PR、git 履歴

表記:
- **(推測)** **(未検証)**: 裏付けがない。
- **(未決定)**: ユーザーの判断待ち。勝手に決めない。
- 印のない記述は、決定済み、または確認済み。

---

## 目的とスコープ

- 任意の uv プロジェクトを、オフラインの Windows 環境へ持ち出すための ZIP にする。特定のリポジトリ専用ではない。
- **対象プロジェクト**(ZIP にする uv プロジェクト)は、このリポジトリの外にある。
- 対象プロジェクトには何も書かない。設定もログもキャッシュも、このリポジトリに置く。
  - `source: remote` の fetch による対象リポジトリの `.git`(remote-tracking ref と取得オブジェクト)の更新は例外として許容する。作業ツリーと手元のブランチは変更しない(issue #26)。
- ビルドする PC も Windows に限る。成果物は Windows 専用の WinPython を含み、ビルドの途中で同梱の `python.exe` を実行して確かめるため。

## 成果物の構成

```
<name>-<version>_yyyymmddTHHmmss.zip   ← 外側 ZIP(持ち出し申請の対象。1ファイル)
├─ winpython.zip   ← WinPython と依存ライブラリ。自分のコードは含まない(7z を選んだときは winpython.7z)
├─ src\            ← 自分のコード(ファイルのまま)
└─ (その他、対象プロジェクトのファイル)
```

開発時の `.venv` を WinPython に置き換えるイメージで設計した。

- **winpython.zip を入れ子にする理由**: ファイル数の多いランタイムを1ファイルで運ぶため。依存が近い別のプロジェクトで流用できる可能性もある。
- winpython.zip からは、WinPython の配布物の最上位フォルダ(`WPy64-313150` など)を取り除く。展開すると、すぐに `python\` や `scripts\` が出てくる。
- 搬入先では `<project>\winpython\` に展開する決まりにする。
  - `.venv` という名前は使わない。uv が壊れた venv とみなして作り直す恐れがあるため。(推測)
- **自分のコードはインストールしない**。代わりに `winpython\python\Lib\site-packages\odekake-src.pth` を置き、中身を `..\..\..\..\src` にする。
  - 搬入先で `src\` を直接編集できる。
  - 同じ決まり(`winpython\` と `src\` が並ぶ)を守るプロジェクトどうしなら、`.pth` は共通で使える。
  - 対象プロジェクトは `[build-system]` を持ち、自分のコードが `src\` にあることを前提にする。
- 起動用の .bat は作らない。起動方法は、利用者が搬入先で用意する。

### 対象プロジェクトの dist-info(issue #37)

- 自分のコードはインストールしないが、dist-info だけは WinPython の `site-packages` に置く。`importlib.metadata.version("<name>")` で自分の版を読むのは標準のやり方で、dist-info がないと `PackageNotFoundError` になるため(PyInstaller の `copy_metadata` も同じ)。対象プロジェクトの側で避けさせることはしない。
- dist-info は、`uv build --wheel` で作った wheel から取り出す。版の求め方(動的な版を含む)や METADATA の作り方を、ビルドバックエンドに任せるため。
- wheel をまるごとは入れない。`site-packages` のパッケージが `.pth` の `src\` より先に読まれ、搬入先でソースを直しても効かなくなるため。
- installer が uv でも pip でも入れる(利用者が決定)。問題は installer によらず起きるため。
- 以下は、利用者が一任し、提案した案を採った。
  - wheel の dist-info のファイルは、そのまま置く。`entry_points.txt` も残す。プラグインの登録など、entry points で互いを見つける仕組みを効かせるため。console_scripts の exe は作らない。
  - `RECORD` は作り直し、置いた dist-info のファイルだけを並べる。wheel の `RECORD` には置かないパッケージのファイルも載っており、実際の中身と合わないため。消すことはしない(仕様で必須。`importlib.metadata.files()` や `pip uninstall` が使う)。wheel の `RECORD` の署名(`RECORD.jws`、`RECORD.p7s`)は、作り直した `RECORD` と合わないので置かない。
  - `INSTALLER` は `odekake-winpython` にする。普通のインストールではないことを示すため。
  - wheel は、ZIP に入れるファイルを `.build\work\wheel-source\` にコピーし、そこでビルドする。対象プロジェクトのルートでビルドすると、setuptools が `build\` と `*.egg-info` を対象プロジェクトに書くため(「対象プロジェクトには何も書かない」に反する)。ZIP に入れる中身と同じものから版が決まる利点もある。stage のフォルダでビルドしないのは、`src\` にできる egg-info が動作確認のときに `.pth` 経由で見えてしまうため。
  - `--python` に WinPython の `python.exe` を渡す。ビルド環境のために別の Python を探したりダウンロードしたりしないため。
- 搬入先で `VERSION` を書き換えても、dist-info の版は ZIP を作ったときのまま。この制限は認める(`docs\offline.md` に書いた)。
- 動作確認では、dist-info の版が ZIP 名の版と違えば警告にとどめる。バックエンドが版を正規化する(`1.0-RC1` → `1.0rc1` など)と、正しくても文字列が一致しないため。依存を増やさない決まりなので、`packaging` で正規化して比べることはしない。
- 外側 ZIP の SHA-256 は、ファイルにして入れない。持ち出し申請の対象を1ファイルに保つため(ZIP 自身のハッシュを ZIP に入れることは、原理的にもできない)。画面・ポップアップ・ログに、`Get-FileHash` と同じ大文字の16進で出す。搬入先で `Get-FileHash` と照合するため。
- 各ファイルのハッシュ一覧(SHA256SUMS)も入れない。
- WinPython の中のファイルは、役割の分からないものは消さない。

### 外側 ZIP に入れるファイル

- `trackedOnly` は廃止する。clean を必須にすると未 add のファイルは存在せず、選択肢として残しても意味がないため(issue #32)。
- `.gitattributes` で `export-ignore` が付いたファイルは、既定で除く(`git archive` に合わせた。issue #12)。
  - `.gitattributes` は作業ツリーのものを読む(`git archive` の既定はコミット済みのもの)。作業ツリーから収集する設計に合わせた。`source: remote` では、選んだコミットをチェックアウトした clone 先のものを読む。
  - 判定の方法は「確かめた事実」の git の項を参照。
- `exclude` は git の pathspec(glob)の書式にした。`:(exclude,glob)<パターン>` として git に渡す。
  - .gitignore とは違い、`*.log` は最上位のファイルにしか当たらない。どの階層にも当てるなら `**/*.log`。
- 対象プロジェクトに `winpython.zip`、`winpython.7z`、`winpython\` のどれかがあると、成果物と衝突するのでエラーにする(選んだ形式によらず3つとも。大文字小文字は区別しない)。
- ZIP のエントリ名の区切りは、必ず `/` にする。PowerShell 版で、.NET Framework の `ZipFile.CreateFromDirectory` が `\` を使い、ZIP の規格に反していたことから決めた(2026-10-06、実プロジェクトの成果物で判明)。

## 対象プロジェクトの読み取り

- 対象は git リポジトリでなければならない。ファイルの収集に git を使うため。
- `version` が dynamic のときは、対象プロジェクトの `VERSION` ファイル(1行)から読む。
- 名前の変換:
  - ZIP 名とログ名には、`name` の `_` を `-` に置き換えたものを使う(リポジトリのフォルダ名に寄せる)。
  - 動作確認で import する名前には、`name` の `-` を `_` に置き換えたものを使う。`import_name` で上書きできる。
- ZIP 名には常にタイムスタンプを付ける。出力を上書きすることがない。
- 出力先の既定は、Windows の既知フォルダ(Downloads)として `SHGetKnownFolderPath` で取得する。`%USERPROFILE%\Downloads` と決め打ちにしないのは、フォルダを移している環境があるため。

## ソース選択(issue #26)

- `source` は `worktree` / `remote` の選択式にした。ref 文字列だけではソース選択の意図が伝わらず、設定ファイルの remote を引数で worktree に戻す方法も必要なため。共通設定には remote を書かず、従来の挙動を既定に保つ。
- リモートから作る場合は、手元のリポジトリを fetch してローカル clone する。既存の git 認証を使い、clone 先でも `git ls-files` / `git check-attr` による収集を再利用するため。URL からの直接 clone は認証・GUI・キャッシュの検討が増えるので採らない。
- `git archive` は採らない。展開先が git リポジトリにならず、既存の収集処理を使えないうえ、export-ignore を必ず適用して `include_export_ignored` を実現しにくいため。
- 対象はリモートのブランチだけに限る。タグやローカルブランチは「リモートと同じ内容を使う」という目的から外れる。リモート名に `/` がありうるため一覧と最長一致で照合し、そのリモートの対象ブランチを明示的な refspec で fetch する。限定された fetch 設定でも対象を取得し、削除済みブランチや通信失敗時に古い ref を使わないため。
- clone は `--no-checkout --no-hardlinks` とし、fetch 後に `refs/remotes/<remote_ref>^{commit}` で解決した SHA を detached HEAD でチェックアウトする。オブジェクトを独立したコピーにし、元のブランチを変更しないため。`--shared` と `--depth` は使わない。
- clone 外の path 依存は、相対パスの意味が変わるため事前に拒否する。絶対パスも元の作業ツリーを参照しうるため拒否する。clone 内の相対パスはワークスペースのため許容する。作業ツリーモードの依存処理は変えない。
- 作業ツリーの clean は必須とし、解除オプションを設けない(issue #32)。警告だけでは未コミットの変更や試作ファイルの混入を防げず、成果物の出所をコミット SHA で説明しにくいため。コミットがない場合も必須ファイルが未コミットとなるので、特別扱いしない。
- clean でない理由は概要とファイル件数だけを伝える。ファイル名や差分の列挙は採らない(利用者の選択、issue #32)。件数は未追跡ディレクトリをまとめずファイル単位とし、リネームは移動前後で二重に数えない。
- この確認はビルド開始時点の検査であり、ビルド中の編集をロックするものではない。サブフォルダのプロジェクトでも Git リポジトリ全体を確認し、Git の未追跡ファイル表示設定で検査が省かれないよう明示する。
- サブモジュールは初期化しない。既存のファイル収集もサブモジュールの中身を含めないため。Git LFS の実体取得は保証せず、ポインタが成果物に入る可能性がある。
- remote はリポジトリ最上位にあるプロジェクトだけに対応する。サブフォルダ対応は clone 元の最上位とプロジェクトの基準位置を分離し、path 依存の基準も変更する必要があるため、今回の範囲から外す。fetch 前に明確なエラーにし、作業ツリーモードのサブフォルダ利用は維持する。

## WinPython と Python バージョン

- 使うのは WinPython の **dot** 版(最小構成)。
- 版は、Python のマイナー番号ごとに1つのリリースに固定する(`src\odekake\cli.py` の `WINPYTHON_TABLE`)。
  - 選ぶ規則: その版の dot の .zip があり、SHA-256 を2か所(GitHub API の digest と https://winpython.github.io/md5_sha1.txt)で確かめられる、いちばん新しい安定版リリース。
  - 各マイナー系で、WinPython にある最新のパッチ版を同梱する。`.python-version` が `3.12.2` でも、3.12.10 を使う。パッチ版そのものの同梱は issue #5。
  - URL は規則から組み立てず、完全な形で持つ。タグ名(`17.12.20260522/WinPython`、`16.6.20250620final` など)がリリース名とも日付とも一致せず、ファイル名の大文字小文字(`WinPython64-` / `Winpython64-`)もリリースによって違うため。
  - 表にない版はエラーにする。最新版へのフォールバックはしない。
  - 3.11 以前は載せない。
- Python バージョンの優先順位は、**引数 > `.python-version` > 設定ファイル**。設定の一般の優先順位(引数 > 設定ファイル)の例外で、設定ファイルの値は `.python-version` がないときだけ使う。引数と `.python-version` のマイナー番号が違えば警告する。
- WinPython のキャッシュは、SHA-256 が一致すれば使い、違えばダウンロードし直す。`--force` は設けない。
- WinPython の zip を展開するときは、各ファイルの更新日時を zip のエントリの日時に戻す。`zipfile` は戻さないため。

## 依存のインストール(installer)

- 既定は uv モード。`uv sync` で、WinPython の python フォルダに直接入れる。
  - 理由: 非公開の index(`explicit = true`)の依存を入れられるようにするため(issue #10)。`uv export` の requirements.txt には index の情報が出ず、pip は PyPI しか探さない。uv なら、普段の `uv sync` と同じ認証の仕組みがそのまま効く。
- pip モード(`installer: "pip"`)も、uv モードで問題が出たときの逃げ道として残す。
- どちらのモードでも、先に `uv export --frozen` で依存を書き出す。WinPython をダウンロードする前に lock の不備に気づくためと、入れる依存をログに残すため。
- pyproject の `default-groups` は無視し、`groups` に指定したものだけを入れる。既定では dev も入れない。
- 検討して採らなかった方式:
  - `uv export --format pylock.toml` を pip で入れる: pip が experimental の警告を出す。
  - requirements.txt と `--extra-index-url`: 認証情報を pip 用に別に用意する必要があり、汎用のスクリプトに向かない。

### uv モードの引数

`UV_PROJECT_ENVIRONMENT=<winpython\python>` にして、`uv sync --frozen --inexact --no-install-project --no-default-groups --python <python.exe> --link-mode copy --no-editable` を実行する。

- `--inexact`: 付けないと、lock にないもの(WinPython 同梱の pip、wppm、packaging、setuptools など)が消される。
- `--link-mode copy`: uv のキャッシュへのハードリンクにしない。成果物がキャッシュと結びつかないようにするため。
- `--no-editable`: path 依存やワークスペースのメンバーが、開発機の絶対パスを指す editable にならないようにするため。
- `--compile-bytecode` は付けない。
- `--no-config` は付けない。個人の uv 設定(`uv.toml`、`UV_*` 環境変数)が index の認証に効いてほしいため。その分、成果物が個人の設定に左右されうる。

### pip モードの事前検査

- `uv export` の直後に、requirements.txt の各依存を uv.lock の `[[package]]` と照合する。`source = { registry = ... }` が PyPI 以外なら、エラーにする。
  - pyproject の `[[tool.uv.index]]` ではなく uv.lock を見るのは、実際に解決された結果だから。
- 環境マーカーで index を切り替えると、uv.lock に同じ `name==version` が registry 違いで複数入る。requirements.txt からはどれが選ばれたか分からないので、1つでも PyPI 以外があればエラーにする(安全側に倒す。PR #11 のレビューで判明)。
- PyPI のミラーを既定の index にしている環境(`UV_DEFAULT_INDEX` など)では、PyPI のパッケージでもエラーになる。(推測) その場合は uv モードを使う。
- ハッシュは外さない。PyPI に同名のパッケージがあっても、ハッシュが合わないので誤って入ることはない。

## WinPython のアーカイブ形式(winpython_archive_format)

- 既定は zip。PowerShell の `Expand-Archive` は 7z を扱えず、搬入先が Windows 10 や古いビルドだと 7-Zip が要るため(issue #13)。
- 7z は、Windows に標準で入っている `%SystemRoot%\System32\tar.exe`(bsdtar)で作る。7-Zip は使わない。追加で何も入れなくてよいことを優先した。7-Zip で作るより 4% ほど大きくなる。
  - パスを System32 に固定するのは、PATH の `tar` が Git for Windows の GNU tar のことがあり、これは 7z を作れないため。
  - tar に `.` を渡すと、エントリ名が `./` で始まる。そのため、最上位の項目を名前で並べて渡す。
- 7z を作れないときは、zip に切り替えずにエラーで止める。WinPython をダウンロードする前に、小さな 7z を試しに作って確かめる。
- 外側 ZIP の中では、winpython.zip / winpython.7z を無圧縮(stored)で格納する。すでに圧縮されているため。

## WinPython の不要なファイルの削除(prune_winpython)

- 目的は容量の削減ではなく、展開したときに目に入るノイズを減らすこと。対象は WinPython の最上位の階層だけ。削除するものは `src\odekake\cli.py` の `PRUNE_TARGETS`。
- スクリプトの既定値は false のまま、コミットする `config\settings.toml` で true にする。真偽値を「既定が false になる向き」で名付ける決まりを崩さずに、通常は削除するため。

## 設定

- 形式は TOML。Python 3.11 以上の標準ライブラリ `tomllib` で読め、依存を増やさずにコメントと Windows パスのリテラル文字列を使えるため。PowerShell 版では標準パーサーの都合で JSON を選んだが、Python 版ではその制約がない(issue #31)。
- キーは snake_case とし、引数名から機械的に対応づける。`winpython` は引数に合わせて1語とする。後方互換を持たないという利用者の決定(issue #31、2026-10-16)に従い、旧 JSON は無警告で無視し、旧 camelCase キーに新しい名前の案内は出さない。旧キーの専用分岐を設けず、通常の未知キー検証を共用する。警告や名前の案内を採らなかった判断理由自体は issue に記録されていないため、推測で補わない。
- `config\settings.toml`(コミットする、共通)と `config\settings.local.toml`(gitignore、個人用)を、このリポジトリに置く。対象プロジェクトを汚さないため。
- プロジェクトごとの設定欄は設けない。プロジェクトごとの指定(`groups`, `extras`, `exclude` など)は引数で渡す。
  - ウィンドウがプロジェクトごとに覚える値([ウィンドウ](#ウィンドウissue-52))は、設定ではない。設定ファイルには書かず、CLI は読まない。
- 真偽値は、既定が false になる向きで名付ける。引数は `--x` / `--no-x` の両方を受け付け、設定ファイルの値をどちらの向きにも上書きできる。
- 未知のキーはエラーにする(打ち間違いを見つけるため)。大文字小文字だけが違うキーもエラー。決まった値だけを受け付ける項目(`installer` など)も、大文字小文字を区別する。
- `project_root` と `config_path` は設定キーにしない。設定ファイルの場所がそれらで決まるため。
- `output_dir` のフォルダがなければエラーにする。打ち間違いで意図しないフォルダを作らないため。
- 配列の引数は、カンマ区切り(`--groups a,b`)も受け付ける。PowerShell 版の `-Groups a,b` と同じ書き方ができるように残した。

### initial_dir

- フォルダ選択ダイアログの初期位置。個人のパスになるので、`settings.local.toml` に書く。
- 引数は設けない。引数で指定するなら `--project-root` を使えばよいため。
- 環境変数は `%NAME%` の形だけを展開する。`$NAME` は展開しない(`\\server\c$` などを壊さないため)。
- 相対パスはエラーにする。.bat から起動すると基準が分かりにくいため。展開できなかった環境変数が残って相対パスになった場合も同じ。
- フォルダがなければ、警告して、初期位置を指定せずにダイアログを開く。

## 実行・ログ・UI

- 実装は Python 3.11 以上(`tomllib` を使うため)。インタープリターは uv が用意する。
- 動かす版は、リポジトリの `.python-version`(3.13)で固定する。CI(`uv python install` が `.python-version` を読む)、手元、利用者の PC で同じ版で動かすため。`requires-python` は 3.11 以上のまま残し、3.11 以上で動くコードを書く決まりは変えない。
  - `.bat` は対象プロジェクトのフォルダなど、別のフォルダから起動されることがあるが、`uv run --project` はこのリポジトリの `.python-version` を使う(「確かめた事実」の .bat の項)。ビルドにはもともと uv が必須なので、利用者が Python を別に入れる必要がない。
- 実行時の依存は loguru だけ。ほかは標準ライブラリで書く。
- `build-offline.bat` は `uv run --project "%~dp0." --no-dev python -m odekake` で起動し、成功・失敗にかかわらず毎回 `pause` する。ダブルクリックで実行するため。`.` を足す理由は「確かめた事実」の .bat の項を参照。
- ポップアップは、`ctypes` で Win32 の `MessageBoxW` を呼び、最前面に出す。tkinter に頼らない。
- tkinter が使えない Python で起動したときは、ダイアログやウィンドウを出さずに「`--project-root` を指定すること」というエラーで止める。
- ログは、このリポジトリの `logs\` に書く(持ち出さない)。コンソールとログファイルの両方に、loguru で書く。
  - ログファイルの名前に `<name>` が要るので、pyproject を読むまではメモリにためておき、ログファイルを開くときにまとめて書き出す。
  - 外部コマンド(uv, pip など)の出力も、受け取ってログに書く。
- 外部コマンドは、`subprocess` に引数をリストで渡す(シェルを通さない)。終了コードが 0 でなければ、ビルドを失敗にする。
- ビルド中は、子プロセスの `PYTHONPATH`、`PYTHONHOME`、`VIRTUAL_ENV` などを外し、`PYTHONNOUSERSITE=1` にする。開発環境の影響を受けないようにするため(`uv run` が設定する `VIRTUAL_ENV` もここで外れる)。
- 動作確認の import は `python -I` で行う。カレントフォルダを sys.path に入れず、`.pth` を経由して import できることを確かめるため。
- 作業用フォルダ `.build\work\` は、成功したら消し、失敗したら調査用に残す。
- 画面とログの文言、コードのコメント、テスト名は英語にする(issue #17)。`docs\` と README は日本語。

### ウィンドウ(issue #52)

- 対象フォルダ、依存グループ、extras、設定ファイルで変えられる設定を選んでビルドするウィンドウを、tkinter で作る。フォルダ選択ですでに使っており、依存を増やさないため。
- 起動は `build-offline-gui.bat`(`python -m odekake --gui`)を新しく足し、`build-offline.bat` は変えない。いまの使い勝手を変えないため。
  - ウィンドウを常用したい人のために、設定キー `startup_ui`(`"folder_dialog"` / `"window"`)で、`build-offline.bat` の引数なしの起動をウィンドウに切り替えられるようにした。`initial_dir` と同じく引数は設けない。引数なら `--gui` で足りるため。
  - `--project-root` を渡したときは、`startup_ui` にかかわらずウィンドウを出さない。スクリプトや CI からの呼び出しの挙動を、設定ファイルで変えないため。
- `build-offline-gui.bat` は、コンソールで `uv sync` をしてから、`start` で `uvw run --no-sync pythonw -m odekake --gui` を起動して閉じる(利用者が「ウィンドウだけ」を希望した)。
  - `uvw` が PATH にないときは、`.venv\Scripts\pythonw.exe` を直接起動する。`uvw` は主な入れ方のどれにも入る(「確かめた事実」の「.bat と Windows」)が、入れ方や版によるばらつきに左右されないようにするため。`uvw` があるときにそちらを使うのは、uv の設定をそのまま反映させるため。
    - `cli.ENV_OVERRIDES` による環境変数の調整(`VIRTUAL_ENV` を外すなど)は、どちらの起動でも同じように効く。
    - `PATH` は同じにならない。`uv run` は先頭にプロジェクト環境の `Scripts`(既定では `.venv\Scripts`)を足すが、直接起動では足されず、子プロセスにもそのまま渡る。
      - そろえる処理は入れない。直接起動するのは既定の `.venv` を使うときだけで、このツールの依存だけを入れた `.venv\Scripts` には、PATH から探す `git` と `uv` がないため。依存のインストールと wheel のビルドで使う Python は、パスで指定している。
    - `UV_PROJECT_ENVIRONMENT` があるときは、直接起動せずに理由を出して止まる。venv の場所を cmd で求めると、相対パスの基準などで誤りやすいため。`uvw` がない場合との組み合わせはまれなので、認めた。
  - uv の段階の失敗は、コンソールに出して `pause` する。Python が動き出してからの失敗(設定ファイルの誤り、引数の誤り、tkinter がない)は、メッセージボックスに出し、`logs\` にも書く。ウィンドウのプロセスのコンソールは見えないため。
  - .bat なので、起動時にコンソールが一瞬出る。これは認めた。完全に出さないには .lnk か VBScript が要るが、.lnk は個人のパスを含み、VBScript は Windows で廃止が進んでいるので採らない。
  - `.bat` は、`.gitattributes` の `*.bat text eol=crlf` で、git の設定によらず CRLF で取り出す。LF の .bat では、`goto` とラベルが正しく動かないことがあるため。(推測)
- ビルドは、CLI と同じ `cli.execute` を別スレッドで呼ぶ。ウィンドウはフォームの値をすべて引数として渡すだけにし、優先順位、検証、エラー文言を CLI と共有する。ウィンドウでのビルドは常にポップアップなしで、結果はウィンドウに出す。
  - Python の版だけは、Auto のとき引数として渡さない。渡すと `.python-version` より優先されてしまうため。
- 依存グループの一覧:
  - `default-groups` は `(default)` と目印を出すだけにした。チェックの初期値には使わない。spec の「pyproject の default-groups は無視する」を保つため。
  - `source = "remote"` では、最後に fetch した `refs/remotes/<remote_ref>` の pyproject から読み、ウィンドウからは fetch しない。作業ツリーとのずれを避けつつ、UI の操作でネットワークに出ないため。fetch が古ければ一覧も古いが、ずれていればビルドで止まるので認めた。
- Command 欄には、すべての設定を引数で書いた `build-offline.bat` のコマンドを出す。設定ファイルが違う PC でも同じ結果にするため。
  - 空の配列は `--groups ""` と書く。`get_effective_settings` が、カンマで分けた後の空の要素を捨てるため。
  - Python が Auto のときは `--python-version` を書かないので、`.python-version` がなく設定ファイルの `python_version` で版が決まるプロジェクトでは、ほかの PC で版が変わりうる。これは認めた。
  - `-` で始まる値だけは `--exclude=-foo` の形で書く(issue #58)。分けて書くと、argparse が値をオプションとして読むため。`=` の形なら、`action="extend"`、`nargs="+"` でも受け付ける(2026-12-20 に Python 3.14 で確認)。cmd.exe から .bat の `%*` を通しても、そのまま届く(2026-12-22 に Python 3.13 で確認)。
    - 配列の途中にあるときは、`--exclude a --exclude=-foo --exclude b` と、そこで分けて書く。値の順番を、ウィンドウのビルドと同じにするため。
  - 対象のシェルは cmd.exe だけにする。bat を直接実行する形で、クォートも cmd.exe の規則に合わせてあるため。
  - `"` と `%` はエスケープせず、警告にとどめる。cmd.exe の `%` の展開と引用符の状態の切り替えを、どの貼り付け先でも正しくエスケープするのは難しく、パスに `"` は使えず、こうした値はまれなため。
- Exclude のカンマも、分ける挙動は変えず、警告にとどめる。カンマで分けるのは PowerShell 版から受け継いだ仕様で、CLI と同じ結果にしておくため。
- ウィンドウは、プロジェクトごとに、最後のビルドの値を `.build\window-state.json` に覚える(issue #56)。
  - 設定ファイルには書かない。設定ファイルは全プロジェクト共通で、TOML を書く処理を依存なしで作ると、コメントも消えるため。CLI の優先順位も変えずに済む。
  - `.build\` を消すと記憶も消えるが、失うのは選び直す手間だけなので認める。
  - 覚えるのは、プロジェクトに固有の7つの値(`form.ProjectValues`)だけにする。出力先などは PC ごとの好みで、設定ファイルの値を優先させたいため。
  - 覚えるのは Build を押したとき。実際に使った値を覚えるためで、保存ボタンも増やさずに済む。Cancel したビルドの値も残る。
    - その前に、入力欄のフォルダが変わっていれば読み直す。Build を押しても入力欄のフォーカスは外れず、前のプロジェクトの値を、新しいプロジェクトの値として覚えてしまうため。
  - 優先順位は、引数 > 覚えた値 > 設定ファイル。引数を優先するのは、最初に読むプロジェクトについてだけにする。後で選んだプロジェクトに当てると、意図しない値が混ざるため。
  - 覚えた値がないプロジェクトに切り替えたら、7つの値を初期値(`Reset to settings` と同じ値)に戻す。前のプロジェクトの groups や exclude が混ざらないようにするため。
    - 最初のプロジェクトを選ぶ前に入力した値と、存在しないフォルダを入力している間の値は、そのまま残す。入力の途中で消さないため。
  - `Reset to settings` は、覚えた値も消す。戻した直後に開き直して、古い値がまた出るのを避けるため。
  - 書き換えるときは、読み込みから置き換えまでの間、`window-state.json.lock` をロックする。複数のウィンドウが同時に書いて、片方の値が失われないようにするため。読むだけのときはロックしない。ファイルは一度に置き換わるので途中の内容は見えず、書き込めない場所でも読めるようにするため。ロックはプロセスが終われば外れるので、強制終了しても残らない。
  - 存在しないフォルダのビルドでは覚えない。フォームにあるのは前のプロジェクトの値で、一時的に見えないプロジェクトの値を上書きしてしまうため。
  - ファイルの中身が誤っていれば、無視して次の保存で上書きする。使用中などで読めないだけのときは、上書きしない。ほかのプロジェクトの値を失わないため。プロジェクトを開いたときに読めなかった場合も、後のビルドで上書きしない。利用者が見ていない値を、初期値で消してしまうため。
- Cancel ボタンで、実行中の外部コマンドを子孫ごと止め、段階の間でも要求を見る(issue #57)。
  - Windows では `taskkill /T /F` を使う。uv は子プロセスを起動するので、親だけを止めると孫が残るため。標準で入っており、依存も増えない。失敗したときは、理由をログに書いて、親だけを止める。
  - 外部コマンドの出力は別のスレッドで読む。止められない子孫が出力のパイプを開いたままでも、終わりを待たずにビルドを終えられるようにするため。待つのをやめた後は、次に読み取りが戻った時点で読むのをやめ、パイプを閉じる。残った子孫が出力を続けると、メモリが増え続けるため。
    - 残った子孫が何も出力しない間は、読み取りが戻らないので、パイプとスレッドは子孫が終わるまで残る。メモリは増えないので、これは認めた。
    - 待つ側は、0.1 秒ごとに時間を区切って待つ。Windows の Python 3.13 では、時間を区切らない待ちの間は Ctrl+C が処理されず、CLI で止められなくなるため。Ctrl+C を受けたら、コマンドが自分で終わるのを最大 2 秒待ち、終わらなければ止める。Ctrl+C を無視するコマンドが、CLI の終了後も作業フォルダに書き続けないようにするため。
  - 止める処理は、要求とは別のスレッドで行う。`taskkill` を待つ間に画面が固まったり、閉じるときの 10 秒を超えたりしないようにするため。
  - 押したときの確認は出さない。押す操作そのものが明示的で、押し間違えても、次のビルドで作業フォルダは置き換わるため。
  - 作業フォルダは、失敗のときと同じく残す。扱いを1つにするため。
  - Defender のスキャンは途中では止めない。`scan.py` は `log.run` を通さずに `subprocess.run` を使っており、変える範囲が広がるため。
  - キャンセルの要求はプロセス全体で1つなので、ビルドが終わった時点で取り消す。残すと、その後のフォルダの読み直しやブランチの一覧の git コマンドも止まり、理由が出ないまま空になるため。同じ理由で、ビルド中はフォルダを読み直さず、終わってから読む。
  - `BuildCancelled` は `BuildError` の一種なので、`log.run` の `BuildError` を別の文言に言い換えるところでは、先に `BuildCancelled` を通す。
- ビルド中にウィンドウを閉じようとしたら、確認してからキャンセルし、ビルドのスレッドの終わりを最大 10 秒待ってプロセスを終える。普通は数秒で止まり、止められない段階で固まっても閉じられるようにするため。
- ビルドごとに `log.start()` でログの状態を初期化し、ビルドが終わったら、もう一度呼んでログファイルから切り離す。フォルダを読み直すときの git コマンドのログが、前のビルドのログファイルに混ざらないようにするため。

## このツール自体の構成(src 構成、issue #43)

- コードは `src\odekake\` に置き、hatchling で editable にインストールして動かす。入口は `src\odekake\cli.py` で、`python -m odekake` で起動する。
  - 理由: 対象プロジェクトに求める構成(`[build-system]` を持ち、コードが `src\` にある)と同じにするため。テストが、リポジトリのフォルダではなく、インストールされたパッケージを import するようにするため。`.agents/docs/common/` が src 構成を前提に書かれているため。
  - 版はルートの `VERSION` から hatchling が読む(`importlib.metadata.version("odekake-winpython")` で読める)。以前の `pyproject.toml` の `version = "0"`(使わない値)はなくした。
- `.build\`、`logs\`、`config\` はリポジトリのルートに置き、ルートは `cli.py` の場所から3つ上として求める。これは editable のインストールが前提で、`site-packages` にコピーするインストールでは、ルートを指さなくなる。このツールは clone したフォルダから `.bat` / `uv run` で動かすもの(`uv run` はプロジェクトを editable で入れる)なので、この前提を認める。
- 採らなかった案:
  - uv_build: 動的な版を読めず、`VERSION` と別に版を書くことになるため。
  - インストールしない src 構成: 入口とテストで `sys.path` に `src` を足す細工が要り、src 構成にする利点がないため。
  - `[project.scripts]` の exe: `python -m odekake` で足りるため。
  - ルートに `build_offline.py` を互換の入口として残すこと: このリポジトリの外に、この入口に依存するものがないため。

## 型チェック(ty、issue #47)

- ty の指摘を、ルールの無効化や行ごとの抑制コメントで止めず、型で直す。全体で無効にすると、新しいコードの同じ種類の誤りも見逃すため。
- 実際の設定は `settings.Settings`(`TypedDict`)で表す。値の型は `cli.SETTING_TYPES` から決まり、両者のずれはテストで確かめる。
  - `TypedDict` にした理由: `cfg["..."]` で読む今のコードと、辞書として比べるテストをそのまま使えるため。dataclass は、読む側すべてを書き換えることになるので採らなかった。
  - 値の型は、設定ファイルを `read_settings_file` で、引数を `get_effective_settings` のループで、実行時に確かめている。そのため `get_effective_settings` の最後で1回だけ `cast` する。
  - `"string"` は、既定値がなければ `str | None`、`cli.SETTING_DEFAULTS` に既定値があれば `str`(`remote_ref`)。TOML に null がなく、引数も文字列しか渡さないので、既定値があれば `None` にならないため。
- `log.run` は `typing.overload` で、`capture=True` なら `str`、そうでなければ `None` を返すと書く。呼び出し側で `None` を確かめずに済むため。
- `Build.result_text` は初期値を `""` にする。`run` の戻り値にする案より、読む側(`main` とテスト)を変えずに済むため。`run` が成功した後にしか読まない。

## Python への移行(issue #22)

2026-10-07 に、実装を PowerShell から Python に移した。対象プロジェクトの指定方法、設定ファイル、ビルドの流れ、成果物の構成は変えていない。引数の名前は変わった(`-ProjectRoot` → `--project-root` など)ので、バージョンを 0.2.0 に上げた。

理由:
- 利用者兼レビュアーが ps1 を読み慣れておらず、変更のレビューが形だけになるため。
- PowerShell 特有の落とし穴(5.1 と 7 の違い、BOM、外部コマンドへの引数のクォート、`$LASTEXITCODE` の確かめ忘れ、関数の戻り値に余計な出力が混ざる、要素が1つの配列が配列でなくなる、など)で、実装の間違いが起きやすいため。
- 手書きしていた処理(TOML の読み込み、ZIP の区切り文字など)を、標準ライブラリで書けるため。

## テスト

- pytest で書く。CI(`.github/workflows/ci.yml`)は ubuntu で動く。Windows でしか動かない処理に依存するテストは skip する。ほかのテストは ubuntu でも通るように書く。
- テストはネットワークを使わない。git はローカルに作ったリポジトリにだけ使う。
- `get_project_files` のテストは、`GIT_CONFIG_GLOBAL` を空のファイルに、`GIT_CONFIG_NOSYSTEM=1` にして呼ぶ。利用者のグローバルな除外設定などに、結果が左右されないようにするため。
- `src\odekake\` のモジュールは `from odekake import log` として `log.write_log` / `log.run` を呼ぶ。テストで差し替えられるようにするため。

---

## 確かめた事実

### WinPython(2026-10-06 確認)

- 2026-03 以降の配布物は、dot / slim / dotf / slimf の4種だけ。最小は dot。exe と zip/7z の中身は同じ。
- 3.12 の dot 版がある最後の安定版リリースは、2025-03 リリース(タグ `16.6.20250620final`)。2026-03 リリースには 3.13.15 / 3.14.7 / 3.15.0 しかない。
- 3.13.15 dot の zip の中身:
  - 最上位は `WPy64-313150`。その下に `python\`、`scripts\`、`notebooks\`、`wheelhouse\`、各種のランチャー(.exe)、`license.txt`。
  - `._pth` ファイルがないので、`.pth` が効く。pip 26.2.1 と packaging 26.2 を同梱。lock が別の版を指していれば、入れ替わる。
  - `scripts\env.bat` は、PATH(`python\`、`python\Scripts` など)、`PYTHONIOENCODING=utf-8`、`HOME` を設定する。
- 3.12.10 dot の zip の中身:
  - 最上位は `WPy64-312101`。`python\python.exe` と `python\Lib\site-packages\` は 3.13 と同じ深さなので、`.pth` の中身はそのまま使える。
  - `._pth` はない。pip 25.1.1、packaging 25.0、setuptools 79.0.1 を同梱。pip 25.1.1 で、`uv export` が出すハッシュ付きの requirements を入れられる。
  - `wheelhouse\` がない。空の `settings\` と `t\` がある(役割が分からないので消さない)。
- `.pth` の方式で、`src\` のパッケージを import でき、フォルダごと移した後も import できた。

### git(git 2.54.0、2026-10-06 確認)

- 2026-10-16、Windows 上のローカル bare リポジトリを使うテストで確認: `--no-checkout --no-hardlinks` のローカル clone は、手元の main から到達できず、fetch した remote-tracking ref だけが指すコミットもチェックアウトできる。
- pathspec の `:(exclude,glob)` では、`tests` はフォルダごと、`*.log` は最上位だけ、`**/*.log` は全階層に当たる。
- `git ls-files` は export-ignore を見ない。pathspec の `:(exclude,attr:export-ignore)` はファイル自身の属性だけを見るので、フォルダに付いた export-ignore は効かない。
- `git check-attr export-ignore` も同じ。`/tests/ export-ignore` のとき、`tests/x.py` は unspecified。フォルダを `tests/`(末尾に `/`)で問い合わせると set になり、`tests` では unspecified。`docs export-ignore`(末尾に `/` なし)は、`docs` でも `docs/` でも set。
  - そのため `get_project_files` は、ファイルと、その親フォルダすべて(末尾に `/`)を問い合わせ、どれかが set なら除く。`git archive` はフォルダを中身ごと除くので、それに合わせた。
- check-attr は、パスだけで判定するので、未 add のファイルにも効く。
- 既知の制限: 文字列値の `export-ignore=set` は、check-attr の出力が真偽値の set と同じなので、区別できずに除外される(`git archive` は除外しない)。まず書かれない記法なので、直さない(PR #14 のレビュー)。

### uv と pip(uv 0.11.16、2026-10-06 確認)

- `uv export --format requirements-txt` は index の情報を出さない(`mylib==0.1.0 --hash=...` だけ)。非公開の index にしかない依存を pip で入れると、`No matching distribution found` で失敗する(ローカルの擬似 index で再現)。
- `uv export` は既定でハッシュを出す。PyPI の依存だけなら、ハッシュ付きのまま pip に渡して入る。
- uv モードで入れたパッケージの `INSTALLER` は `uv`。搬入先の pip(26.2.1)で `pip uninstall` できた。
- uv モードの成果物でも、元の WinPython の `site-packages` 直下の項目はすべて残った。対象プロジェクトには何も作られなかった。

### 対象プロジェクトの dist-info(uv 0.11.16、WinPython 3.13.15 dot、2026-12-01 確認)

- dist-info を入れる前は、ddviz(hatchling、版はルートの `VERSION` から読む動的な版)の ZIP を展開すると、`importlib.metadata.version("ddviz")` が `PackageNotFoundError` になった。PyInstaller の spec の `copy_metadata("ddviz")` も同じ例外で失敗し、exe を作れなかった。
- dist-info を入れた後は、どちらも通った。PyInstaller の exe の `_internal\` に `ddviz-0.1.9.dist-info` が入った。
- `uv build --wheel` は、ビルド依存(hatchling)を一時的な環境に入れる。WinPython の `site-packages` には入らなかった。
- hatchling は、ビルドしたフォルダに何も書かなかった。setuptools は、ビルドしたフォルダに `build\` と `src\<name>.egg-info\` を書いた。
- dist-info を置くと、動作確認の `pip check` が、対象プロジェクトの `Requires-Dist` も確かめるようになる(ddviz で通った)。
- 作り直した `RECORD` のまま、搬入先の pip で `pip uninstall ddviz` を実行すると、dist-info だけが消え、`src\` は残った。

### tar.exe と 7z(Windows 11 26200、bsdtar 3.8.8 / libarchive 3.8.8、2026-10-06 確認)

- WinPython 3.13.15 dot(4323 ファイル)を固めた大きさ: 元の配布 zip 28.2 MB、tar.exe の 7z(LZMA2、既定のレベル)17.5 MB、7-Zip 26.04 の既定 16.9 MB。7-Zip との差は、exe/dll 向けの BCJ フィルタと辞書の大きさによると思われる。(推測)
- tar.exe で作った 7z は、7-Zip の `7zr t` で異常がなく、`7zr x` と `tar.exe -xf` のどちらで展開しても動いた。
- `tar -tf` の一覧はコンソールのコードページで出るので、日本語の名前が化けて見える。7z の中には UTF-16 で入っており、展開すれば正しい名前になる。

### .bat と Windows(2026-10-07 確認)

- `uv run --project <このリポジトリ>` は、カレントフォルダに別の版の `.python-version` があっても、プロジェクト側の `.python-version` の版で動いた(uv 0.11.16、2026-12-20 確認。カレントフォルダに 3.11、プロジェクトに 3.12 を書いて 3.12 で動いた)。
- .bat に `--project "%~dp0"` と書くと、末尾の `\"` がエスケープとして読まれ、`--project` の値がコマンド行の残り全部になって失敗した。`"%~dp0."` にすると動く。
- `SHGetKnownFolderPath` で取ったダウンロードフォルダは、シェルの `shell:Downloads` と同じパスだった。
- 2026-12-20、uv 0.11.16(pip で入れたもの)で確認: `uvw.exe` は `uv.exe` の隣にあった。
- 2026-12-22、uv 0.14.0 で確認: ほかの主な入れ方でも `uvw.exe` は入る。配布物とマニフェストを読んだもので、実際に入れての確認はしていない。

  | 入れ方 | `uvw.exe` | 根拠 |
  |---|---|---|
  | スタンドアロンのインストーラー | ある | リリース [0.14.0](https://github.com/astral-sh/uv/releases/tag/0.14.0) の `uv-x86_64-pc-windows-msvc.zip` の中身は `uv.exe`、`uvw.exe`、`uvx.exe`。`https://astral.sh/uv/install.ps1` の `bins` にも3つともある |
  | winget(`astral-sh.uv`) | ある | [0.14.0 のマニフェスト](https://github.com/microsoft/winget-pkgs/blob/81236e0747d0ff5aebef97563a4380948635b409/manifests/a/astral-sh/uv/0.14.0/astral-sh.uv.installer.yaml) の `NestedInstallerFiles` に `uvw.exe`(コマンド名 `uvw`)がある |
  | scoop(`main/uv`) | ある | [0.14.0 の `bucket/uv.json`](https://github.com/ScoopInstaller/Main/blob/94697b1af28dc07f2620b793e885e65b2c420911/bucket/uv.json) の `bin` に `uvw.exe` がある |

- 2026-12-22、uv 0.11.16 で確認: PATH を `uv.exe` だけのフォルダと `System32` にすると、`build-offline-gui.bat` は `.venv\Scripts\pythonw.exe` を直接起動し、その下に元の Python の `python.exe` がつながった。`uvw.exe` は起動しなかった。プロセスで確かめたもので、画面での目視は **(未確認)**。
- 2026-12-20 確認: `build-offline-gui.bat` から起動すると、プロセスは uvw.exe → uv.exe(conhost を伴うが、ウィンドウは出ない) → `.venv\Scripts\pythonw.exe` → 元の Python の `python.exe` の順につながった。タイトルを持つウィンドウは `odekake-winpython` だけだった。プロセスのウィンドウタイトルで確かめたもので、画面での目視は **(未確認)**。
- `build-offline.bat` をダブルクリックすると、フォルダ選択ダイアログ(tkinter)がコンソールの前面に出て、`initialDir`(当時のキー名)のフォルダで開いた。完了時のポップアップは最前面に出た(ユーザーが確認)。
- PowerShell 版と Python 版で同じ試験用プロジェクトを4通りの設定でビルドし、外側 ZIP と winpython の中身(名前とサイズ)が一致した。違ったのは、外側 ZIP の中の winpython.zip の格納方法だけだった(PowerShell 版は deflate の無圧縮ブロック、Python 版は stored)。

---

## 既知の制限と未確認事項

- インターネットもシステムの Python もない PC での実行は、未確認。日本語と空白を含む別のパスに展開して動くことは確認済み。
- 失敗したときのポップアップの表示。(未確認)
- ハッシュのない行(path 依存、git 依存など)がある場合に、pip モードが失敗するか。(未検証)
- Windows 11 の新しいビルドのエクスプローラーで 7z を展開できるか。(未確認) Windows 10 や古いビルドの `tar.exe` は、7z(LZMA2)を読めない可能性がある。(推測)

## Defender スキャン(issue #30)

- オプトインにする。ビルド時間が増え、他社製のウイルス対策ソフトが入った PC では Defender が動いていない場合があるため。
- 内側の WinPython アーカイブは展開後に削除し、展開した内容と二重にスキャンしない。
- `-DisableRemediation` は使わない。Issue #30 の実機調査(2026-10-09 / 2026-10-15)で、付けると開始・終了のイベントが記録されなかったため。
- 終了コードだけで脅威を判定しない。Issue #30 の実機調査(2026-10-16)では、脅威があっても終了コードは 0 だった。標準出力とイベントを突き合わせ、食い違いを成功としない。
- 証跡は Defender の出力を保持する。スクリプトが作った要約より、提供元の記録を持ち出し申請に使うため。スクリーンショットは対象パスや定義バージョンが出ず、CLI スキャンの表示も未確認なので使わない。
- 一時パスは長い形式に直す。短い形式のパスとイベントのパスが一致しない可能性があるため(推測)。
- 検出イベントの検索範囲は展開前からにする。展開中にリアルタイム保護が隔離すると、明示的なスキャンの開始時にはファイルが消え、標準出力だけでは検出を見逃す可能性があるため(推測)。

### 実機確認(2026-10-16、管理者権限なし)

- 無害な ZIP と 7z を内包する外側 ZIP を使い、展開、Defender 実行、1000 / 1001 の取得、一時フォルダの削除を確認した。WinPython 本体を用いたビルド全体の確認ではない。
- ZIP 内に深さ20階層(パス長260文字超)と日本語ファイル名を持つ無害なデータを入れた場合も、展開後のスキャンとイベント取得まで動いた。この PC では `LongPathsEnabled = 1`。0 の環境は **(未検証)**。
- 脅威なしの標準出力は `found 0 threats` ではなく `found no threats` だった。数値の形式に加えて、この実機で確認した英語表記もゼロとして扱う。未知の文言は成功としない。
- リアルタイム保護による書き込み時の隔離が起きる環境は未検証。EICAR を使った追加確認は行っていない。
