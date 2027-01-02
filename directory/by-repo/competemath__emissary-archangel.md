# competemath/emissary-archangel

- **Upstream URL:** https://github.com/competemath/emissary-archangel
- **Tier:** [`community-discovered`](../by-tier/community-discovered.md) | **Trust:** `community` (`github_search`) | **Proof Assistant:** [`lean4`](../by-assistant/lean4.md)
- **Pinned Commit (`main`):** `7ee5d5e5fdaeedf4454fab47112832aecc3c98d4`
- **Formal Proof Files:** `25,983` (out of `75,040` total files; `truncated: false`)
- **Compressed Shard(s):** `index/repos/competemath__emissary-archangel__part01.jsonl.gz`, `index/repos/competemath__emissary-archangel__part02.jsonl.gz` (313.7 KB)
- **Upstream Git Size:** `3.58 GB` | **Stars:** `1` | **License:** `Apache-2.0`
- **Lean Toolchain:** `leanprover/lean4:v4.34.0-rc2` | **Last Pushed:** `2026-12-31T14:37:40Z`
- **Notes:** Auto-discovered via 6-hourly rolling GitHub Lean 4 ecosystem sweep.

## Agent Commands
```bash
python3 scripts/gigalean.py search "<query>" --repo competemath/emissary-archangel
python3 scripts/gigalean.py fetch competemath/emissary-archangel --dest .cache/checkouts
```

## Auto-Classified Domains
| Domain | Files |
|---|---:|
| [`tactics-meta-infrastructure`](../by-domain/tactics-meta-infrastructure.md) | 25,911 |
| [`formalized-papers-general`](../by-domain/formalized-papers-general.md) | 59 |
| [`algebra`](../by-domain/algebra.md) | 5 |
| [`number-theory`](../by-domain/number-theory.md) | 4 |
| [`algebraic-geometry`](../by-domain/algebraic-geometry.md) | 1 |
| [`langlands-automorphic`](../by-domain/langlands-automorphic.md) | 1 |
| [`linear-representation`](../by-domain/linear-representation.md) | 1 |
| [`optimization-numerical`](../by-domain/optimization-numerical.md) | 1 |

## Top Subareas
| Domain | Subarea | Files |
|---|---|---:|
| `tactics-meta-infrastructure` | `data` | 25,911 |
| `formalized-papers-general` | `scripts` | 54 |
| `formalized-papers-general` | `gate2` | 5 |
| `algebra` | `scripts` | 5 |
| `number-theory` | `scripts` | 4 |
| `linear-representation` | `scripts` | 1 |
| `algebraic-geometry` | `scripts` | 1 |
| `optimization-numerical` | `scripts` | 1 |
| `langlands-automorphic` | `scripts` | 1 |

## Sample Module Links (Pinned SHA)

- `algebra`: [`scripts/bump/ModuleAxioms.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/ModuleAxioms.lean)
- `algebra`: [`scripts/bump/ModuleClashes.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/ModuleClashes.lean)
- `algebra`: [`scripts/bump/ModuleFingerprint.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/ModuleFingerprint.lean)
- `algebraic-geometry`: [`scripts/bump/tests/fixtures/p2m-real/S_AlgebraicGeometry_Scheme_Modules_IsLocallyFreeOfRank_pullback.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/S_AlgebraicGeometry_Scheme_Modules_IsLocallyFreeOfRank_pullback.lean)
- `formalized-papers-general`: [`gate2/Vendor.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/gate2/Vendor.lean)
- `formalized-papers-general`: [`gate2/Vendor/DriverState.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/gate2/Vendor/DriverState.lean)
- `formalized-papers-general`: [`gate2/Vendor/Gate2.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/gate2/Vendor/Gate2.lean)
- `langlands-automorphic`: [`scripts/bump/tests/fixtures/p2m-real/Thm_LanglandsTunnell_CubicInduction_isOpen_congruenceK1.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/Thm_LanglandsTunnell_CubicInduction_isOpen_congruenceK1.lean)
- `linear-representation`: [`scripts/bump/tests/fixtures/p2m-real/S_AlgebraicCurve_IsFrobeniusEndo_restrictAlong_injective.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/S_AlgebraicCurve_IsFrobeniusEndo_restrictAlong_injective.lean)
- `number-theory`: [`scripts/bump/tests/fixtures/p2m-real/S_ModularCurve_UVCrossingModel_chartHom_C.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/S_ModularCurve_UVCrossingModel_chartHom_C.lean)
- `number-theory`: [`scripts/bump/tests/fixtures/p2m-real/S_ModularCurve_legendreJ_one_sub.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/S_ModularCurve_legendreJ_one_sub.lean)
- `number-theory`: [`scripts/bump/tests/fixtures/p2m-real/Thm_ModularCurve_PlaceSpecialization_ProlongationTuple_AnnulusDatumLevel_den_circleDeg_eq_one_and_den_depthMoment_eq_one_of_inertiaStable.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/Thm_ModularCurve_PlaceSpecialization_ProlongationTuple_AnnulusDatumLevel_den_circleDeg_eq_one_and_den_depthMoment_eq_one_of_inertiaStable.lean)
- `optimization-numerical`: [`scripts/bump/tests/fixtures/p2m-real/Thm_CuspForm_exists_isNewform_descent.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/scripts/bump/tests/fixtures/p2m-real/Thm_CuspForm_exists_isNewform_descent.lean)
- `tactics-meta-infrastructure`: [`data/exports/abel-formalization/AbelFormalization.RankOneLexicographicWindowCompatibility.expanded.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/data/exports/abel-formalization/AbelFormalization.RankOneLexicographicWindowCompatibility.expanded.lean)
- `tactics-meta-infrastructure`: [`data/exports/acl-geom/AclGeom.Correspondence.LocusComponentField.expanded.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/data/exports/acl-geom/AclGeom.Correspondence.LocusComponentField.expanded.lean)
- `tactics-meta-infrastructure`: [`data/exports/acl-geom/AclGeom.Correspondence.LocusEndDominance.expanded.lean`](https://github.com/competemath/emissary-archangel/blob/7ee5d5e5fdaeedf4454fab47112832aecc3c98d4/data/exports/acl-geom/AclGeom.Correspondence.LocusEndDominance.expanded.lean)
