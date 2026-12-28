# import-swapcheck

[中文快速开始](README.zh-CN.md) · [How to read a receipt](docs/receipts.md) · [Alternatives and evidence](docs/research.md) · [MITNC-1.0](LICENSE)

The same quiz gives different answers on two machines. Both installations say version 1.0. **Would switching just the project folder reproduce the other machine's entry file? What about switching just the installed packages?**

Run one offline command against two pairs of local directories. It models both swaps without moving files, starting either target Python or importing the selected code. It also checks the installed entries against local `RECORD` hashes, including copies hidden by a project.

If you only need to compare search paths or follow dotted imports, see [importroute](https://pypi.org/project/importroute/) and its documented checkout feature `--compare-path`.

## Try the included quiz

Run this in the directory containing `import_swapcheck.py` and `examples/`. Use a trusted POSIX CPython 3.10+ and keep all three startup flags. Replace `python` with the executable's path if needed. No setup, pip or network access is required.

```sh
python -I -S -B import_swapcheck.py \
  --left examples/left/project examples/left/site \
  --right examples/right/project examples/right/site \
  lesson_math grading
```

**Expect exit 1.** The [left quiz](examples/left/project/quiz.py) and [right quiz](examples/right/project/quiz.py) are identical, but both imports differ. The command never runs either script. Read `Matches RR` for the result of each swap.

| Name | Swap just the project | Swap just the site | What to inspect |
| --- | --- | --- | --- |
| `lesson_math` | Matches right | Does not match | The left [local module](examples/left/project/lesson_math.py) rounds the score. It hides a package whose installed entry is identical on both sides. |
| `grading` | Does not match | Matches right | The [right installation](examples/right/site/grading.py) uses 70 instead of 60. The files have the same size and release label. Only the right entry disagrees with its local hash. |

## Check your own copies

Each side takes two paths in order. For a script at `course-a/lessons/quiz.py`, use `course-a/lessons` as **PROJECT**. For **SITE**, open the environment's `lib/pythonX.Y/` folder and choose its `site-packages` directory. Both must be accessible locally. The tool never activates an environment.

Replace the four example paths and the import name below. Repeat a path if both sides share it. Identical paths in the same role are read once per command. Quote paths containing spaces. Omit `--json` for text.

```sh
python -I -S -B import_swapcheck.py --json \
  --left ./course-a/lessons \
    ./course-a/.venv/lib/python3.12/site-packages \
  --right ./course-b/lessons \
    ./course-b/.venv/lib/python3.13/site-packages \
  widget
```

### If you get stuck

| Signal | What to check |
| --- | --- |
| `--left SITE` or `--right SITE` | Use the actual installation directory. A Python executable or virtual environment root such as `.venv` will not work. |
| Invalid `NAME` | For `from widget.tools import score`, pass `widget`. Use the name from the import statement, which may differ from the distribution name. |
| `missing` or `namespace` | Look for `widget.py` or `widget/__init__.py` directly under one of the specified roots. A namespace alone has no single source entry. |
| `RECORD-incomplete` | The site has missing, malformed or unreadable metadata, or the scan hit a limit. Compare the entry bytes separately. A missing claim cannot establish whether the file was edited. |

Run `python -I -S -B import_swapcheck.py --help` to see the complete example again.

### Exit codes

- **0** means the selected entries agree on project/site role, module/package form and SHA-256 of their bytes. Absolute locations may differ.
- **1** means a role, form or byte difference. Look at `bytes` separately if an identical file moved.
- **2** means invalid invocation, unsupported runner or output failure.
- **3** means at least one requested pair is inconclusive. This takes precedence over 1. A missing entry on both sides also returns 3.
- **130** means the command caught Ctrl+C during the comparison or output. Discard partial output on 2 or 130. A caller redirecting output should save it separately until the command finishes.

## How far to trust the result

The model checks just the declared project then site. A package contributes only its `__init__.py`. The receipt cannot establish runtime behavior, dependency equality or whether the code will load. Custom finders, editable hooks, archives, cache state and changes to the search path are outside scope. See [limits and JSON fields](docs/receipts.md).

Use a trusted interpreter with `-I -S -B` from the start. Those flags isolate the runner, disable automatic site processing and suppress bytecode writes. A script cannot undo code already run at interpreter startup. Receipts expose the **module names you request** and fixed diagnostic labels. They omit full paths, source, hash values, environment variables and distribution names or versions. Check the names before sharing.

Run the [offline test suite](docs/verification.md) with `python -I -S -B -m unittest discover -s tests -v`. Validation covers local macOS arm64 on CPython 3.10.22 and 3.15.2.

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。

### Name lists and exclusive JSON files (`--name-file`, `--out`)

Pass `--name-file names.txt` to read comma- or whitespace-separated module names from a non-symlink UTF-8 regular file of at most 64 KiB. File tokens merge with positional `NAME` arguments at the position where `--name-file` appears, and duplicates collapse in first-seen order. Together they share the limit of 256 raw tokens before deduplication; each token must be a non-keyword ASCII identifier without `.` and without a leading `-`. Paths starting with `-` can be written as `./-names.txt`.

Pass `--out report.json` to also write the JSON receipt with exclusive creation to a **new** file. Existing files, directories and symlinks (including dangling symlinks) are never overwritten. The file is written for exit codes `0`, `1` and `3` (with human or `--json` stdout unchanged); invalid arguments exit `2` without creating it. If exclusive creation or writing fails, the command returns `2` with empty stdout and a fixed stderr message.

### Markdown tables and name exclusions (`--markdown`, `--exclude`)

`--markdown` prints a Markdown table (`name`, `status`, `LL`, `LR`, `RL`, `RR` cells as `origin/kind` with escaped pipes, backticks and HTML) instead of the default human text. It is mutually exclusive with `--json` and non-repeatable; exit codes `0`/`1`/`3` and `--out` JSON contents are unchanged.

`--exclude NAME` (repeatable) removes names from the merged, first-seen-deduplicated list after positional and `--name-file` tokens combine. Exclusion names must be valid non-keyword ASCII identifiers without `.` or leading `-`, do not count toward the 256 raw-name budget, and excluding absent names is ignored. If every name is excluded, exit `2` with `all names excluded.`.


### CSV stdout and focused views (`--csv`, `--only-different`)

Pass `--csv` to print a CSV table (`name,status,LL_kind,LR_kind,RL_kind,RR_kind,bytes`) to stdout; it is non-repeatable and mutually exclusive with `--json` and `--markdown`, and composes with `--out` (which still writes the full JSON receipt). `--name-file` now accepts a leading UTF-8 BOM. `--only-different` hides `same` rows from human/Markdown/CSV stdout views only; JSON and exit codes still reflect all rows.
