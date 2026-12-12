# Verification scope

Checked on 2026-12-12 on macOS 27.2.1 arm64. All inputs were synthetic. The CLI used a trusted interpreter on the same machine for each run. No third-party packages, target interpreters or live user environments were involved.

## Reproduce the packaged checks

Run these from the repository root with a supported CPython.

```sh
python -I -S -B -m unittest discover -s tests -v
```

| Runner | Original tests including the example | New regressions | Total |
| --- | --- | --- | --- |
| CPython 3.10.22 | 19 passed | 14 passed | 33 passed |
| CPython 3.15.2 | 19 passed | 14 passed | 33 passed |

[Command tests](../tests/test_cli.py) invoke the script in subprocesses. They cover swapped inputs, role and form changes with identical bytes, hidden installed changes, namespace fallback, case, native and bytecode candidates, links and FIFOs, frozen names, invalid arguments, output failures, startup markers and RECORD ambiguity. Synthetic canaries check both streams for leaked inputs. A would-be side effect and cache checks look for accidental execution or writes.

[The example test](../tests/test_examples.py) checks both text and JSON against the bundled, deliberately partial site layouts. Each synthetic RECORD contains just the two rows needed for the demonstration. No distributions are installed. The two copies of the quiz and the RECORD files are byte-identical.

## Changes measured against local commit `b9c5b4f`

| Reproduction | Original | Updated |
| --- | --- | --- |
| [Help and quiz](../tests/test_usage.py) in a 60-column budget | Longest lines 73 and 185 columns | 58 and 57 columns. The quiz JSON stayed byte-identical. |
| SITE is a virtual environment root with a regular `pyvenv.cfg` | Treated as a search directory | Exit 2 identifies the side and suggests its site-packages directory. |
| [Project and site point to the same directory](../tests/test_evidence.py), including a symlink alias | Reported shadowing | No shadow. Two distinct roots with identical bytes still count. |
| An unrelated RECORD is empty or has an empty path | Reported a unique match | `unknown`, a null release comparison and `RECORD-incomplete` |
| [Interrupt during blocked JSON output](../tests/test_process.py) | Traceback included a local path | Exit 130 without a traceback. Already delivered bytes cannot be recalled. |
| [Repeated identical project and site paths](../tests/test_shared_inputs.py) | Each source and RECORD opened twice | Each opened once. An alias spelling is still checked separately. |

The last test counts actual fixture opens in an isolated process with a Python audit hook. The interruption test sends SIGINT after output starts. An additional startup check on macOS CPython 3.9.6 verified the unsupported-runner diagnostic and exit 2 only.

Both README examples ran on synthetic inputs. A 60 × 24 pseudo-terminal check covered help, the quiz, unknown entries, invalid names, invalid site directories and combined warnings on both supported test interpreters. The quiz fit in 23 rows. Arbitrarily long module names can still wrap.

### Timing sample

On CPython 3.15.2, a temporary harness alternated the original and updated CLI on the same inputs, excluding one warm-up per version. Each value is the median elapsed time of 11 fresh processes including startup and JSON capture. The larger sites each held 96 RECORD files of 1,250 rows each. The two projects were distinct in all cases. Receipt results and warnings agreed across versions.

| Synthetic layout | Original | Updated |
| --- | ---: | ---: |
| Two names, two rows per site | 540.1 ms | 412.7 ms |
| 32 names, two separate sites of 120,000 rows | 3,430.8 ms | 3,057.1 ms |
| 32 names, one shared site of 120,000 rows | 2,744.5 ms | 1,674.0 ms |

Machine load varied substantially. Even the original small case ranged from 88.5 to 1,157.3 ms. These observations do not predict throughput elsewhere. The direct open counts above establish the reduction in repeated work.

## Independent checks during review

In addition to the packaged suite, a temporary test assigned one of seven layouts to each of four roots. It used an absent entry, a bare namespace directory, a module with bytes A or B, a package with bytes A or B and a competing module, or an `.abi3.so` contender with a competing module. A and B were shared across module and package forms.

Each interpreter covered all 7⁴ combinations in 11 batched CLI calls per version. An independent table checked all four cells, both swap answers, the selected and installed byte comparisons, shadow flags, RECORD states and grouped exit codes. The original and updated versions agreed with the table on all **2,401 cases** per interpreter, with 212 same, 1,084 different and 1,105 unknown. These counts describe the constructed cases, not real-world frequencies. The matrix preceded the final change to defer a type annotation for the unsupported Python 3.9 diagnostic. The 33-test suite ran on the final script.

Separate checks used startup markers, unrelated FIFOs and before/after fixture snapshots to look for unintended access or changes. A snapshot is evidence for those runs only.

No Windows or Linux run, live import comparison, editable loader emulation or whole-package comparison was performed. The checks assess the [declared model](receipts.md).
