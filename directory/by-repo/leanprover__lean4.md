# leanprover/lean4

- **Upstream URL:** https://github.com/leanprover/lean4
- **Tier:** [`core-foundation`](../by-tier/core-foundation.md) | **Trust:** `verified_core` (`curated`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`master`):** `10a199ed5bdc1a997d2c8f9775cda8db49d1159e`
- **Formal Proof Files:** `8,863` (out of `16,303` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/leanprover__lean4.jsonl.gz` (95.0 KB)
- **Upstream Git Size:** `8.12 GB` | **Stars:** `11,230` | **License:** `Apache-2.0`
- **Lean Toolchain:** `build/release/stage1` | **Last Pushed:** `2026-12-27T11:53:18Z`
- **Notes:** Official Lean 4 programming language, standard library (Init/Std), kernel, and theorem prover.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo leanprover/lean4
python3 scripts/gigalean.py fetch leanprover/lean4 --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tactics-meta-infrastructure`](../by-domain/tactics-meta-infrastructure.md) | 8,239 |
| [`algebra`](../by-domain/algebra.md) | 244 |
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 113 |
| [`formalized-papers-general`](../by-domain/formalized-papers-general.md) | 96 |
| [`information-game-theory`](../by-domain/information-game-theory.md) | 39 |
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 36 |
| [`number-theory`](../by-domain/number-theory.md) | 20 |
| [`category-theory`](../by-domain/category-theory.md) | 19 |
| [`theoretical-physics-quantum-gravity`](../by-domain/theoretical-physics-quantum-gravity.md) | 18 |
| [`probability-statistics`](../by-domain/probability-statistics.md) | 17 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 6 |
| [`logic-foundations`](../by-domain/logic-foundations.md) | 6 |
| [`combinatorics`](../by-domain/combinatorics.md) | 4 |
| [`linear-representation`](../by-domain/linear-representation.md) | 3 |
| [`optimization-numerical`](../by-domain/optimization-numerical.md) | 2 |
| [`algebraic-geometry`](../by-domain/algebraic-geometry.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tactics-meta-infrastructure` | `tests` | 5,351 |
| `tactics-meta-infrastructure` | `Lean` | 1,506 |
| `tactics-meta-infrastructure` | `Init` | 689 |
| `tactics-meta-infrastructure` | `Std` | 454 |
| `algebra` | `tests` | 241 |
| `tactics-meta-infrastructure` | `lake` | 173 |
| `computer-science-verification` | `tests` | 66 |
| `formalized-papers-general` | `doc` | 60 |
| `tactics-meta-infrastructure` | `doc` | 46 |
| `computer-science-verification` | `Std` | 45 |
| `information-game-theory` | `tests` | 38 |
| `tensors-ml-gpu` | `tests` | 36 |
| `formalized-papers-general` | `tests` | 36 |
| `number-theory` | `tests` | 20 |
| `theoretical-physics-quantum-gravity` | `tests` | 18 |
| `probability-statistics` | `tests` | 16 |
| `category-theory` | `Std` | 9 |
| `tactics-meta-infrastructure` | `script` | 8 |
| `category-theory` | `tests` | 8 |
| `hardware-circuits-zk` | `tests` | 6 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`src/lake/Lake/Build/Module.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/lake/Lake/Build/Module.lean)
- `algebra`: [`src/lake/Lake/Build/ModuleArtifacts.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/lake/Lake/Build/ModuleArtifacts.lean)
- `algebra`: [`src/lake/Lake/Config/Module.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/lake/Lake/Config/Module.lean)
- `algebraic-geometry`: [`tests/elab/ppMotives.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/elab/ppMotives.lean)
- `category-theory`: [`src/Std/Do/WP/Monad.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/Do/WP/Monad.lean)
- `category-theory`: [`src/Std/WP/Monad.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/WP/Monad.lean)
- `category-theory`: [`src/Std/WP/Monad/Basic.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/WP/Monad/Basic.lean)
- `combinatorics`: [`tests/elab/grindLatticeNorm.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/elab/grindLatticeNorm.lean)
- `combinatorics`: [`tests/elab/vcgenDepAssertionLattice.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/elab/vcgenDepAssertionLattice.lean)
- `combinatorics`: [`tests/pkg/find_matching_decl/FindMatchingDecl.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/pkg/find_matching_decl/FindMatchingDecl.lean)
- `computer-science-verification`: [`src/Std/Http/Data/URI/Parser.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/Http/Data/URI/Parser.lean)
- `computer-science-verification`: [`src/Std/Http/Protocol/H1.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/Http/Protocol/H1.lean)
- `computer-science-verification`: [`src/Std/Http/Protocol/H1/Config.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/src/Std/Http/Protocol/H1/Config.lean)
- `formalized-papers-general`: [`doc/examples/Certora2022/ex1.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/doc/examples/Certora2022/ex1.lean)
- `formalized-papers-general`: [`doc/examples/Certora2022/ex10.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/doc/examples/Certora2022/ex10.lean)
- `formalized-papers-general`: [`doc/examples/Certora2022/ex11.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/doc/examples/Certora2022/ex11.lean)
- `hardware-circuits-zk`: [`tests/compile/phashmap_lookup.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/compile/phashmap_lookup.lean)
- `hardware-circuits-zk`: [`tests/elab/irDeclLookup.lean`](https://github.com/leanprover/lean4/blob/10a199ed5bdc1a997d2c8f9775cda8db49d1159e/tests/elab/irDeclLookup.lean)
