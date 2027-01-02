# aurora-silicon/vane

- **Upstream URL:** https://github.com/aurora-silicon/vane
- **Tier:** [`community-discovered`](../by-tier/community-discovered.md) | **Trust:** `community` (`github_search`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `591e40ffa853327b1c0971af4a7ea58edf38858b`
- **Formal Proof Files:** `605` (out of `689` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/aurora-silicon__vane.jsonl.gz` (7.0 KB)
- **Upstream Git Size:** `16.97 MB` | **Stars:** `28` | **License:** `MIT`
- **Lean Toolchain:** `n/a` | **Last Pushed:** `2027-01-01T23:08:18Z`
- **Notes:** Auto-discovered via 6-hourly rolling GitHub Lean 4 ecosystem sweep.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo aurora-silicon/vane
python3 scripts/gigalean.py fetch aurora-silicon/vane --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 569 |
| [`linear-representation`](../by-domain/linear-representation.md) | 14 |
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 8 |
| [`combinatorics`](../by-domain/combinatorics.md) | 6 |
| [`information-game-theory`](../by-domain/information-game-theory.md) | 3 |
| [`number-theory`](../by-domain/number-theory.md) | 3 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 2 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tensors-ml-gpu` | `Vane` | 496 |
| `tensors-ml-gpu` | `Test` | 71 |
| `linear-representation` | `Vane` | 11 |
| `computer-science-verification` | `Vane` | 8 |
| `combinatorics` | `Vane` | 6 |
| `linear-representation` | `Test` | 3 |
| `information-game-theory` | `Vane` | 3 |
| `tensors-ml-gpu` | `Root` | 2 |
| `number-theory` | `Vane` | 2 |
| `hardware-circuits-zk` | `Vane` | 2 |
| `number-theory` | `Test` | 1 |

## Sample Module Links (Pinned SHA)

- `combinatorics`: [`Vane/Graph.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Graph.lean)
- `combinatorics`: [`Vane/IR/Graph.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/IR/Graph.lean)
- `combinatorics`: [`Vane/Pool/Tiling.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Pool/Tiling.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/ConcurrentSync/Core.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core/Deadlock.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/ConcurrentSync/Core/Deadlock.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core/Invariants.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/ConcurrentSync/Core/Invariants.lean)
- `hardware-circuits-zk`: [`Vane/IR/Pipeline.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/IR/Pipeline.lean)
- `hardware-circuits-zk`: [`Vane/Proofs/E2E/SimHelpers/LookupConcat.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/E2E/SimHelpers/LookupConcat.lean)
- `information-game-theory`: [`Vane/Backend/ChannelSplit.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Backend/ChannelSplit.lean)
- `information-game-theory`: [`Vane/Proofs/E2E/SimTensorOpsHelpers/ChannelRow.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/E2E/SimTensorOpsHelpers/ChannelRow.lean)
- `information-game-theory`: [`Vane/Proofs/MachineFootprint/VerifyNeChannelReduce.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/MachineFootprint/VerifyNeChannelReduce.lean)
- `linear-representation`: [`Test/Backend/Matrix.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Test/Backend/Matrix.lean)
- `linear-representation`: [`Test/Backend/TensorIR.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Test/Backend/TensorIR.lean)
- `linear-representation`: [`Test/Onnx/TensorOps.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Test/Onnx/TensorOps.lean)
- `number-theory`: [`Test/Backend/Partition.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Test/Backend/Partition.lean)
- `number-theory`: [`Vane/Backend/Partition.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Backend/Partition.lean)
- `number-theory`: [`Vane/Proofs/VerifyTile/Partition.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Vane/Proofs/VerifyTile/Partition.lean)
- `tensors-ml-gpu`: [`Main.lean`](https://github.com/aurora-silicon/vane/blob/591e40ffa853327b1c0971af4a7ea58edf38858b/Main.lean)
