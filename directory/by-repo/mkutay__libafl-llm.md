# mkutay/libafl-llm

- **Upstream URL:** https://github.com/mkutay/libafl-llm
- **Tier:** [`community-discovered`](../by-tier/community-discovered.md) | **Trust:** `community` (`github_search`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `46b9e157d4e8b34935c458f669a39ce4e620005c`
- **Formal Proof Files:** `1,753` (out of `1,810` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/mkutay__libafl-llm.jsonl.gz` (18.6 KB)
- **Upstream Git Size:** `14.94 MB` | **Stars:** `3` | **License:** `Unknown`
- **Lean Toolchain:** `leanprover/lean4:nightly-2026-12-26` | **Last Pushed:** `2026-12-27T09:35:27Z`
- **Notes:** Auto-discovered via 6-hourly rolling GitHub Lean 4 ecosystem sweep.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo mkutay/libafl-llm
python3 scripts/gigalean.py fetch mkutay/libafl-llm --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 1,667 |
| [`algebra`](../by-domain/algebra.md) | 33 |
| [`information-game-theory`](../by-domain/information-game-theory.md) | 16 |
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 15 |
| [`number-theory`](../by-domain/number-theory.md) | 7 |
| [`probability-statistics`](../by-domain/probability-statistics.md) | 7 |
| [`linear-representation`](../by-domain/linear-representation.md) | 3 |
| [`theoretical-physics-quantum-gravity`](../by-domain/theoretical-physics-quantum-gravity.md) | 3 |
| [`algebraic-geometry`](../by-domain/algebraic-geometry.md) | 1 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tensors-ml-gpu` | `seeds` | 1,652 |
| `algebra` | `seeds` | 33 |
| `information-game-theory` | `seeds` | 16 |
| `computer-science-verification` | `seeds` | 15 |
| `tensors-ml-gpu` | `worker` | 15 |
| `probability-statistics` | `seeds` | 7 |
| `number-theory` | `seeds` | 7 |
| `theoretical-physics-quantum-gravity` | `seeds` | 3 |
| `linear-representation` | `seeds` | 3 |
| `algebraic-geometry` | `seeds` | 1 |
| `hardware-circuits-zk` | `seeds` | 1 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`seeds/lean-tests/computedFields.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/computedFields.lean)
- `algebra`: [`seeds/lean-tests/computedFieldsCode.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/computedFieldsCode.lean)
- `algebra`: [`seeds/lean-tests/deprecated_quot_precheck_field.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/deprecated_quot_precheck_field.lean)
- `algebraic-geometry`: [`seeds/lean-tests/ppMotives.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/ppMotives.lean)
- `computer-science-verification`: [`seeds/lean-tests/appParserIssue.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/appParserIssue.lean)
- `computer-science-verification`: [`seeds/lean-tests/compiler_bug_neutral.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/compiler_bug_neutral.lean)
- `computer-science-verification`: [`seeds/lean-tests/compiler_erase_bug.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/compiler_erase_bug.lean)
- `hardware-circuits-zk`: [`seeds/perf/short-circuit-and.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/perf/short-circuit-and.lean)
- `information-game-theory`: [`seeds/lean-tests/arrowDot.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/arrowDot.lean)
- `information-game-theory`: [`seeds/lean-tests/decEqMutualInductives.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/decEqMutualInductives.lean)
- `information-game-theory`: [`seeds/lean-tests/derivingBEqMutualOnce.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/derivingBEqMutualOnce.lean)
- `linear-representation`: [`seeds/lean-tests/irreducibleIssue.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/irreducibleIssue.lean)
- `linear-representation`: [`seeds/lean-tests/matrix.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/matrix.lean)
- `linear-representation`: [`seeds/perf/gf3-matrix-product.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/perf/gf3-matrix-product.lean)
- `number-theory`: [`seeds/lean-tests/convZetaLetExt.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/convZetaLetExt.lean)
- `number-theory`: [`seeds/lean-tests/grind_primes.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/grind_primes.lean)
- `number-theory`: [`seeds/lean-tests/simpZetaFalse.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/simpZetaFalse.lean)
- `probability-statistics`: [`seeds/lean-tests/12172_regression.lean`](https://github.com/mkutay/libafl-llm/blob/46b9e157d4e8b34935c458f669a39ce4e620005c/seeds/lean-tests/12172_regression.lean)
