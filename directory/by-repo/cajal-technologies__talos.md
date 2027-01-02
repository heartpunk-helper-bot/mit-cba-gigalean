# cajal-technologies/talos

- **Upstream URL:** https://github.com/cajal-technologies/talos
- **Tier:** [`community-discovered`](../by-tier/community-discovered.md) | **Trust:** `community` (`github_search`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `8c960320a884695df55f43ab49fb9c2126d4a190`
- **Formal Proof Files:** `645` (out of `896` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/cajal-technologies__talos.jsonl.gz` (7.0 KB)
- **Upstream Git Size:** `12.34 MB` | **Stars:** `208` | **License:** `AGPL-3.0`
- **Lean Toolchain:** `leanprover/lean4:v4.36.0` | **Last Pushed:** `2026-12-30T21:53:01Z`
- **Notes:** Auto-discovered via 6-hourly rolling GitHub Lean 4 ecosystem sweep.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo cajal-technologies/talos
python3 scripts/gigalean.py fetch cajal-technologies/talos --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tactics-meta-infrastructure`](../by-domain/tactics-meta-infrastructure.md) | 428 |
| [`computer-science-verification`](../by-domain/computer-science-verification.md) | 160 |
| [`logic-foundations`](../by-domain/logic-foundations.md) | 30 |
| [`formalized-papers-general`](../by-domain/formalized-papers-general.md) | 22 |
| [`probability-statistics`](../by-domain/probability-statistics.md) | 3 |
| [`algebra`](../by-domain/algebra.md) | 1 |
| [`theoretical-physics-quantum-gravity`](../by-domain/theoretical-physics-quantum-gravity.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tactics-meta-infrastructure` | `programs` | 428 |
| `computer-science-verification` | `interpreter` | 82 |
| `computer-science-verification` | `codelib` | 52 |
| `logic-foundations` | `codelib` | 30 |
| `computer-science-verification` | `verifier` | 24 |
| `formalized-papers-general` | `codelib` | 22 |
| `probability-statistics` | `interpreter` | 3 |
| `computer-science-verification` | `scripts` | 2 |
| `theoretical-physics-quantum-gravity` | `interpreter` | 1 |
| `algebra` | `verifier` | 1 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`verifier/template/module/Spec.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/verifier/template/module/Spec.lean)
- `computer-science-verification`: [`codelib/CodeLib.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib.lean)
- `computer-science-verification`: [`codelib/CodeLib/Attrs.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/Attrs.lean)
- `computer-science-verification`: [`codelib/CodeLib/Basic.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/Basic.lean)
- `formalized-papers-general`: [`codelib/CodeLib/Examples/Gcd.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/Examples/Gcd.lean)
- `formalized-papers-general`: [`codelib/CodeLib/Examples/GcdCost.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/Examples/GcdCost.lean)
- `formalized-papers-general`: [`codelib/CodeLib/Examples/MemCopyLoop.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/Examples/MemCopyLoop.lean)
- `logic-foundations`: [`codelib/CodeLib/SepLogic/ByteSlice.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/SepLogic/ByteSlice.lean)
- `logic-foundations`: [`codelib/CodeLib/SepLogic/ByteSliceCopy.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/SepLogic/ByteSliceCopy.lean)
- `logic-foundations`: [`codelib/CodeLib/SepLogic/CounterHostExample.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/codelib/CodeLib/SepLogic/CounterHostExample.lean)
- `probability-statistics`: [`interpreter/Interpreter/Wasm/Examples/Random.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/interpreter/Interpreter/Wasm/Examples/Random.lean)
- `probability-statistics`: [`interpreter/Interpreter/Wasm/Host/Random.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/interpreter/Interpreter/Wasm/Host/Random.lean)
- `probability-statistics`: [`interpreter/Interpreter/Wasm/Host/Random/Probability.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/interpreter/Interpreter/Wasm/Host/Random/Probability.lean)
- `tactics-meta-infrastructure`: [`programs/lean/HexDecodeStdio.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/programs/lean/HexDecodeStdio.lean)
- `tactics-meta-infrastructure`: [`programs/lean/HexDecodeStdio/Allocator.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/programs/lean/HexDecodeStdio/Allocator.lean)
- `tactics-meta-infrastructure`: [`programs/lean/HexDecodeStdio/AllocatorOperational.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/programs/lean/HexDecodeStdio/AllocatorOperational.lean)
- `theoretical-physics-quantum-gravity`: [`interpreter/Interpreter/Wasm/Examples/RefIsNull.lean`](https://github.com/cajal-technologies/talos/blob/8c960320a884695df55f43ab49fb9c2126d4a190/interpreter/Interpreter/Wasm/Examples/RefIsNull.lean)
