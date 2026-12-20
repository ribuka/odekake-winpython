# 開発

このリポジトリを修正する人向けに、テストとチェックの実行のしかたを書きます。

## テスト

`src\odekake\*.py` の一部に、pytest の単体テストがあります(`tests\`)。WinPython のダウンロードもネットワークも使わず、数秒で終わります。`git` は使います。

リポジトリのフォルダで次を実行します(初回は uv が pytest、ruff、ty を入れます)。

```powershell
uv run pytest
uv run ruff check
uv run ruff format --check
uv run ty check
```

PR では、GitHub Actions(ubuntu)で `ruff check`、`ty check`、pytest が走ります。Windows でしか動かないテストは、ubuntu では飛ばします。
