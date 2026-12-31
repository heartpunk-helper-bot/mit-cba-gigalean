"""Deterministic Statement–Specification Alignment & Contract Auditor for Lean 4.

Kernel verification establishes derivability of a formal statement from its stated
assumptions; the English reader helps a human read what was formalized, but does
not check whether the formal statement agrees with an informal theorem or program.

This module bridges that gap with machine-checkable semantic alignment diagnostics:
1. Extracts the explicit formal contract (binders, domains, hypotheses, conclusion,
   and opaque/unexpanded custom definitions retained verbatim by the English reader).
2. Runs deterministic detectors for common formal-vs-informal specification traps:
   - Truncated ``Nat`` subtraction (``a - b`` on ``Nat``/``ℕ`` without ``b ≤ a`` guard)
   - Totalized division by zero (``x / y`` without ``y ≠ 0`` / ``0 < y`` guard)
   - Vacuous or contradictory preconditions (``n < 0`` on ``Nat``, ``False``, ``0 = 1``,
     contradicting equalities/inequalities)
   - Trivial/tautological conclusions (``True``, syntactic ``x = x``, ``P → P``)
   - Unused bound variables or disconnected named hypotheses
   - Assumed / unproved escape hatches (``axiom``, ``megatheorem``, ``opaque``,
     ``sorry``, ``admit``, ``native_decide``, ``unsafe``, ``implemented_by``, ``extern``)
   - Opaque predicate / custom-definition exposure (which symbols the kernel only
     proves *relative to*, requiring human/program-model inspection)
3. Performs an optional deterministic cross-check against an ``informal_statement``
   (positivity/nonzero guards, numeric domain mismatches, uniqueness ``∃!``,
   quantifier polarity, primality/finiteness/continuity cues).
4. Optionally pairs with ``turbo-lean spec-card`` (positive/negative executable
   witnesses and droppable-hypothesis checks) and ``turbo-lean falsify``.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .lean_to_english import translate_lean

_NAT_TYPES = frozenset({"Nat", "ℕ"})
_DIV_TYPES = frozenset({"Nat", "ℕ", "Int", "ℤ", "Rat", "ℚ", "Real", "ℝ", "Complex", "ℂ"})
_INT_REAL_TYPES = frozenset({"Int", "ℤ", "Rat", "ℚ", "Real", "ℝ", "Complex", "ℂ"})
_STD_REL_TOKENS = frozenset(
    {
        "Nat", "ℕ", "Int", "ℤ", "Rat", "ℚ", "Real", "ℝ", "Complex", "ℂ",
        "Prop", "Type", "Sort", "Bool", "String", "Unit", "List", "Array",
        "Option", "Fin", "True", "False", "And", "Or", "Not", "Eq", "Iff",
        "forall", "exists", "fun", "let", "in", "if", "then", "else", "match",
        "with", "by", "have", "show", "where", "theorem", "lemma", "def",
        "abbrev", "example", "axiom", "megatheorem",
    }
)

_IDENT_TOKEN_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_']*\b")
_QUALIFIED_IDENT_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_']*)+\b")
_GUILLEMET_RE = re.compile(r"‹([^›]+)›")
_UNPROVED_RE = re.compile(
    r"\b(sorry|admit|native_decide|unsafe|implemented_by|extern|opaque)\b"
)
_BIN_SUB_RE = re.compile(r"(?<![<>=!:/\-])\s-\s(?!>)")
_BIN_DIV_RE = re.compile(r"(?<!/)\s(?:/|÷)\s(?!/)")
_NONZERO_GUARD_RE = re.compile(
    r"(?:≠\s*0|!=\s*0|0\s*≠|0\s*!=|>\s*0|0\s*<|≥\s*1|>=\s*1|1\s*≤|1\s*<=|\bNeZero\b|\bPos\b|\bNat\.Prime\b)"
)
_ORDER_GUARD_RE = re.compile(r"(?:≤|<=|≥|>=|<|>)")

VERIFICATION_SCOPE_NOTE = (
    "Kernel verification establishes derivability of the formal Lean statement from its "
    "stated assumptions and imported definitions. Deterministic statement-alignment auditing "
    "(plus optional turbo-lean spec-card / falsify witnesses) flags common formal-vs-informal "
    "discrepancies, vacuous hypotheses, and unexpanded definitions, but does not prove "
    "equivalence to an informal theorem or external program semantics."
)


def _strip_proof_body(source: str) -> tuple[str, str]:
    """Split declaration header+statement from trailing `:= <proof>` (outside brackets)."""
    depth = 0
    in_str = False
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch in "([{⟨⦃":
            depth += 1
        elif ch in ")]}⟩⦄":
            depth = max(0, depth - 1)
        elif depth == 0 and source.startswith(":=", i):
            return source[:i].strip(), source[i + 2 :].strip()
        i += 1
    return source.strip(), ""


def _extract_contract_parts(
    source: str,
    translation: dict[str, Any],
) -> dict[str, Any]:
    """Build structured contract (variables by domain, hypotheses, conclusion, opaque symbols)."""
    binders = translation.get("binders") or []
    var_domains: dict[str, str] = {}
    hypotheses: list[dict[str, str]] = []
    instance_binders: list[str] = []

    rel_markers = ("=", "≠", "!=", "<", ">", "≤", "<=", "≥", ">=", "↔", "<->", "∧", "/\\", "∨", "\\/", "∈", "∣", "False", "True", "Nat.Prime")
    for b in binders:
        bkind = str(b.get("kind") or "explicit")
        btype = str(b.get("type") or "").strip()
        bnames = [str(x) for x in (b.get("names") or []) if str(x).strip()]
        if bkind == "instance":
            instance_binders.append(btype)
            continue
        is_prop_hyp = False
        if btype and not re.match(r"^(?:Type|Sort|Prop)\b", btype):
            if any(m in btype for m in rel_markers) or (
                len(bnames) == 1 and re.match(r"^h(?:[0-9_A-Za-z']*)$", bnames[0]) and btype not in _DIV_TYPES
            ):
                is_prop_hyp = True
        if is_prop_hyp:
            for nm in bnames or ["_"]:
                hypotheses.append({"name": nm, "text": btype})
        else:
            for nm in bnames:
                var_domains[nm] = btype or "inferred"

    formal_prop = str(translation.get("formal") or "").strip()

    # Also capture leading `∀ (x : T),` and `P → Q` chains from formal proposition.
    working = formal_prop
    while True:
        m_forall = re.match(r"^(?:∀|forall)\s+([^,]+),(.+)$", working, re.DOTALL)
        if not m_forall:
            break
        bseg = m_forall.group(1).strip()
        working = m_forall.group(2).strip()
        for grp in re.findall(r"\(([^()]+)\)", bseg) or [bseg]:
            if ":" in grp:
                lhs, rhs = grp.split(":", 1)
                ty = rhs.strip()
                for nm in lhs.strip().split():
                    if _IDENT_TOKEN_RE.fullmatch(nm):
                        var_domains.setdefault(nm, ty)

    # Split top-level `→` implications in conclusion to expose un-named preconditions too.
    inline_hyps: list[str] = []
    conclusion = working
    while True:
        depth = 0
        split_at = -1
        op_len = 0
        for idx, ch in enumerate(conclusion):
            if ch in "([{⟨⦃":
                depth += 1
            elif ch in ")]}⟩⦄":
                depth = max(0, depth - 1)
            elif depth == 0:
                if conclusion.startswith("→", idx):
                    split_at, op_len = idx, 1
                    break
                if conclusion.startswith("->", idx):
                    split_at, op_len = idx, 2
                    break
        if split_at == -1:
            break
        prem = conclusion[:split_at].strip()
        rest = conclusion[split_at + op_len :].strip()
        if prem and rest:
            inline_hyps.append(prem)
            conclusion = rest
        else:
            break

    for idx, ih in enumerate(inline_hyps, 1):
        hypotheses.append({"name": f"H_imp_{idx}", "text": ih})

    # Identify opaque/unexpanded symbols kept in ‹...› by the English reader or custom qualified names.
    english = str(translation.get("english") or "")
    guillemets = sorted({g.strip() for g in _GUILLEMET_RE.findall(english) if g.strip()})
    bound_vars = set(var_domains.keys()) | {h["name"] for h in hypotheses}
    opaque_symbols: list[str] = []
    seen_op: set[str] = set()
    for q in _QUALIFIED_IDENT_RE.findall(formal_prop + " " + " ".join(h["text"] for h in hypotheses)):
        if q not in seen_op:
            seen_op.add(q)
            opaque_symbols.append(q)
    for g in guillemets:
        # Flag non-trivial custom predicates/apps inside ‹...› that aren't simple numbers/variables/arithmetic
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g):
            continue
        if g in bound_vars:
            continue
        if re.fullmatch(r"[A-Za-z0-9_'()\s+\-*/^.,]+", g) and not re.search(r"[A-Za-z_][A-Za-z0-9_']*\s+[A-Za-z0-9_(]", g):
            continue
        if g not in seen_op:
            seen_op.add(g)
            opaque_symbols.append(g)

    return {
        "name": str(translation.get("name") or ""),
        "kind": str(translation.get("kind") or "proposition"),
        "variables": [{"name": k, "type": v} for k, v in var_domains.items()],
        "var_domains": var_domains,
        "instance_binders": instance_binders,
        "hypotheses": hypotheses,
        "conclusion": conclusion,
        "formal_statement": formal_prop,
        "opaque_symbols": opaque_symbols[:30],
    }


def _detect_vacuous_hypotheses(
    hypotheses: list[dict[str, str]],
    var_domains: dict[str, str],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    nat_vars = {v for v, t in var_domains.items() if t in _NAT_TYPES}
    eq_facts: dict[str, set[str]] = {}
    neq_facts: dict[str, set[str]] = {}
    lt_pairs: set[tuple[str, str]] = set()
    le_pairs: set[tuple[str, str]] = set()

    for h in hypotheses:
        txt = h["text"].strip().strip("()")
        if txt == "False" or re.fullmatch(r"¬\s*True", txt):
            findings.append(
                {
                    "code": "vacuous_hypothesis",
                    "severity": "high",
                    "hypothesis": h["name"],
                    "message": f"Hypothesis `{h['name']} : {txt}` is identically False (vacuously implies any conclusion).",
                }
            )
            continue
        # Numeric contradiction: 0 = 1, 1 = 0, etc.
        m_num_eq = re.fullmatch(r"(\d+)\s*=\s*(\d+)", txt)
        if m_num_eq and m_num_eq.group(1) != m_num_eq.group(2):
            findings.append(
                {
                    "code": "vacuous_hypothesis",
                    "severity": "high",
                    "hypothesis": h["name"],
                    "message": f"Hypothesis `{h['name']} : {txt}` equates distinct numerals (vacuous).",
                }
            )
            continue
        # Nat < 0 or 0 > Nat
        m_lt0 = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_']*)\s*<\s*0", txt)
        m_0gt = re.fullmatch(r"0\s*>\s*([A-Za-z_][A-Za-z0-9_']*)", txt)
        cand_var = m_lt0.group(1) if m_lt0 else (m_0gt.group(1) if m_0gt else None)
        if cand_var and cand_var in nat_vars:
            findings.append(
                {
                    "code": "vacuous_hypothesis",
                    "severity": "high",
                    "hypothesis": h["name"],
                    "message": f"Hypothesis `{h['name']} : {txt}` is impossible for `{cand_var} : {var_domains[cand_var]}` (natural numbers are ≥ 0).",
                }
            )
            continue

        # Track direct pairwise contradictions across hypotheses
        m_eq = re.fullmatch(r"([A-Za-z0-9_']+)\s*=\s*([A-Za-z0-9_']+)", txt)
        if m_eq:
            a, b = m_eq.group(1), m_eq.group(2)
            eq_facts.setdefault(a, set()).add(b)
            eq_facts.setdefault(b, set()).add(a)
        m_neq = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≠|!=)\s*([A-Za-z0-9_']+)", txt)
        if m_neq:
            a, b = m_neq.group(1), m_neq.group(2)
            if a == b:
                findings.append(
                    {
                        "code": "vacuous_hypothesis",
                        "severity": "high",
                        "hypothesis": h["name"],
                        "message": f"Hypothesis `{h['name']} : {txt}` is irreflexively contradictory.",
                    }
                )
            neq_facts.setdefault(a, set()).add(b)
            neq_facts.setdefault(b, set()).add(a)
        m_lt = re.fullmatch(r"([A-Za-z0-9_']+)\s*<\s*([A-Za-z0-9_']+)", txt)
        if m_lt:
            a, b = m_lt.group(1), m_lt.group(2)
            if a == b:
                findings.append(
                    {
                        "code": "vacuous_hypothesis",
                        "severity": "high",
                        "hypothesis": h["name"],
                        "message": f"Hypothesis `{h['name']} : {txt}` asserts `{a} < {a}` (impossible).",
                    }
                )
            lt_pairs.add((a, b))
        m_le = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≤|<=)\s*([A-Za-z0-9_']+)", txt)
        if m_le:
            le_pairs.add((m_le.group(1), m_le.group(2)))
        m_gt = re.fullmatch(r"([A-Za-z0-9_']+)\s*>\s*([A-Za-z0-9_']+)", txt)
        if m_gt:
            lt_pairs.add((m_gt.group(2), m_gt.group(1)))
        m_ge = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≥|>=)\s*([A-Za-z0-9_']+)", txt)
        if m_ge:
            le_pairs.add((m_ge.group(2), m_ge.group(1)))

    for a, bs in eq_facts.items():
        for b in bs:
            if a < b and b in neq_facts.get(a, set()):
                findings.append(
                    {
                        "code": "vacuous_hypothesis",
                        "severity": "high",
                        "message": f"Hypotheses jointly assert both `{a} = {b}` and `{a} ≠ {b}` (contradictory assumptions).",
                    }
                )
    for a, b in sorted(lt_pairs):
        if (b, a) in lt_pairs or (b, a) in le_pairs:
            findings.append(
                {
                    "code": "vacuous_hypothesis",
                    "severity": "high",
                    "message": f"Hypotheses jointly assert `{a} < {b}` and `{b} ≤ {a}` (contradictory order constraints).",
                }
            )
    return findings


def _check_informal_alignment(
    contract: dict[str, Any],
    informal_statement: str,
) -> dict[str, Any]:
    """Deterministically cross-check informal specification cues against the formal Lean contract."""
    inf = " ".join((informal_statement or "").split())
    inf_l = inf.lower()
    if not inf_l:
        return {"provided": False, "checks": [], "mismatches": []}

    var_domains: dict[str, str] = contract.get("var_domains") or {}
    domains_set = set(var_domains.values())
    all_formal_text = " ".join(
        [str(contract.get("formal_statement") or "")]
        + [h["text"] for h in (contract.get("hypotheses") or [])]
        + list(contract.get("instance_binders") or [])
    )
    all_hyps_text = " ".join(h["text"] for h in (contract.get("hypotheses") or []))
    checks: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []

    def _record(check_id: str, passed: bool, detail: str, severity: str = "medium") -> None:
        item = {"check": check_id, "aligned": passed, "severity": "info" if passed else severity, "detail": detail}
        checks.append(item)
        if not passed:
            mismatches.append(item)

    # 1. Positivity / nonzero guard check
    if re.search(r"\b(?:strictly positive|positive|nonzero|non-zero|non zero)\b|>\s*0|≠\s*0|!=\s*0", inf_l):
        has_guard = bool(_NONZERO_GUARD_RE.search(all_formal_text))
        _record(
            "positivity_or_nonzero_guard",
            has_guard,
            "Informal statement specifies a positive/nonzero constraint; formal statement includes a matching guard."
            if has_guard
            else "Informal statement mentions positive/nonzero constraints, but no `> 0`, `0 <`, `≠ 0`, `Pos`, or `NeZero` guard was found in the formal statement.",
            severity="high",
        )

    # 2. Numeric domain mismatch (informal says real/integer/rational/complex, formal only uses Nat)
    if re.search(
        r"\b(?:real numbers?|reals|integers?|rational numbers?|rationals|complex numbers?|(?:real|integer|rational|complex)\s+[A-Za-z_])\b|[ℤℚℝℂ]",
        inf,
        re.IGNORECASE,
    ):
        has_signed_or_field = bool(domains_set & _INT_REAL_TYPES) or bool(
            re.search(r"\b(?:Int|Rat|Real|Complex)\b|[ℤℚℝℂ]", all_formal_text)
        )
        only_nat = bool(domains_set) and domains_set.issubset(_NAT_TYPES)
        _record(
            "numeric_domain_alignment",
            has_signed_or_field and not only_nat,
            "Formal statement uses signed/field numeric types matching the informal domain."
            if (has_signed_or_field and not only_nat)
            else "Informal statement refers to integers/reals/rationals/complex numbers, but the formal statement only binds `Nat` (truncated subtraction & non-negative domain risk).",
            severity="high",
        )

    # 3. Uniqueness check
    if re.search(r"\b(?:unique|uniquely|at most one|exactly one)\b", inf_l):
        has_unique = bool(re.search(r"∃!|\bExistsUnique\b|\bUnique\b", all_formal_text))
        _record(
            "uniqueness_quantifier",
            has_unique,
            "Formal statement encodes uniqueness (`∃!` / `ExistsUnique`)."
            if has_unique
            else "Informal statement claims uniqueness, but the formal statement does not use `∃!` or `ExistsUnique` (verify uniqueness isn't silently dropped).",
            severity="medium",
        )

    # 4. Existential witness check
    if re.search(r"\b(?:there exists|exists some|there is a|infinitely many)\b", inf_l):
        has_ex = bool(re.search(r"∃|\bexists\b|\bInfinite\b|\bSet\.Infinite\b", all_formal_text))
        _record(
            "existential_alignment",
            has_ex,
            "Formal statement includes an existential/infinitude assertion."
            if has_ex
            else "Informal statement makes an existential/infinitude claim, but no `∃` or `Infinite` appears in the formal statement.",
            severity="medium",
        )

    # 5. Primality cue check
    if re.search(r"\bprimes?\b", inf_l):
        has_prime = bool(re.search(r"\bPrime\b|\bNat\.Prime\b", all_formal_text))
        _record(
            "primality_predicate",
            has_prime,
            "Formal statement references a primality predicate."
            if has_prime
            else "Informal statement mentions primes, but no `Prime` / `Nat.Prime` predicate appears in the formal statement.",
            severity="medium",
        )

    # 6. Conservation / equality cue
    if re.search(r"\b(?:conserves?|equal(?:s)?|invariant|identity)\b", inf_l):
        has_eq = "=" in all_formal_text or "↔" in all_formal_text
        _record(
            "equality_or_conservation_relation",
            has_eq,
            "Formal statement contains an equality/equivalence relation."
            if has_eq
            else "Informal statement mentions equality/conservation, but no `=` or `↔` appears in the formal statement.",
            severity="low",
        )

    # 7. Bound / inequality cue
    if re.search(r"\b(?:at least|at most|bounded|greater than|less than|strictly|upper bound|lower bound)\b|[≤≥<>]", inf_l):
        has_ord = bool(_ORDER_GUARD_RE.search(all_formal_text))
        _record(
            "order_relation_alignment",
            has_ord,
            "Formal statement contains an order relation (`<`, `≤`, `>`, `≥`)."
            if has_ord
            else "Informal statement describes an inequality/bound, but no order relation appears in the formal statement.",
            severity="medium",
        )

    # 8. Strict vs non-strict inequality hint when informal says "strictly"
    if re.search(r"\bstrictly\s+(?:greater|less|positive|increasing|decreasing)\b", inf_l):
        has_strict = bool(re.search(r"(?<![<>=!])(?:<|>)(?![=])", all_formal_text))
        _record(
            "strict_inequality_alignment",
            has_strict,
            "Formal statement uses a strict inequality (`<` or `>`)."
            if has_strict
            else "Informal statement says 'strictly', but only non-strict inequalities (`≤`/`≥`) or equalities were found in the formal statement.",
            severity="medium",
        )

    # 9. Extra formal assumptions warning if informal mentions no assumptions
    if not re.search(r"\b(?:if|assuming|assume|provided|whenever|given|suppose|when|for\s+any|with)\b", inf_l):
        if all_hyps_text.strip():
            checks.append(
                {
                    "check": "extra_formal_hypotheses",
                    "aligned": True,
                    "severity": "info",
                    "detail": f"Formal statement adds {len(contract.get('hypotheses') or [])} explicit hypothesis/hypotheses; confirm none narrow the intended theorem.",
                }
            )

    return {
        "provided": True,
        "informal_statement": inf,
        "checks_run": len(checks),
        "mismatch_count": len(mismatches),
        "aligned": len(mismatches) == 0,
        "checks": checks,
        "mismatches": mismatches,
    }


def _run_turbo_lean_spec_card(
    source: str,
    *,
    timeout_s: float = 15.0,
) -> dict[str, Any] | None:
    """Invoke `turbo-lean spec-card --json` when turbo-lean is installed on the host."""
    try:
        from .t0_verifier import _build_env, _parse_json, find_turbo_lean_binary
    except Exception:
        return None
    binary = find_turbo_lean_binary()
    if not binary:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="gl_speccard_") as td:
            src_path = Path(td) / "SpecAudit.lean"
            body = source if source.endswith("\n") else source + "\n"
            src_path.write_text(body, encoding="utf-8")
            proc = subprocess.run(
                [binary, "--no-telemetry", "spec-card", "--json", str(src_path)],
                cwd=td,
                env=_build_env(),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            parsed = _parse_json(proc.stdout, proc.stderr)
            if parsed:
                parsed["available"] = True
                return parsed
            return {"available": True, "ok": proc.returncode == 0, "error": (proc.stderr or proc.stdout).strip()[:400]}
    except Exception as exc:
        return {"available": True, "ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _run_turbo_lean_falsify(
    source: str,
    *,
    budget_ms: int = 2500,
    timeout_s: float = 15.0,
) -> dict[str, Any] | None:
    """Invoke `turbo-lean falsify --json` to search for a kernel-certified counterexample."""
    try:
        from .t0_verifier import DEFAULT_LEAN_TOOLCHAIN, _build_env, _materialize_project, _parse_json, find_turbo_lean_binary
    except Exception:
        return None
    binary = find_turbo_lean_binary()
    if not binary:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="gl_falsify_") as td:
            proj = Path(td) / "proj"
            src_path = _materialize_project(proj, source, toolchain=DEFAULT_LEAN_TOOLCHAIN)
            proc = subprocess.run(
                [binary, "--no-telemetry", "falsify", "--json", "--budget-ms", str(max(250, int(budget_ms))), str(src_path)],
                cwd=str(proj),
                env=_build_env(),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            parsed = _parse_json(proc.stdout, proc.stderr)
            if parsed:
                parsed["available"] = True
                return parsed
            return {"available": True, "verdict": "unknown", "error": (proc.stderr or proc.stdout).strip()[:400]}
    except Exception as exc:
        return {"available": True, "verdict": "error", "error": f"{type(exc).__name__}: {exc}"}


def audit_statement_alignment(
    source: str,
    *,
    informal_statement: str | None = None,
    register: str = "est",
    mode: str = "declaration",
    run_turbo_lean: bool = False,
    run_falsify: bool = False,
    falsify_budget_ms: int = 2500,
) -> dict[str, Any]:
    """Audit a Lean 4 statement for formal-vs-informal alignment traps and contract hygiene.

    Combines deterministic static contract extraction, the English reader, semantic
    footgun detectors (Nat truncated subtraction, totalized division, vacuous hypotheses,
    trivial conclusions, unused binders, opaque predicates), informal-vs-formal
    cross-checking, and optional ``turbo-lean spec-card`` / ``falsify`` witnesses.
    """
    t0 = time.perf_counter()
    raw = str(source or "").strip()
    if not raw:
        return {
            "ok": False,
            "error": "Empty Lean source.",
            "alignment_status": "error",
            "findings": [],
            "verification_scope": VERIFICATION_SCOPE_NOTE,
        }

    tr = translate_lean(raw, register=register, mode=mode)
    # If caller passed a bare proposition in declaration mode, gracefully retry in proposition mode.
    if not tr.get("ok") and mode == "declaration":
        tr_prop = translate_lean(raw, register=register, mode="proposition")
        if tr_prop.get("ok"):
            tr = tr_prop

    header_part, proof_part = _strip_proof_body(raw)
    contract = _extract_contract_parts(raw, tr) if tr.get("ok") else {
        "name": "",
        "kind": "unknown",
        "variables": [],
        "var_domains": {},
        "instance_binders": [],
        "hypotheses": [],
        "conclusion": header_part,
        "formal_statement": header_part,
        "opaque_symbols": sorted(set(_QUALIFIED_IDENT_RE.findall(header_part)))[:30],
    }

    findings: list[dict[str, Any]] = []
    var_domains: dict[str, str] = contract.get("var_domains") or {}
    hypotheses: list[dict[str, str]] = contract.get("hypotheses") or []
    conclusion = str(contract.get("conclusion") or "").strip()
    formal_stmt = str(contract.get("formal_statement") or header_part)
    all_hyps_text = " ".join(h["text"] for h in hypotheses)
    nat_vars = {v for v, t in var_domains.items() if t in _NAT_TYPES}

    # 1. Vacuous / contradictory hypotheses
    findings.extend(_detect_vacuous_hypotheses(hypotheses, var_domains))

    # 2. Truncated Nat subtraction trap
    if _BIN_SUB_RE.search(formal_stmt) or _BIN_SUB_RE.search(all_hyps_text):
        stmt_tokens = set(_IDENT_TOKEN_RE.findall(formal_stmt + " " + all_hyps_text))
        uses_nat = bool(nat_vars & stmt_tokens) or bool(re.search(r":\s*(?:Nat|ℕ)\b", raw))
        if uses_nat and not _ORDER_GUARD_RE.search(all_hyps_text):
            findings.append(
                {
                    "code": "nat_truncated_subtraction",
                    "severity": "medium",
                    "message": (
                        "Subtraction `-` appears over `Nat` without an explicit ordering guard (`b ≤ a` / `a ≥ b`) "
                        "in the hypotheses. In Lean, `Nat` subtraction truncates at 0 (`a - b = 0` when `a < b`), "
                        "which frequently disagrees with integer/real math or checked-arithmetic programs."
                    ),
                }
            )

    # 3. Unchecked totalized division trap (Lean defines `x / 0 = 0`)
    if _BIN_DIV_RE.search(formal_stmt) or _BIN_DIV_RE.search(all_hyps_text):
        if not _NONZERO_GUARD_RE.search(all_hyps_text + " " + " ".join(contract.get("instance_binders") or [])):
            findings.append(
                {
                    "code": "unchecked_division_by_zero",
                    "severity": "medium",
                    "message": (
                        "Division `/` appears without a nonzero/positivity guard (`≠ 0`, `> 0`, `NeZero`). "
                        "Lean totalizes `x / 0 = 0`, so a theorem can hold vacuously or unexpectedly at denominator 0."
                    ),
                }
            )

    # 4. Trivial / tautological conclusion
    clean_conc = conclusion.strip().strip("()")
    if clean_conc == "True":
        findings.append(
            {
                "code": "trivial_conclusion",
                "severity": "high",
                "message": "Conclusion is literally `True` (proves nothing substantive about the domain).",
            }
        )
    else:
        m_self_eq = re.fullmatch(r"(.+?)\s*=\s*(.+)", clean_conc)
        if m_self_eq and m_self_eq.group(1).strip() == m_self_eq.group(2).strip():
            findings.append(
                {
                    "code": "trivial_conclusion",
                    "severity": "high",
                    "message": f"Conclusion `{clean_conc}` is a syntactic reflexivity tautology (`x = x`).",
                }
            )
        m_self_imp = re.fullmatch(r"(.+?)\s*(?:→|->)\s*(.+)", clean_conc)
        if m_self_imp and m_self_imp.group(1).strip() == m_self_imp.group(2).strip():
            findings.append(
                {
                    "code": "trivial_conclusion",
                    "severity": "medium",
                    "message": f"Conclusion `{clean_conc}` is a syntactic tautology (`P → P`).",
                }
            )

    # 5. Unused bound variables & disconnected hypotheses
    body_tokens = set(_IDENT_TOKEN_RE.findall(conclusion))
    hyp_tokens_all = set(_IDENT_TOKEN_RE.findall(all_hyps_text))
    for vname, vtype in var_domains.items():
        if vname.startswith("_") or vtype.startswith(("Type", "Sort")):
            continue
        if vname not in body_tokens and vname not in hyp_tokens_all:
            findings.append(
                {
                    "code": "unused_binder",
                    "severity": "low",
                    "variable": vname,
                    "message": f"Bound variable `{vname} : {vtype}` never appears in the hypotheses or conclusion.",
                }
            )
    conc_non_std = {t for t in body_tokens if t not in _STD_REL_TOKENS}
    for h in hypotheses:
        if h["name"].startswith("H_imp_"):
            continue
        h_toks = {t for t in _IDENT_TOKEN_RE.findall(h["text"]) if t not in _STD_REL_TOKENS}
        if h_toks and conc_non_std and not (h_toks & conc_non_std):
            # Also check if hypothesis connects transitively to another hypothesis
            other_h_toks = {
                t
                for other in hypotheses
                if other is not h
                for t in _IDENT_TOKEN_RE.findall(other["text"])
                if t not in _STD_REL_TOKENS
            }
            if not (h_toks & other_h_toks):
                findings.append(
                    {
                        "code": "disconnected_hypothesis",
                        "severity": "low",
                        "hypothesis": h["name"],
                        "message": (
                            f"Hypothesis `{h['name']} : {h['text']}` shares no identifiers with the conclusion or other "
                            "hypotheses; check whether it is vestigial or silently narrows the domain."
                        ),
                    }
                )

    # 6. Assumed / unproved declarations & kernel escape hatches
    decl_kind = str(contract.get("kind") or "")
    if decl_kind in ("axiom", "megatheorem"):
        findings.append(
            {
                "code": "assumed_not_proved",
                "severity": "high",
                "message": f"Declaration is an `{decl_kind}` — assumed without kernel proof.",
            }
        )
    escape_hits = sorted(set(_UNPROVED_RE.findall(raw)))
    if escape_hits:
        findings.append(
            {
                "code": "unproved_or_escape_hatch",
                "severity": "high",
                "tokens": escape_hits,
                "message": f"Source contains non-proof/escape-hatch token(s): {', '.join(escape_hits)}.",
            }
        )

    # 7. Opaque / unexpanded custom predicates notice
    opaque_syms = contract.get("opaque_symbols") or []
    if opaque_syms:
        findings.append(
            {
                "code": "opaque_definitions_present",
                "severity": "info",
                "symbols": opaque_syms,
                "message": (
                    f"Statement depends on {len(opaque_syms)} custom/unexpanded symbol(s) "
                    f"({', '.join(opaque_syms[:6])}{'...' if len(opaque_syms) > 6 else ''}); "
                    "kernel verification is relative to their definitions, which must be reviewed separately."
                ),
            }
        )

    # 8. Optional informal-vs-formal alignment check
    informal_alignment = _check_informal_alignment(contract, informal_statement or "")
    for mm in informal_alignment.get("mismatches") or []:
        findings.append(
            {
                "code": f"informal_mismatch:{mm['check']}",
                "severity": mm["severity"],
                "message": mm["detail"],
            }
        )

    # 9. Optional turbo-lean spec-card & falsify integration
    spec_card_out: dict[str, Any] | None = None
    falsify_out: dict[str, Any] | None = None
    if run_turbo_lean:
        spec_card_out = _run_turbo_lean_spec_card(raw)
        if isinstance(spec_card_out, dict):
            for card in spec_card_out.get("cards") or []:
                if not isinstance(card, dict):
                    continue
                verdict = str(card.get("verdict") or "").upper()
                if verdict == "VACUOUS":
                    if not any(f["code"] == "vacuous_hypothesis" for f in findings):
                        findings.append(
                            {
                                "code": "turbo_lean_vacuous",
                                "severity": "high",
                                "message": f"turbo-lean spec-card verdict VACUOUS ({card.get('assessment') or 'vacuous_precondition'}).",
                            }
                        )
                elif verdict in ("TRIVIAL", "TAUTOLOGY"):
                    if not any(f["code"] == "trivial_conclusion" for f in findings):
                        findings.append(
                            {
                                "code": "turbo_lean_trivial",
                                "severity": "high",
                                "message": f"turbo-lean spec-card verdict {verdict}.",
                            }
                        )
                droppable = card.get("droppable_hypotheses") or []
                if droppable:
                    findings.append(
                        {
                            "code": "droppable_hypotheses",
                            "severity": "medium",
                            "hypotheses": droppable,
                            "message": f"turbo-lean spec-card flagged potentially droppable hypothesis/hypotheses: {droppable}.",
                        }
                    )
    if run_falsify:
        falsify_out = _run_turbo_lean_falsify(raw, budget_ms=falsify_budget_ms)
        if isinstance(falsify_out, dict) and str(falsify_out.get("verdict") or "").lower() == "falsified":
            findings.append(
                {
                    "code": "counterexample_found",
                    "severity": "high",
                    "witness": falsify_out.get("witness"),
                    "message": "turbo-lean falsify refuted this statement with a concrete counterexample.",
                }
            )

    sev_counts = {"high": 0, "medium": 0, "low": 0, "info": 0}
    for f in findings:
        sev = str(f.get("severity") or "info")
        sev_counts[sev] = sev_counts.get(sev, 0) + 1

    if sev_counts["high"] > 0:
        status = "high_risk"
    elif sev_counts["medium"] > 0 or sev_counts["low"] > 0:
        status = "warnings"
    else:
        status = "aligned_no_flags"

    unchecked_boundaries = [
        "transitive imported axioms and unfolding of external definitions",
        "semantic equivalence between custom Lean predicates and an informal specification or external program",
        "non-syntactic logical independence of hypotheses beyond static/bounded witness checks",
    ]
    if isinstance(spec_card_out, dict) and isinstance(spec_card_out.get("unchecked_boundaries"), list):
        for b in spec_card_out["unchecked_boundaries"]:
            sb = str(b)
            if sb and sb not in unchecked_boundaries:
                unchecked_boundaries.append(sb)

    return {
        "ok": sev_counts["high"] == 0,
        "alignment_status": status,
        "severity_counts": sev_counts,
        "english_reading": tr.get("english") if tr.get("ok") else None,
        "english_notes": tr.get("notes") or [],
        "contract": {k: v for k, v in contract.items() if k != "var_domains"},
        "findings": findings,
        "informal_alignment": informal_alignment,
        "spec_card": spec_card_out,
        "falsify": falsify_out,
        "verification_scope": VERIFICATION_SCOPE_NOTE,
        "unchecked_boundaries": unchecked_boundaries,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
