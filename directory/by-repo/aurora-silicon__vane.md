# aurora-silicon/vane

- **Upstream URL:** https://github.com/aurora-silicon/vane
- **Tier:** [`community-discovered`](../by-tier/community-discovered.md) | **Trust:** `community` (`github_search`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638`
- **Formal Proof Files:** `542` (out of `641` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/aurora-silicon__vane.jsonl.gz` (6.2 KB)
- **Upstream Git Size:** `12.93 MB` | **Stars:** `21` | **License:** `MIT`
- **Lean Toolchain:** `n/a` | **Last Pushed:** `2026-12-29T23:47:35Z`
- **Notes:** Auto-discovered via 6-hourly rolling GitHub Lean 4 ecosystem sweep.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo aurora-silicon/vane
python3 scripts/gigalean.py fetch aurora-silicon/vane --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 508 |
| [`linear-representation`](../by-domain/linear-representation.md) | 14 |
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 7 |
| [`combinatorics`](../by-domain/combinatorics.md) | 5 |
| [`information-game-theory`](../by-domain/information-game-theory.md) | 3 |
| [`number-theory`](../by-domain/number-theory.md) | 3 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 2 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tensors-ml-gpu` | `Vane` | 442 |
| `tensors-ml-gpu` | `Test` | 64 |
| `linear-representation` | `Vane` | 11 |
| `computer-science-verification` | `Vane` | 7 |
| `combinatorics` | `Vane` | 5 |
| `linear-representation` | `Test` | 3 |
| `information-game-theory` | `Vane` | 3 |
| `tensors-ml-gpu` | `Root` | 2 |
| `number-theory` | `Vane` | 2 |
| `hardware-circuits-zk` | `Vane` | 2 |
| `number-theory` | `Test` | 1 |

## Sample Module Links (Pinned SHA)

- `combinatorics`: [`Vane/Graph.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Graph.lean)
- `combinatorics`: [`Vane/IR/Graph.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/IR/Graph.lean)
- `combinatorics`: [`Vane/Proofs/TilingBridge.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/TilingBridge.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/ConcurrentSync/Core.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core/Deadlock.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/ConcurrentSync/Core/Deadlock.lean)
- `computer-science-verification`: [`Vane/Proofs/ConcurrentSync/Core/Invariants.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/ConcurrentSync/Core/Invariants.lean)
- `hardware-circuits-zk`: [`Vane/IR/Pipeline.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/IR/Pipeline.lean)
- `hardware-circuits-zk`: [`Vane/Proofs/E2E/SimHelpers/LookupConcat.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/E2E/SimHelpers/LookupConcat.lean)
- `information-game-theory`: [`Vane/Backend/ChannelSplit.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Backend/ChannelSplit.lean)
- `information-game-theory`: [`Vane/Proofs/E2E/SimTensorOpsHelpers/ChannelRow.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/E2E/SimTensorOpsHelpers/ChannelRow.lean)
- `information-game-theory`: [`Vane/Proofs/MachineFootprint/VerifyNeChannelReduce.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/MachineFootprint/VerifyNeChannelReduce.lean)
- `linear-representation`: [`Test/Matrix.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Test/Matrix.lean)
- `linear-representation`: [`Test/OnnxTensorOps.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Test/OnnxTensorOps.lean)
- `linear-representation`: [`Test/TensorIR.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Test/TensorIR.lean)
- `number-theory`: [`Test/Partition.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Test/Partition.lean)
- `number-theory`: [`Vane/Backend/Partition.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Backend/Partition.lean)
- `number-theory`: [`Vane/Proofs/VerifyTile/Partition.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Vane/Proofs/VerifyTile/Partition.lean)
- `tensors-ml-gpu`: [`Main.lean`](https://github.com/aurora-silicon/vane/blob/37e7cf4fb2c13c84e09c4e83b116c1bdaf71b638/Main.lean)
