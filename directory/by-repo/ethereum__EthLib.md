# ethereum/EthLib

- **Upstream URL:** https://github.com/ethereum/EthLib
- **Tier:** [`systems-hardware-physics`](../by-tier/systems-hardware-physics.md) | **Trust:** `curated` (`curated`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`master`):** `aaf808a9ccb340a6f73abac07c59988d60034d0a`
- **Formal Proof Files:** `2,804` (out of `40,367` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/ethereum__EthLib.jsonl.gz` (30.4 KB)
- **Upstream Git Size:** `260.56 MB` | **Stars:** `152` | **License:** `CC0-1.0`
- **Lean Toolchain:** `leanprover/lean4:v4.37.0` | **Last Pushed:** `2026-12-29T12:00:32Z`
- **Notes:** Formally verified Ethereum protocol primitives written in Lean 4.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo ethereum/EthLib
python3 scripts/gigalean.py fetch ethereum/EthLib --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 1,469 |
| [`hardware-circuits-zk`](../by-domain/hardware-circuits-zk.md) | 1,232 |
| [`logic-foundations`](../by-domain/logic-foundations.md) | 61 |
| [`probability-statistics`](../by-domain/probability-statistics.md) | 23 |
| [`algebra`](../by-domain/algebra.md) | 10 |
| [`measure-dynamics`](../by-domain/measure-dynamics.md) | 3 |
| [`number-theory`](../by-domain/number-theory.md) | 3 |
| [`combinatorics`](../by-domain/combinatorics.md) | 1 |
| [`optimization-numerical`](../by-domain/optimization-numerical.md) | 1 |
| [`tensors-ml-gpu`](../by-domain/tensors-ml-gpu.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `computer-science-verification` | `EthLib` | 1,469 |
| `hardware-circuits-zk` | `EthLib` | 1,187 |
| `logic-foundations` | `EthLib` | 61 |
| `hardware-circuits-zk` | `scripts` | 41 |
| `probability-statistics` | `EthLib` | 23 |
| `algebra` | `EthLib` | 7 |
| `number-theory` | `EthLib` | 3 |
| `measure-dynamics` | `EthLib` | 3 |
| `algebra` | `scripts` | 3 |
| `hardware-circuits-zk` | `Root` | 2 |
| `combinatorics` | `EthLib` | 1 |
| `optimization-numerical` | `EthLib` | 1 |
| `hardware-circuits-zk` | `site` | 1 |
| `hardware-circuits-zk` | `tests` | 1 |
| `tensors-ml-gpu` | `tests` | 1 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`EthLib/Execution/Proofs/Blocks/SystemCall/BeaconRootsRing.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Blocks/SystemCall/BeaconRootsRing.lean)
- `algebra`: [`EthLib/Execution/Proofs/Blocks/SystemCall/HistoryRing.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Blocks/SystemCall/HistoryRing.lean)
- `algebra`: [`EthLib/Execution/Proofs/Evm/Precompiles/AltBn128/Group.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Precompiles/AltBn128/Group.lean)
- `combinatorics`: [`EthLib/Consensus/Proofs/ShufflePermutation.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Consensus/Proofs/ShufflePermutation.lean)
- `computer-science-verification`: [`EthLib/Base/ByHash.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Base/ByHash.lean)
- `computer-science-verification`: [`EthLib/Base/Proofs/ByHash.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Base/Proofs/ByHash.lean)
- `computer-science-verification`: [`EthLib/Consensus.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Consensus.lean)
- `hardware-circuits-zk`: [`EthLib.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib.lean)
- `hardware-circuits-zk`: [`EthLib/Base.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Base.lean)
- `hardware-circuits-zk`: [`EthLib/Base/Address.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Base/Address.lean)
- `logic-foundations`: [`EthLib/Execution/Proofs/Evm/Logic.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Logic.lean)
- `logic-foundations`: [`EthLib/Execution/Proofs/Evm/Logic/Accounts.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Logic/Accounts.lean)
- `logic-foundations`: [`EthLib/Execution/Proofs/Evm/Logic/Branch.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Logic/Branch.lean)
- `measure-dynamics`: [`EthLib/Execution/Evm/Instructions/ControlFlow.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Evm/Instructions/ControlFlow.lean)
- `measure-dynamics`: [`EthLib/Execution/Evm/Measure.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Evm/Measure.lean)
- `measure-dynamics`: [`EthLib/Execution/Proofs/Evm/Instructions/ControlFlow.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Instructions/ControlFlow.lean)
- `number-theory`: [`EthLib/Execution/Evm/Instructions/Arithmetic.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Evm/Instructions/Arithmetic.lean)
- `number-theory`: [`EthLib/Execution/Proofs/Evm/Instructions/Arithmetic.lean`](https://github.com/ethereum/EthLib/blob/aaf808a9ccb340a6f73abac07c59988d60034d0a/EthLib/Execution/Proofs/Evm/Instructions/Arithmetic.lean)
