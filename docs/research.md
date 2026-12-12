# Why compare entry bytes?

Scope review, 2026-12-12. This was a review of the maintainers' published documentation and specifications. The comparison tools were not installed or benchmarked. It establishes a gap in the workflows reviewed, not a claim of global uniqueness.

## Use these tools first

| Question | Existing tool and primary evidence | What remains open here |
| --- | --- | --- |
| Where does my type checker find a definition? | [Pyright import resolution](https://github.com/microsoft/pyright/blob/main/docs/import-resolution.md) covers execution environments, workspace paths, stub packages, inline stubs and typeshed. | A stub can type-check correctly while the two selected Python files differ. |
| Which directories overlap on the search path? | [detect-shadowed-modules](https://pypi.org/project/detect-shadowed-modules/) lists duplicate directories, editable roots and possible owners. | A single local file can hide a package. No duplicate directory is needed. |
| What is installed? | [pip show -f](https://pip.pypa.io/en/stable/cli/pip_show/) lists distribution files. [pip inspect](https://pip.pypa.io/en/stable/reference/inspect-report/) exposes an environment report. [uv pip list, show and check](https://docs.astral.sh/uv/pip/inspection/) inspect installed packages and dependency consistency. | Two environments can report identical version labels while a local file wins or an installed file has changed. |
| Where does a name resolve in this interpreter? | [pywho trace](https://pypi.org/project/pywho/) reports a path and shadowing diagnostics. | One interpreter's trace leaves the other three project and installation combinations untested. |
| Do two declared search orders select different paths? | **[importroute](https://pypi.org/project/importroute/)** documents a checkout feature using `--compare-path` and `compare_routes`. Check your installed version. It handles dotted names, namespace portions and expected roots. | This directly covers the original route-diff idea. It deliberately compares lexical selections without reading source bytes. Identical copies in separate directories will have distinct paths. |
| Has an installed file changed relative to local metadata? | [sieve-scan](https://pypi.org/project/sieve-scan/) documents Python RECORD verification. | A clean installed copy might never be selected if a project file wins. |

## Decision

For route comparison alone, use **importroute**. Do not rebuild its trace or general resolver. The adjacent debugging question is whether the **entry bytes or package form** differ, and whether changing only the project or only the installation would reproduce the difference. This needs four observations from the same two pairs of roots. Check the installed entries against local RECORD evidence even when a project masks them. A copied file, an overriding file and a locally edited installation should leave different evidence. Never expose file contents, fingerprints, installation paths or metadata values in a receipt.

## Limits drawn from primary sources

- [Python path initialization](https://docs.python.org/3/library/sys_path_init.html) describes when the script directory is first. [PEP 420](https://peps.python.org/pep-0420/#specification) explains why a bare directory can be superseded by a later regular package or module.
- [Python site configuration](https://docs.python.org/3/library/site.html) includes path and code hooks. A bounded two-root calculation cannot promise a live import. The [command-line flags](https://docs.python.org/3/using/cmdline.html) allow an isolated runner with automatic site processing and bytecode writes disabled.
- [PyPA's installed-project specification](https://packaging.python.org/en/latest/specifications/recording-installed-packages/#the-record-file) defines CSV records, relative and absolute paths, optional hashes and URL-safe unpadded base64. A match is agreement with that local claim. A mismatch alone cannot establish why a file changed or authenticate its origin.
