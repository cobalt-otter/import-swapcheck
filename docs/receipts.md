# Reading a receipt

A receipt describes one scan of four local directories. Reproduce it by rerunning the same command on the same inputs. Directory names, file contents and digests stay out of the report, so two archived receipts cannot establish historical byte equality.

## Read the four cells

For each requested top-level name, imagine starting with the left project and left installation. Swap one input at a time. The first letter always identifies the project and the second identifies the installation.

| | Left site | Right site |
| --- | --- | --- |
| **Left project** | `LL` original left | `LR` swap only the site |
| **Right project** | `RL` swap only the project | `RR` original right |

The tool evaluates these combinations in memory. It never edits a file or changes a search path. For example, run the bundled pair with `--json` and inspect the `grading` row.

| Field | Value for `grading` | Interpretation |
| --- | --- | --- |
| `cells.LL` and `cells.RR` | Both `site/module` | Both entries are a single installed `.py` file. |
| `bytes` | `different` | The SHA-256 digests of the selected raw bytes differ, even though the file sizes agree. |
| `project_swap_matches_right` | `false` | The right project with the left installation still selects different bytes. |
| `site_swap_matches_right` | `true` | Switching only the installation reproduces the right entry's form and bytes. |
| `installed.same_release` | `true` | The two claiming distribution directories have matching release labels. |
| `installed.right` | `mismatch` | The right file disagrees with its local RECORD. The receipt cannot tell who changed what. |

Each swap compares **form and bytes** against RR. The winning role is irrelevant to these two questions. Both swaps can succeed, or neither may be sufficient. A swap field is `null` if an original entry or that swapped entry could not be compared. Only the original LL/RR comparison sets the process exit status.

## JSON schema 1

Top-level fields are `schema`, a plain-language `scope`, site marker `warnings` for `left` and `right`, and `results` in first-request order. Duplicate names collapse to one row. Each row includes the name and the following evidence.

- `cells` gives each pairing's `origin` (`project`, `site` or `none`), `kind` (`module`, `package`, `namespace`, `missing` or `unsupported`) and a fixed `reason` for unsupported cases. For an unsupported entry the origin can indicate where the scan stopped.
- `status` compares role, form and bytes. `bytes` compares only content. Each yields `same`, `different` or `unknown`. Only two concrete source entries are comparable. Moving the same source between installations alone leaves the role unchanged. A line-ending change affects bytes.
- `shadowed.left` and `shadowed.right` flag concrete sources in distinct roots on one side with the project winning. A project and a site pointing to the same directory, including aliases, do not count as two roots. A false value can also reflect incomplete evidence. Check the kinds.
- `installed` compares the two site entries even when both are hidden. Its `bytes`, `left_kind`, `right_kind`, `left_reason` and `right_reason` refer only to those entries. Its `left` and `right` fields report the local RECORD checks below. These fields do not change the exit code.

### Local evidence

For a selected site source, the tool looks for exact relative, `./`-prefixed or supported absolute spellings of its path in UTF-8 CSV files (with or without a leading BOM) named `*.dist-info/RECORD`. Rows supply strings to compare. They never direct filesystem access. Other path spellings can be missed.

The site warning `RECORD-incomplete` means a scan could not establish whether all relevant claims were seen. Examples include an empty RECORD, a row with an empty path, missing files and read limits. A proven duplicate stays ambiguous. An unsupported hash in a single claim can give `unknown` for that file without invalidating the rest of the scan.

| State | Meaning |
| --- | --- |
| `match` | A unique claim's unpadded URL-safe SHA-256 and optional size agree. |
| `mismatch` | A well-formed SHA-256 claim or its supplied size disagrees. |
| `no-hash` | The matching row has a blank hash field. Size alone cannot verify contents. |
| `unclaimed` | No recognized row claims the file. |
| `ambiguous` | Several rows claim it, possibly in the same file. |
| `unknown` | Metadata was incomplete, malformed, unsupported or beyond the scan limits. An unrelated unreadable RECORD can prevent establishing uniqueness. |
| `unavailable` | The site has no comparable source entry. |

`same_release` compares the two unique claimants' directory labels. Distribution names are lowercased and runs of dots, underscores and hyphens become a hyphen. Version tokens are compared literally without PEP 440 equivalence. Missing or unusable labels yield `null`. The tool does not read METADATA, direct URLs, provenance or signatures. A matching local RECORD cannot authenticate code.

## Confidence limits

- Supply stable, trusted directory roots, with the project and installation serving distinct roles. Roots may be aliases. Candidate files, package directories and RECORD metadata beneath them must not be symlinks. Use an extracted directory for archives. Concurrent edits can race the scan. No atomic snapshot is taken.
- Repeated identical path arguments in the same role share one scan per invocation. Differently spelled aliases are scanned separately because they may match different absolute RECORD paths. A SITE containing a regular `pyvenv.cfg` is rejected as a likely virtual environment root.
- Each pair searches the project then site by exact spelling. In one root `name/__init__.py` outranks `name.py`. A bare directory is only a namespace portion and yields to a later concrete entry. No descendant modules are compared.
- The model declines runner standard-library, built-in and frozen names, startup modules, native contenders including tagged `.so` and `.pyd`, legacy bytecode without source, symlinks, non-regular files and unreadable entries. The runner's name set may differ from another Python's. A native suffix is treated conservatively even when the target ABI is unknown.
- Site warnings indicate markers such as `.pth`, `.start`, `sitecustomize` and `usercustomize`. They are neither read for startup configuration nor executed. Warnings leave the explicit two-root calculation intact. Their absence cannot rule out hooks. Custom loaders, import caches, editable finders, ZIP imports, other search paths and initializer behavior are outside scope.
- Request 1–256 ASCII top-level identifiers, excluding Python keywords. Each directory scan is limited to 100,000 names. A source or RECORD is capped at 8 MiB. At most 4,096 metadata directories and 64 MiB of RECORD data are considered per site. These are work limits. A slow filesystem can still block.

### CLI file options (`--name-file`, `--out`)

`--out NEW.json` writes the exact serialized JSON receipt (plus a trailing newline) with `O_CREAT | O_EXCL` after argument validation and scanning complete, before stdout is written. An existing file or symlink fails with exit `2` and empty stdout. `--name-file` tokens are validated by the same ASCII identifier rules as positional `NAME` tokens and are never opened as module paths.


### CSV stdout view and `--only-different`

`--csv` writes a CSV view on stdout (mutually exclusive with `--json` and `--markdown`); `--out` always writes the full schema 1 JSON receipt and exit status comes from all rows. `--only-different` filters only the human/Markdown/CSV view, never `--json` or `--out`. `--name-file` decodes with `utf-8-sig` to accept a leading BOM.
