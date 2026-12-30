# lfglabs-dev/lean-native

- **Upstream URL:** https://github.com/lfglabs-dev/lean-native
- **Tier:** [`systems-hardware-physics`](../by-tier/systems-hardware-physics.md) | **Trust:** `curated` (`curated`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `b039b78b770e0aef67736ab4f7edc7f25067018c`
- **Formal Proof Files:** `1,297` (out of `1,808` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/lfglabs-dev__lean-native.jsonl.gz` (15.1 KB)
- **Upstream Git Size:** `26.71 MB` | **Stars:** `39` | **License:** `MIT`
- **Lean Toolchain:** `leanprover/lean4:v4.37.1` | **Last Pushed:** `2026-12-29T23:20:03Z`
- **Notes:** Formally verified optimizing compiler backend for Lean 4 (LCNF -> LNIR -> LLVM IR, parallel loop splitting, and opt-in GPU/MCU targets).

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo lfglabs-dev/lean-native
python3 scripts/gigalean.py fetch lfglabs-dev/lean-native --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 1,193 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 54 |
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 24 |
| [`analysis`](../by-domain/analysis.md) | 14 |
| [`number-theory`](../by-domain/number-theory.md) | 4 |
| [`algebra`](../by-domain/algebra.md) | 2 |
| [`geometry-topology`](../by-domain/geometry-topology.md) | 2 |
| [`category-theory`](../by-domain/category-theory.md) | 1 |
| [`combinatorics`](../by-domain/combinatorics.md) | 1 |
| [`measure-dynamics`](../by-domain/measure-dynamics.md) | 1 |
| [`optimization-numerical`](../by-domain/optimization-numerical.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `computer-science-verification` | `LeanNative` | 792 |
| `computer-science-verification` | `verification` | 348 |
| `hardware-circuits-zk` | `LeanNative` | 54 |
| `computer-science-verification` | `benchmarks` | 41 |
| `tensors-ml-gpu` | `LeanNative` | 22 |
| `analysis` | `LeanNative` | 14 |
| `computer-science-verification` | `Root` | 9 |
| `number-theory` | `LeanNative` | 4 |
| `computer-science-verification` | `scripts` | 3 |
| `algebra` | `LeanNative` | 2 |
| `geometry-topology` | `LeanNative` | 2 |
| `tensors-ml-gpu` | `Root` | 2 |
| `optimization-numerical` | `LeanNative` | 1 |
| `measure-dynamics` | `LeanNative` | 1 |
| `combinatorics` | `benchmarks` | 1 |
| `category-theory` | `benchmarks` | 1 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`LeanNative/Proofs/LLVMAst/ModuleRoundtripProofs.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Proofs/LLVMAst/ModuleRoundtripProofs.lean)
- `algebra`: [`LeanNative/Tests/Wave2UnifiedAlgebraTests.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Tests/Wave2UnifiedAlgebraTests.lean)
- `analysis`: [`LeanNative/Analysis/AiPcc.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Analysis/AiPcc.lean)
- `analysis`: [`LeanNative/Analysis/AiPccJoin.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Analysis/AiPccJoin.lean)
- `analysis`: [`LeanNative/Analysis/ModularDiv.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Analysis/ModularDiv.lean)
- `category-theory`: [`benchmarks/ordinary/programs/state_monad.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/benchmarks/ordinary/programs/state_monad.lean)
- `combinatorics`: [`benchmarks/ordinary/programs/graph_bfs.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/benchmarks/ordinary/programs/graph_bfs.lean)
- `computer-science-verification`: [`LeanNative.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative.lean)
- `computer-science-verification`: [`LeanNative/AMDGPU/AMDGCNMachine.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/AMDGPU/AMDGCNMachine.lean)
- `computer-science-verification`: [`LeanNative/AMDGPU/HsacoElf.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/AMDGPU/HsacoElf.lean)
- `geometry-topology`: [`LeanNative/Proofs/Par/Fold/Affine.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Proofs/Par/Fold/Affine.lean)
- `geometry-topology`: [`LeanNative/Proofs/RV32AffineMatch.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Proofs/RV32AffineMatch.lean)
- `hardware-circuits-zk`: [`LeanNative/Dataflow/Extract.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Dataflow/Extract.lean)
- `hardware-circuits-zk`: [`LeanNative/Dataflow/GPUBridge.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Dataflow/GPUBridge.lean)
- `hardware-circuits-zk`: [`LeanNative/Dataflow/Gpu.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Dataflow/Gpu.lean)
- `measure-dynamics`: [`LeanNative/Roadmap/Loop/Flow.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Roadmap/Loop/Flow.lean)
- `number-theory`: [`LeanNative/Proofs/Passes/CongruenceDagProofs.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Proofs/Passes/CongruenceDagProofs.lean)
- `number-theory`: [`LeanNative/Proofs/Passes/ModularDivMbaRules.lean`](https://github.com/lfglabs-dev/lean-native/blob/b039b78b770e0aef67736ab4f7edc7f25067018c/LeanNative/Proofs/Passes/ModularDivMbaRules.lean)
