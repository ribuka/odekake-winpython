# odekake-winpython

A general-purpose Python script (Windows only) that packages any uv project into a ZIP, based on WinPython, for carrying it into an offline Windows environment.

- Always respond in Japanese.
- `docs/spec.md` holds design decisions (with their reasons) and verified facts. Read the relevant sections before changing code.

## Repository layout

- `build-offline.bat`: Entry point. It runs `python -m odekake` with `uv run`, which installs this repository as an editable package.
- `build-offline-gui.bat`: Opens the window (`python -m odekake --gui`) with `uvw run ... pythonw` (or `.venv`'s `pythonw.exe` when `uvw` is not on PATH), after `uv sync` in its console.
- `src/odekake/cli.py`: Command line entry point (arguments and the build flow). `src/odekake/__main__.py` calls it.
- `src/odekake/*.py`: Implementation modules (settings, project inspection, WinPython, ZIP, logging, GUI).
- `src/odekake/app.py` / `src/odekake/form.py`: The window (tkinter) and its logic that does not need tkinter (tested on Ubuntu too).
- `pyproject.toml` / `uv.lock`: The tool's own Python requirement and dependencies (runtime: loguru; dev: pytest, ruff, ty).
- `.python-version`: The Python version that `uv run` (the `.bat`, local runs, and CI) uses to run the tool.
- `config/settings.toml`: Shared default settings. Per-user overrides go in `config/settings.local.toml` (gitignored).
- `tests/test_*.py`: pytest unit tests.
- `.github/workflows/ci.yml`: CI (ruff check, ty check, and pytest on Ubuntu) for pull requests.
- `README.md`: What the tool is, a Quickstart, and links to the user docs.
- `docs/usage.md`, `docs/config.md`, `docs/offline.md`, `docs/virus-scan.md`, `docs/development.md`: User docs (usage and options, settings, preparing the target PC, Defender scan, running the tests).
- `docs/spec.md`: Design notes. Open issues and pending ideas are GitHub issues.
- `VERSION`: Release version, also read by hatchling as the package version. Pushing a change to it on `main` triggers the release workflow.
- `.agents/docs/common/`: Agent docs copied as-is from another repository. Do not edit them here; see its `README.md`.

## Coding

- Do not add runtime dependencies other than loguru, and keep the code working on Python 3.11 and later.
- Coding rules for every language (keeping the code easy to change): [.agents/docs/common/coding.md](.agents/docs/common/coding.md)
- Python coding rules, including the ruff and ty checks: [.agents/docs/common/python.md](.agents/docs/common/python.md)
- Run `uv run -m ruff check .`, `uv run -m ruff format --check .`, and `uv run -m ty check` before committing. The ruff rules and limits and the ty rules are set in `pyproject.toml`.
- Run `uv run pytest` after changing `src/odekake/*.py`, and add or update tests for the changed behavior. The tests must not require network access.
- Adding or changing tests: [.agents/docs/common/testing.md](.agents/docs/common/testing.md)
- Running pytest (a targeted run, the Codex sandbox): [.agents/docs/common/pytest.md](.agents/docs/common/pytest.md)
- CI runs the tests on Ubuntu. Mark tests that need Windows (tar.exe, Windows paths, tkinter dialogs, running python.exe) with `pytest.mark.skipif(sys.platform != "win32", ...)`; write the rest to pass on Ubuntu too.
- Write user-facing text (log output, console messages, exception messages, GUI text), code comments, docstrings, argument help, and test names in English.
- `README.md` and the files under `docs/` are written in Japanese. Keep them in Japanese.
- Writing READMEs and docs (read before editing `README.md`, a file under `docs/`, `AGENTS.md`, or a file under `.agents/docs/`): [.agents/docs/common/docs.md](.agents/docs/common/docs.md)

## Working with the spec

- `docs/spec.md` records only what the code and tests cannot tell: why a design was chosen (including rejected alternatives) and facts verified by investigation. Do not restate behavior that the code, tests, or user docs already describe.
  - User-facing usage, options, and settings belong in the user docs under `docs/` (listed in the README's Docs section), not in the root `README.md`.
  - Work plans, build/verification logs, and discussion history belong in issues and pull requests.
- Status markers in `docs/spec.md`:
  - **(推測)** / **(未検証)**: Not backed by evidence.
  - **(未決定)**: Awaiting the user's decision. Do not settle these on your own; ask the user.
  - Statements without a marker are decided or verified.
- For items marked "実装時に提案すること" (to be proposed during implementation), present a proposal and get approval before implementing it.
- When a change involves a new design decision or a newly verified fact, add it to `docs/spec.md`. Mark facts verified on a real machine with the date.

## Collaboration

- Act as an equal, critical technical partner. Point out problems with assumptions or design candidly instead of going along with them.
- Clearly separate guesses from verified facts.

## GitHub

### Commit

- Commit messages: [.agents/docs/common/commit.md](.agents/docs/common/commit.md)
- Before committing, check that no personal information is included: user names, email addresses, local paths (e.g. `C:\Users\...`), machine names, or tokens.
- Do not put personal paths in `config/settings.toml`: it is committed. Put them in `config/settings.local.toml`, which is gitignored.

## Temporary files

- Create all temporary scripts and investigation files under `tmp/` at the repository root (gitignored).
- Do not create temporary files elsewhere: other places are tracked or outside the repository. Delete them when the task is complete.
