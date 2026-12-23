"""Out-of-library auditor tests (M5 P5c, hardened by the M5 fix-audit line).

Builds a self-contained toy Lean bundle (Lean core only, no PacSat/Mathlib) whose
naming mirrors the ported proof emitters, then checks that ae-audit:

  * issues independently_audited=true only when the generated theorem
    type-checks against the auditor's own reconstructed proposition (whose
    result bit/output index come from the *trusted specification*), the manifest
    agrees, the *terminal source is the canonical raw AIG* (M5 D5), and the axiom
    set is inside the frozen policy;
  * rejects a weakened proposition (the spec bit is really used);
  * rejects an identity mismatch (a specification the manifest did not bind);
  * rejects a forbidden axiom (sorryAx);
  * rejects every native_decide forgery the Python auditor already rejects;
  * rejects a *consistent lie* in the support definitions (the D5 blocker): the
    delivered terminal source must be the circuit parsed from the trusted raw
    AIG, checked as a closed, machine-evaluated ``aigEq`` obligation, so rewriting
    ``denote``/``outputs`` (or redefining ``source``) is refused even when the
    theorem's own proposition is self-consistent;
  * accepts a genuine ``by native_decide`` proof and binds each compiled source
    file's sha256 into the audit output.

The toy now carries a tiny, self-contained AIG representation (``ToyAig``) whose
``Aig.denote`` is the trusted foundation semantics and whose ``aigEq`` is the
structural equality the auditor binds the terminal source to.  The real
foundation (PacSat + Mathlib) is not built in every worktree, so the auditor's
machinery is exercised on the toy bundle; the same binary is pointed at the real
generated sources when the toolchain is installed.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
POLICY = REPO / 'schemas' / 'axiom-policy.json'
DAGGER = '\u271d'

sys.path.insert(0, str(REPO / 'search'))
from aigio import Builder, read  # noqa: E402

# The toy's trusted AIG representation.  ``Aig`` is the AIGER layout the real
# ``PacSat.Aig`` uses; ``Aig.denote`` is the trusted evaluation; ``aigEq`` is the
# structural equality the auditor binds the terminal ``source`` to.  Lean core
# only (no Mathlib), so the handful of arithmetic side conditions are proved with
# the core lemmas by hand.
TOY_AIG = r'''namespace ToyAig
structure Aig where
  ninputs : Nat
  ands : Array (Nat × Nat)
  outputs : Array Nat
  aBits : Array Nat
  bBits : Array Nat
  deriving Inhabited
namespace Aig
def M (c : Aig) : Nat := c.ninputs + c.ands.size + 1
def denote (c : Aig) (i : Nat → Bool) (l : Nat) : Bool :=
  if h : l % 2 = 1 then
    !(denote c i (l - 1))
  else if l = 0 then false
  else if l ≤ 2 * c.ninputs then i l
  else
    match c.ands[l / 2 - c.ninputs - 1]? with
    | none => false
    | some rr =>
        (if h0 : rr.1 < l then denote c i rr.1 else false) &&
        (if h1 : rr.2 < l then denote c i rr.2 else false)
termination_by l
decreasing_by
  · have hne : 0 < l := by
      cases l with
      | zero => exact absurd h (by decide)
      | succ k => exact Nat.succ_pos k
    exact Nat.sub_one_lt (Nat.pos_iff_ne_zero.mp hne)
  · exact h0
  · exact h1
@[simp] theorem denote_zero (c : Aig) (i : Nat → Bool) : c.denote i 0 = false := by
  rw [denote]; simp
theorem denote_input (c : Aig) (i : Nat → Bool) {l : Nat}
    (heven : l % 2 = 0) (hne : l ≠ 0) (hle : l ≤ 2 * c.ninputs) : c.denote i l = i l := by
  rw [denote]; simp [heven, hne, hle]
theorem denote_and_lit (c : Aig) (i : Nat → Bool) {l : Nat} {rr : Nat × Nat}
    (heven : l % 2 = 0) (hne : l ≠ 0) (hgt : 2 * c.ninputs < l)
    (hlk : c.ands[l / 2 - c.ninputs - 1]? = some rr)
    (h0 : rr.1 < l) (h1 : rr.2 < l) :
    c.denote i l = (c.denote i rr.1 && c.denote i rr.2) := by
  rw [denote]; simp [heven, hne, Nat.not_le.2 hgt, hlk, h0, h1]
theorem denote_and (c : Aig) (i : Nat → Bool) (k : Nat) (hk : k < c.ands.size)
    (h0 : (c.ands[k]).1 < 2 * (c.ninputs + 1 + k))
    (h1 : (c.ands[k]).2 < 2 * (c.ninputs + 1 + k)) :
    c.denote i (2 * (c.ninputs + 1 + k))
      = (c.denote i (c.ands[k]).1 && c.denote i (c.ands[k]).2) := by
  have hdiv : 2 * (c.ninputs + 1 + k) / 2 = c.ninputs + 1 + k :=
    Nat.mul_div_cancel_left _ (by decide)
  have hidx : 2 * (c.ninputs + 1 + k) / 2 - c.ninputs - 1 = k := by
    rw [hdiv, Nat.add_assoc, Nat.add_sub_cancel_left, Nat.add_sub_cancel_left]
  have heven : 2 * (c.ninputs + 1 + k) % 2 = 0 := Nat.mul_mod_right _ _
  have hne : 2 * (c.ninputs + 1 + k) ≠ 0 := by
    apply Nat.mul_ne_zero (by decide)
    intro hz
    exact Nat.succ_ne_zero (c.ninputs + k) (by simpa [Nat.add_assoc] using hz)
  have hgt : 2 * c.ninputs < 2 * (c.ninputs + 1 + k) := by
    rw [Nat.add_assoc]
    exact Nat.mul_lt_mul_of_pos_left
      (Nat.lt_add_of_pos_right (k := 1 + k) (Nat.add_pos_left (by decide) k)) (by decide)
  exact denote_and_lit c i heven hne hgt (by rw [hidx]; exact Array.getElem?_eq_getElem hk) h0 h1
end Aig
def aigEq (a b : Aig) : Bool :=
  a.ninputs == b.ninputs && a.ands == b.ands && a.outputs == b.outputs &&
  a.aBits == b.aBits && a.bBits == b.bBits
theorem aigEq_sound {a b : Aig} (h : aigEq a b = true) : a = b := by
  simp only [aigEq, Bool.and_eq_true, beq_iff_eq] at h
  obtain ⟨⟨⟨⟨hni, hand⟩, hout⟩, haB⟩, hbB⟩ := h
  cases a; cases b; simp_all
end ToyAig
'''

FRESH_INPUT = (
    'namespace AffinityEngine.FreshRawInput\n'
    'def F : Nat := 0\n'
    'def frontier : Nat := 0\n'
    'end AffinityEngine.FreshRawInput\n'
)


def toy_aig_sources():
    return {'ToyAig.lean': TOY_AIG, 'FreshRawInput.lean': FRESH_INPUT}


def raw_parts(raw_bytes):
    """``(n, gates, outputs)`` for the raw bytes, or ``None`` if unparsable."""
    path = None
    try:
        with tempfile.NamedTemporaryFile('wb', suffix='.aig', delete=False) as handle:
            handle.write(raw_bytes)
            path = Path(handle.name)
        return read(path)
    except Exception:
        return None
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def raw_terminal_lean(raw_bytes):
    """The generated ``RawTerminal`` module: ``source`` is the canonical AIG."""
    parts = raw_parts(raw_bytes)
    if parts is None:
        # A malformed raw AIG has no canonical circuit; the auditor refuses it
        # before the binding runs, so a benign placeholder suffices here.
        return ('import ToyAig\nnamespace AffinityEngine.RawTerminal\n'
                'def source : ToyAig.Aig := { ninputs := 0, ands := #[], outputs := #[], '
                'aBits := #[], bBits := #[] }\nend AffinityEngine.RawTerminal\n')
    n, gates, outputs = parts
    ands = ', '.join(f'({x},{y})' for x, y in gates)
    outs = ', '.join(str(o) for o in outputs)
    return ('import ToyAig\nnamespace AffinityEngine.RawTerminal\n'
            f'def source : ToyAig.Aig := {{ ninputs := {n}, ands := #[{ands}], '
            f'outputs := #[{outs}], aBits := #[], bBits := #[] }}\n'
            'end AffinityEngine.RawTerminal\n')


def weighted_total_lean(out_lit, bit):
    """The toy weighted total: its selected bit equals the terminal output bit.

    ``total`` reads the raw-AIG output literal ``out_lit`` and carries the
    requested ``bit`` so the entry/sub-chain conclusions hold definitionally;
    the trusted content the auditor enforces is the raw circuit, bound by
    ``aigEq``, and the raw/spec conformance checked independently.
    """
    return ('import RawTerminal\nnamespace AffinityEngine.WeightedTraceGeneric\n'
            f'def total (_F : Nat) (i : Nat → Bool) (_n : Nat) : Nat :=\n'
            f'  if AffinityEngine.RawTerminal.source.denote i {out_lit} then (2^{bit}:Nat) else 0\n'
            'end AffinityEngine.WeightedTraceGeneric\n')


INPUT_SPEC = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'namespace AffinityEngine.InputSpec\n'
    'def product (i : Nat → Bool) : Nat :=\n'
    '  AffinityEngine.WeightedTraceGeneric.total AffinityEngine.FreshRawInput.F i\n'
    '    AffinityEngine.FreshRawInput.frontier\n'
    'def result (i : Nat → Bool) : Nat := product i\n'
    'def resultNat (i : Nat → Bool) : Nat := product i\n'
    'end AffinityEngine.InputSpec\n'
)

CONCL = (
    '    (AffinityEngine.RawTerminal.source.outputs[{order}]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier '
    '/ 2^{bit} % 2 = 1))'
)

# The end-to-end entry conclusion: the producer-owned ``audit_theorem`` speaks
# about the entry result module, never about the weighted-chain sub-chain.
ENTRY_CONCL = (
    '    (AffinityEngine.RawTerminal.source.outputs[{order}]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) =\n'
    '    some (decide (AffinityEngine.InputSpec.product i / 2^{bit} % 2 = 1))'
)


def _trivial_body(kind, out_lit, order):
    # ``kind`` is the result function: ``total`` for the sub-chain, the entry's
    # ``<result_module>.<fn>`` otherwise.
    stmt = ('AffinityEngine.WeightedTraceGeneric.total'
            if kind == 'total' else 'AffinityEngine.InputSpec.product')
    return (
        '  have hop : AffinityEngine.RawTerminal.source.outputs[{order}]? = some {out} := by decide\n'
        '  rw [hop]\n'
        '  simp only [Option.map_some]\n'
        '  by_cases h : AffinityEngine.RawTerminal.source.denote i {out}\n'
        '  all_goals simp [h, ' + stmt + ']\n'
    )


def retained_lean(out_lit, order, bit, body=None):
    if body is None:
        body = _trivial_body('total', out_lit, order).format(out=out_lit, order=order)
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=order, bit=bit) + ' := by\n'
        + body +
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


def entry_lean(out_lit, order, bit, body=None, prelude=''):
    if body is None:
        # ``InputSpec.product`` is definitionally the weighted total, so the
        # entry follows from the sub-chain; the entry's closure therefore
        # carries every sub-chain dependency.
        body = '  exact AffinityEngine.WeightedChain.retained i\n'
    return (
        'import WeightedChain\n'
        'import InputSpec\n'
        + prelude
        + 'namespace AffinityEngine.End2End\n'
        'theorem mult (i : Nat → Bool) :\n'
        + ENTRY_CONCL.format(order=order, bit=bit) + ' := by\n'
        + body +
        '#print axioms mult\n'
        'end AffinityEngine.End2End\n'
    )


def native_retained(out_lit, order, bit):
    """A sub-chain proved through a genuine ``by native_decide`` closed lemma.

    The audit must (a) audit the entry's complete closure and (b) prove the
    native stub's origin (a real parent theorem whose value uses the closed
    ``decide`` equation the trusted evaluator emits).
    """
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        f'theorem outSix : '
        f'(AffinityEngine.RawTerminal.source.outputs[{order}]?) = some {out_lit} := by native_decide\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=order, bit=bit) + ' := by\n'
        '  rw [outSix]\n'
        '  simp only [Option.map_some]\n'
        f'  by_cases h : AffinityEngine.RawTerminal.source.denote i {out_lit}\n'
        '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n'
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


def evil_theorem(stub_name, order=0, bit=0):
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        f'axiom {stub_name} : False\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=order, bit=bit) + ' := by\n'
        f'  exact False.elim {stub_name}\n'
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


def entry_from_axiom(stub='Unapproved', out_lit=6, bit=0, order=0):
    """An entry theorem with the correct *type* but an unapproved axiom."""
    return entry_lean(out_lit, order, bit,
                      body=f'  exact False.elim {stub}\n',
                      prelude=f'axiom {stub} : False\n')


# A genuine native_decide proof: a closed lemma whose native stub the entry
# theorem actually uses.
NATIVE_GOOD_TOTAL = (
    'import FreshRawInput\n'
    'import RawTerminal\n'
    'theorem totalOne : AffinityEngine.WeightedTraceGeneric.total 0 '
    'AffinityEngine.FreshRawInput.F (fun _ => false) AffinityEngine.FreshRawInput.frontier = 1 := by '
    'native_decide\n'
)

COLLISION_CHILD = (
    'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
    'theorem good : 1 + 2 = 3 := Foo\n'
)

SCHEMA = {
    'schema_version': 2,
    'entry_namespace': 'AffinityEngine.End2End',
    'terminal_module': 'AffinityEngine.RawTerminal',
    'result_module': 'AffinityEngine.InputSpec',
    'subchain_namespace': 'AffinityEngine.WeightedChain',
    'subchain_theorem': 'retained',
    'front_module': 'AffinityEngine.FreshRawInput',
    'total': 'AffinityEngine.WeightedTraceGeneric.total',
    'input_type': 'Nat → Bool',
    'import_support': 'WeightedTraceGeneric',
    'aig_module': 'ToyAig',
}


def toy_spec(result_bit=0, output_index=0, a_width=1, b_width=1, result_width=None,
             semantics='mod', spec_version=1):
    if result_width is None:
        result_width = max(1, result_bit + 1)
    return {
        'spec_version': spec_version, 'semantics': semantics, 'result_width': result_width,
        'result_bit': result_bit, 'output_index': output_index,
        'a': {'width': a_width, 'signed': False, 'bits': [{'kind': 'pi', 'index': 0}]},
        'b': {'width': b_width, 'signed': False, 'bits': [{'kind': 'pi', 'index': 1}]},
    }


# Real AIGER bytes the auditor parses itself.  The toy theorem's specification
# is ``A*B`` over primary inputs 0 and 1 at the low bit, so the raw AIG must
# actually realise that circuit: ``AND(a0, b0)`` (literal 6 = AND(2, 4)).
AND_RAW = b'aig 3 2 0 1 1\n6\n\x02\x02'
OR_RAW = b'aig 3 2 0 1 1\n7\n\x01\x02'
ZERO_RAW = b'aig 2 2 0 1 0\n0\n'

SIGNED_SPEC = {
    'spec_version': 1, 'semantics': 'mod', 'result_width': 4, 'result_bit': 3,
    'output_index': 0,
    'a': {'width': 2, 'signed': True,
          'bits': [{'kind': 'pi', 'index': 0}, {'kind': 'pi', 'index': 1}]},
    'b': {'width': 2, 'signed': True,
          'bits': [{'kind': 'pi', 'index': 2}, {'kind': 'pi', 'index': 3}]},
}


def build_truth_aig(n_inputs, tables):
    """AIGER bytes for one or more Boolean outputs given by truth tables."""
    gates = []

    def new_and(x, y):
        if x == 0 or y == 0:
            return 0
        if x == 1:
            return y
        if y == 1:
            return x
        if x == y:
            return x
        if x == (y ^ 1):
            return 0
        x, y = max(x, y), min(x, y)
        gates.append((x, y))
        return 2 * (n_inputs + len(gates))

    def neg(lit):
        return lit ^ 1

    def l_or(x, y):
        return neg(new_and(neg(x), neg(y)))

    outputs = []
    for table in tables:
        acc = None
        for m in range(1 << n_inputs):
            if (table >> m) & 1:
                term = 1
                for i in range(n_inputs):
                    lit = 2 * (i + 1)
                    term = new_and(term, lit if (m >> i) & 1 else neg(lit))
                acc = term if acc is None else l_or(acc, term)
        outputs.append(0 if acc is None else acc)
    data = f'aig {n_inputs + len(gates)} {n_inputs} 0 {len(outputs)} {len(gates)}\n'.encode()
    for lit in outputs:
        data += f'{lit}\n'.encode()
    for k, (x, y) in enumerate(gates, start=n_inputs + 1):
        d0, d1 = 2 * k - x, x - y
        assert 0 < d0 <= 2 * k and 0 <= d1 <= x and d0 < 128 and d1 < 128
        data += bytes([d0, d1])
    return data


def _product_table(bit, signed):
    table = 0
    for m in range(16):
        au = ((m >> 0) & 1) + 2 * ((m >> 1) & 1)
        bu = ((m >> 2) & 1) + 2 * ((m >> 3) & 1)
        a = au - 4 if signed and au >= 2 else au
        b = bu - 4 if signed and bu >= 2 else bu
        if (((a * b) % 16) >> bit) & 1:
            table |= 1 << m
    return table


def build_mult_bit_aig(n_inputs, a_bits, b_bits, bit):
    """AIGER bytes for bit ``bit`` of ``A*B`` over the given literal operands."""
    b = Builder(n_inputs)
    rows = [[b.land(aa, bb) for aa in a_bits] for bb in b_bits]
    width = len(a_bits) + len(b_bits) + 1
    acc = [0] * width
    for j, row in enumerate(rows):
        carry = 0
        for i, lit in enumerate(row):
            pos = j + i
            x = acc[pos]
            s = b.lxor(b.lxor(x, lit), carry)
            carry = b.lor(b.land(x, lit), b.land(b.lxor(x, lit), carry))
            acc[pos] = s
        pos = j + len(row)
        while carry:
            if pos >= len(acc):
                acc.append(0)
            x = acc[pos]
            acc[pos] = b.lxor(x, carry)
            carry = b.land(x, carry)
            pos += 1
    return b, acc


def wrong_13_input_aig():
    """13 inputs; differs from ``A*B`` at bit 11 only on ``A = B = 1``."""
    a = [2 * (k + 1) for k in range(6)]
    bb = [2 * (6 + k + 1) for k in range(6)]
    b, acc = build_mult_bit_aig(13, a, bb, 11)
    term = 1
    for k in range(6):
        term = b.land(term, a[k] if k == 0 else (a[k] ^ 1))
    for k in range(6):
        term = b.land(term, bb[k] if k == 0 else (bb[k] ^ 1))
    return b.encode([b.lor(acc[11], term)])


def mult_6x6_spec(result_bit=11):
    return {
        'spec_version': 1, 'semantics': 'mod', 'result_width': 12,
        'result_bit': result_bit, 'output_index': 0,
        'a': {'width': 6, 'signed': False,
              'bits': [{'kind': 'pi', 'index': k} for k in range(6)]},
        'b': {'width': 6, 'signed': False,
              'bits': [{'kind': 'pi', 'index': 6 + k} for k in range(6)]},
    }


def sources_with_total(total):
    """A toy bundle whose ``total`` is a constant (for unrealistic negatives)."""
    return {'WeightedTraceGeneric.lean': (
        'import RawTerminal\n'
        'namespace AffinityEngine.WeightedTraceGeneric\n'
        f'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := {total}\n'
        'end AffinityEngine.WeightedTraceGeneric\n'
    )}


def bit_theorem(bit, total):
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=0, bit=bit) + ' := by\n'
        '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
        '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
        '  rw [show AffinityEngine.WeightedTraceGeneric.total '
        f'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = {total} from rfl]\n'
        '  rfl\n'
        '#print axioms retained\n'
        'end AffinityEngine.WeightedChain\n'
    )


UNIT_SPEC_65 = {
    'spec_version': 1, 'semantics': 'mod', 'result_width': 1, 'result_bit': 0,
    'output_index': 0,
    'a': {'width': 1, 'signed': False, 'bits': [{'kind': 'pi', 'index': 0}]},
    'b': {'width': 1, 'signed': False, 'bits': [{'kind': 'pi', 'index': 1}]},
}


def find_binary(name, env, candidates):
    if env.get(name) and Path(env[name]).exists():
        return Path(env[name])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


class AuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ae_audit = find_binary('AE_AUDIT', os.environ,
                                   [REPO / 'audit' / 'build' / 'ae-audit',
                                    REPO / 'build' / 'audit' / 'ae-audit'])
        cls.lean = shutil.which('lean') or (os.environ.get('LEAN') or None)
        if cls.lean and not Path(cls.lean).exists():
            cls.lean = shutil.which('lean')

    def setUp(self):
        if not self.ae_audit or not self.lean:
            self.skipTest('ae-audit or lean not available')
        self.tmp = Path(tempfile.mkdtemp(prefix='ae-p5-audit-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build_bundle(self, theorem=None, entry=None, product_bit=0, output_index=0,
                     spec=None, extra=None, manifest_mutate=None, policy_mutate=None,
                     raw_bytes=AND_RAW, sources=None, bit=None, order=None):
        spec_obj = spec if spec is not None else toy_spec(
            result_bit=product_bit, output_index=output_index)
        parts = raw_parts(raw_bytes)
        out_lit = parts[2][order if order is not None else spec_obj['output_index']] if parts else 6
        eff_bit = spec_obj['result_bit'] if bit is None else bit
        eff_order = spec_obj['output_index'] if order is None else order
        default_sources = dict(toy_aig_sources())
        default_sources['RawTerminal.lean'] = raw_terminal_lean(raw_bytes)
        default_sources['WeightedTraceGeneric.lean'] = weighted_total_lean(out_lit, eff_bit)
        default_sources['InputSpec.lean'] = INPUT_SPEC
        if sources:
            for name, text in sources.items():
                default_sources[name] = text
        root = self.tmp / 'root'
        (root).mkdir(parents=True)
        for name, text in default_sources.items():
            (root / name).write_text(text)
        for name, text in (extra or {}).items():
            (root / name).write_text(text)
        (root / 'WeightedChain.lean').write_text(
            retained_lean(out_lit, eff_order, eff_bit) if theorem is None else theorem)
        (root / 'End2End.lean').write_text(
            entry_lean(out_lit, eff_order, eff_bit) if entry is None else entry)
        (self.tmp / 'raw.aig').write_bytes(raw_bytes)
        (self.tmp / 'spec.json').write_text(
            json.dumps(spec_obj, sort_keys=True, separators=(',', ':')))
        (self.tmp / 'schema.json').write_text(json.dumps(SCHEMA))
        raw_sha = self.sha(self.tmp / 'raw.aig')
        spec_sha = self.sha(self.tmp / 'spec.json')
        manifest = {
            'source_sha256': raw_sha, 'raw_sha256': raw_sha, 'spec_sha256': spec_sha,
            'spec_version': 1,
            'input_widths': [spec_obj['a']['width'], spec_obj['b']['width']],
            'product_bit': product_bit,
            'output_index': output_index, 'entry': str(root / 'End2End.lean'),
            'roots': [str(root)], 'audit_theorem': 'AffinityEngine.End2End.mult',
            'status': 'sources_generated_not_audited',
        }
        if manifest_mutate:
            manifest_mutate(manifest)
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        if policy_mutate:
            policy = json.loads(POLICY.read_text())
            policy_mutate(policy)
            self.policy = self.tmp / 'axiom-policy.json'
            self.policy.write_text(json.dumps(policy))
        else:
            self.policy = POLICY
        return manifest

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def run_audit(self):
        out = self.tmp / 'out'
        proc = subprocess.run(
            [str(self.ae_audit), '--manifest', str(self.tmp / 'build-manifest.json'),
             '--raw', str(self.tmp / 'raw.aig'), '--spec', str(self.tmp / 'spec.json'),
             '--policy', str(self.policy), '--schema', str(self.tmp / 'schema.json'),
             '--out', str(out), '--lean', str(self.lean), '--jobs', '1', '--cpus', '1'],
            capture_output=True, text=True, timeout=900)
        index = json.loads((out / 'index.json').read_text())
        return proc.returncode, index

    # ---- positive controls ------------------------------------------------

    def test_positive(self):
        self.build_bundle()
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.End2End.mult')
        self.assertEqual(index['proof_artifacts']['End2End']['status'], 'pass')
        self.assertEqual(index['proof_artifacts']['audit']['status'], 'pass')
        self.assertEqual(index['proof_artifacts']['audit']['subchain']['status'], 'pass')

    def test_genuine_native_decide_is_audited(self):
        self.build_bundle(theorem=native_retained(6, 0, 0))
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])
        prov = index['axiom_policy'].get('native_provenance', {})
        self.assertTrue(prov and all(v == 'ok' for v in prov.values()), prov)

    def test_genuine_private_native_decide_is_audited(self):
        self.build_bundle(theorem=native_retained(6, 0, 0).replace(
            'theorem outSix', 'private theorem outSix'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])

    def test_accepts_signed_raw_matching_spec(self):
        # The auditor honours operand signedness: a real 2x2 two's-complement
        # multiplier realises the signed specification (result bit 3) and audits.
        raw = build_truth_aig(4, [_product_table(3, signed=True)])
        self.build_bundle(spec=SIGNED_SPEC, product_bit=3, output_index=0,
                          raw_bytes=raw, bit=3, order=0)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])

    def test_rejects_unsigned_circuit_for_signed_spec(self):
        raw = build_truth_aig(4, [_product_table(3, signed=False)])
        self.build_bundle(spec=SIGNED_SPEC, product_bit=3, output_index=0,
                          raw_bytes=raw, bit=3, order=0)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_same_verdict_collision(self):
        theorem = retained_lean(6, 0, 0).replace('retained', 'plain').replace(
            'import RawTerminal', 'import RawTerminal\nimport Child')
        theorem += (
            'theorem Foo : 1 + 2 = 3 := by native_decide\n'
            'theorem AffinityEngine.WeightedChain.retained (i : Nat → Bool) :\n'
            + CONCL.format(order=0, bit=0) + ' :=\n'
            '  (fun (_ _ : 1 + 2 = 3) => AffinityEngine.WeightedChain.plain i) Foo good\n'
        )
        self.build_bundle(theorem=theorem, extra={'Child.lean': COLLISION_CHILD})
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertEqual(index['axiom_policy']['native_provenance'].get(
            'Foo._native.native_decide.ax_1_1'), 'ambiguous')

    def test_binds_each_compiled_source_hash(self):
        self.build_bundle()
        _, index = self.run_audit()
        artifacts = index['proof_artifacts']
        self.assertIn('End2End', artifacts)
        self.assertIn('audit', artifacts)
        for name in ('FreshRawInput', 'WeightedTraceGeneric', 'RawTerminal', 'InputSpec', 'ToyAig'):
            self.assertIn(name, artifacts)
            self.assertEqual(len(artifacts[name]['source_sha256']), 64)

    # ---- proposition binding ----------------------------------------------

    def test_rejects_weakened_proposition(self):
        # The spec pins result_bit=1 (and the manifest agrees); the toy total is
        # generated for bit 0, so the reconstructed 2^1 proposition the bit-0
        # theorem cannot prove is refused.
        self.build_bundle(product_bit=1, output_index=0, spec=toy_spec(result_bit=1),
                          bit=0, order=0)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('type-check' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_spec_manifest_bit_mismatch(self):
        self.build_bundle(product_bit=0, output_index=0, spec=toy_spec(result_bit=5))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_bit' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_manifest_output_index_mismatch(self):
        self.build_bundle(output_index=1, spec=toy_spec(output_index=0))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('output_index' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_missing_operand_widths_in_manifest(self):
        def mutate(manifest):
            manifest.pop('input_widths', None)
        self.build_bundle(manifest_mutate=mutate)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('input_widths' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_identity_mismatch(self):
        self.build_bundle()
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = '0' * 64
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('specification' in r for r in index['blocked'].get('reasons', [])))

    # ---- trusted raw-AIG circuit semantics (the report's swap blocker) ----

    def test_accepts_raw_matching_spec(self):
        self.build_bundle(raw_bytes=AND_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['blocked'].get('reasons', []), [])

    def test_rejects_swapped_zero_raw_circuit(self):
        self.build_bundle(raw_bytes=ZERO_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_semantically_different_raw_circuit(self):
        self.build_bundle(raw_bytes=OR_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    # ---- trusted support-definition binding (the D5 semantic blocker) -----

    def test_rejects_consistent_zero_lie_in_source(self):
        # ``denote``/``outputs`` rewritten to a consistent lie: the raw byte
        # identity and the Lean proof both agree, but the delivered source is no
        # longer the circuit parsed from the trusted raw AIG, so the aigEq
        # binding refuses it (a self-consistent proposition can no longer hide a
        # different circuit).
        self.build_bundle(raw_bytes=AND_RAW, sources={
            'RawTerminal.lean': (
                'import ToyAig\nnamespace AffinityEngine.RawTerminal\n'
                'def source : ToyAig.Aig := '
                '{ ninputs := 2, ands := #[(4,2)], outputs := #[0], aBits := #[], bBits := #[] }\n'
                'end AffinityEngine.RawTerminal\n'),
            'WeightedTraceGeneric.lean': weighted_total_lean(0, 0),
        }, theorem=retained_lean(0, 0, 0, body=(
            '  have hop : AffinityEngine.RawTerminal.source.outputs[0]? = some 0 := by decide\n'
            '  rw [hop]\n'
            '  simp only [Option.map_some]\n'
            '  by_cases h : AffinityEngine.RawTerminal.source.denote i 0\n'
            '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n')),
            entry=entry_lean(0, 0, 0, body=(
            '  exact AffinityEngine.WeightedChain.retained i\n')))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('bind the trusted raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_detached_source_not_an_aig(self):
        # A producer that replaces the terminal source with a bespoke structure
        # (arbitrary ``denote``) cannot satisfy the ``aigEq`` obligation at all.
        self.build_bundle(raw_bytes=AND_RAW, sources={
            'RawTerminal.lean': (
                'namespace AffinityEngine.RawTerminal\n'
                'structure Source where\n'
                '  outputs : Array Nat\n'
                '  denote : (Nat → Bool) → Nat → Bool\n'
                'def den (_ : Nat → Bool) (_ : Nat) : Bool := false\n'
                'def source : Source := { outputs := #[0], denote := den }\n'
                'end AffinityEngine.RawTerminal\n'),
            'WeightedTraceGeneric.lean': weighted_total_lean(0, 0),
        }, theorem=retained_lean(0, 0, 0, body=(
            '  have hop : AffinityEngine.RawTerminal.source.outputs[0]? = some 0 := by decide\n'
            '  rw [hop]\n'
            '  simp only [Option.map_some]\n'
            '  by_cases h : AffinityEngine.RawTerminal.source.denote i 0\n'
            '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n')),
            entry=entry_lean(0, 0, 0, body=(
            '  exact AffinityEngine.WeightedChain.retained i\n')))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('bind the trusted raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    # ---- reliable binding: exhaustive / CaDiCaL, never sampling (M5 D2) ----

    def test_rejects_13_input_mismatch_only_at_a_equals_b_equals_one(self):
        wrong = wrong_13_input_aig()
        out_lit = raw_parts(wrong)[2][0]
        self.build_bundle(theorem=bit_theorem(11, 2048), product_bit=11,
                          output_index=0, spec=mult_6x6_spec(11),
                          raw_bytes=wrong, sources={
                              **toy_aig_sources(),
                              'RawTerminal.lean': raw_terminal_lean(wrong),
                              **sources_with_total(2048),
                              'InputSpec.lean': INPUT_SPEC,
                          }, entry=entry_lean(out_lit, 0, 11))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_wide_input_mismatch_without_overflow(self):
        b = Builder(65)
        b.land(2, 4)
        self.build_bundle(product_bit=0, output_index=0, spec=UNIT_SPEC_65,
                          raw_bytes=b.encode([0]))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])

    def test_accepts_wide_input_matching_circuit(self):
        if not (shutil.which('cadical') or os.environ.get('AE_CADICAL')):
            self.skipTest('cadical not available for the wide miter check')
        b = Builder(65)
        out = b.land(2, 4)
        self.build_bundle(product_bit=0, output_index=0, spec=UNIT_SPEC_65,
                          raw_bytes=b.encode([out]))
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])

    def test_rejects_malformed_header_without_signed_overflow(self):
        raw = (b'aig 9999999999 9223372036854775807 0 1 '
               b'9223372036854775807\n0\n\x02\x02')
        self.build_bundle(product_bit=0, output_index=0, spec=UNIT_SPEC_65,
                          raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])

    # ---- axiom provenance (the report's B3 blocker) -----------------------

    def test_rejects_sorry(self):
        self.build_bundle(theorem=retained_lean(6, 0, 0, body='  sorry\n'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('sorryAx', index['axiom_violations'])

    def test_rejects_handwritten_native_stub(self):
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('verified origin' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    def test_rejects_nonconforming_native_stub(self):
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1_extra'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('Evil._native.native_decide.ax_1_1_extra', index['axiom_violations'])

    def test_rejects_dagger_axiom_collision(self):
        self.build_bundle(theorem=evil_theorem(f'\u00abpropext{DAGGER}\u00bb'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn(f'propext{DAGGER}', index['axiom_violations'])

    def test_rejects_private_public_collision(self):
        self.build_bundle(theorem=COLLISION_THEOREM, extra={'Child.lean': COLLISION_CHILD})
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(index['axiom_violations'])
        prov = index['axiom_policy'].get('native_provenance', {})
        self.assertEqual(prov.get('Foo._native.native_decide.ax_1_1'), 'ambiguous')
        self.assertEqual(prov.get('_private.Child.0.Foo._native.native_decide.ax_1_1'), 'ok')

    # ---- theorem attribution (the re-audit's §1.3 blocker) -----------------

    def test_rejects_audit_theorem_outside_entry_namespace(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(
            audit_theorem='AffinityEngine.WeightedChain.retained'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('entry namespace' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_entry_theorem_with_unapproved_axiom(self):
        self.build_bundle(entry=entry_from_axiom('Unapproved'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('Unapproved', index['axiom_violations'])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.End2End.mult')

    def test_rejects_entry_theorem_with_wrong_statement(self):
        bad = (
            'import WeightedChain\nimport InputSpec\n'
            'namespace AffinityEngine.End2End\n'
            'theorem mult (_ : Nat → Bool) : True := trivial\n'
            '#print axioms mult\n'
            'end AffinityEngine.End2End\n'
        )
        self.build_bundle(entry=bad)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('type-check' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    # ---- strict trusted-request validation (the re-audit's §1.2) -----------

    def test_rejects_missing_result_width(self):
        spec = toy_spec()
        spec.pop('result_width')
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_width' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_nonnumeric_result_width(self):
        spec = toy_spec()
        spec['result_width'] = '2'
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_width' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_unknown_semantics(self):
        self.build_bundle(spec=toy_spec(semantics='other'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('semantics' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_nonnumeric_spec_version(self):
        self.build_bundle(spec=toy_spec(spec_version=True))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('spec_version' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_explicit_null_addend(self):
        spec = toy_spec()
        spec['c'] = None
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('addend' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_conflicting_raw_identity_fields(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(raw_sha256='0' * 64))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('conflicting' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_duplicate_entry_module(self):
        other = self.tmp / 'other'
        other.mkdir()
        (other / 'WeightedChain.lean').write_text(evil_theorem('otherAxiom'))
        self.build_bundle(manifest_mutate=lambda m: m['roots'].append(str(other)))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('ambiguous generated module', ' '.join(index['blocked'].get('reasons', [])))

    def test_rejects_policy_with_changed_default(self):
        self.build_bundle(policy_mutate=lambda p: p.update(reject_all_other=False))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('policy', ' '.join(index['blocked'].get('reasons', [])))

    def test_rejects_replaced_policy(self):
        def weaken(policy):
            policy['native_decide_axiom_pattern'] = '^.*$'
            policy['native_decide_provenance_required'] = False
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1_extra'),
                          policy_mutate=weaken)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_widened_core_axioms(self):
        def widen(policy):
            policy['core_axioms'] = policy['core_axioms'] + ['Evil._native.native_decide.ax_1_1']
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'),
                          policy_mutate=widen)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    # ---- strict AIGER structure (the re-audit's malformed-AIGER blockers) --

    def test_rejects_aiger_header_with_trailing_token(self):
        self.build_bundle(raw_bytes=b'aig 3 2 0 1 1 bad\n6\n\x02\x02')
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_negative_output_literal(self):
        raw = b'aig 3 2 0 1 1\n-18446744073709551610\n\x02\x02'
        self.build_bundle(raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_oversized_gate_delta(self):
        raw = b'aig 3 2 0 1 1\n6\n\x82' + b'\x80' * 8 + b'\x02\x02'
        self.build_bundle(raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    # ---- stale-object isolation (the D5 blocker) --------------------------

    def test_rejects_entry_source_deleted_with_stale_object(self):
        # The entry source is deleted and only a stale ``End2End.olean`` remains;
        # the auditor compiles from source into a fresh exclusive object
        # directory, so the missing source is refused rather than satisfied by an
        # old object.
        self.build_bundle()
        root = self.tmp / 'root'
        (root / 'End2End.olean').write_bytes(b'stale-object-not-a-lean-olean')
        (root / 'End2End.lean').unlink()
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('entry module' in r or 'failed to compile' in r
                            for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_stale_object_shadowing_dependency(self):
        # A first root holds a stale ``Dep.olean`` compiled from a benign source;
        # the current ``Dep.lean`` (under the second root) carries an unapproved
        # axiom.  The producer roots are not on the import path, so the stale
        # object cannot shadow the freshly compiled dependency and the entry's
        # closure still names the unapproved axiom.
        proof = self.tmp / 'proof'
        rows = self.tmp / 'rows'
        stale = self.tmp / 'stale'
        proof.mkdir()
        rows.mkdir()
        stale.mkdir()
        for name in ('FreshRawInput.lean', 'ToyAig.lean'):
            (proof / name).write_text(toy_aig_sources()[name])
        (proof / 'RawTerminal.lean').write_text(raw_terminal_lean(AND_RAW))
        (proof / 'WeightedTraceGeneric.lean').write_text(weighted_total_lean(6, 0))
        (proof / 'InputSpec.lean').write_text(INPUT_SPEC)
        (proof / 'WeightedChain.lean').write_text(retained_lean(6, 0, 0, body=(
            '  have hop : AffinityEngine.RawTerminal.source.outputs[0]? = some 6 := by decide\n'
            '  rw [hop]\n'
            '  simp only [Option.map_some]\n'
            '  by_cases h : AffinityEngine.RawTerminal.source.denote i 6\n'
            '  all_goals simp [h, AffinityEngine.WeightedTraceGeneric.total]\n')))
        # The row root carries the *real*, unapproved-axiom dependency and the
        # entry theorem that uses it.
        (rows / 'Dep.lean').write_text(
            'axiom Unapproved : False\ntheorem dep : True := False.elim Unapproved\n')
        (proof / 'End2End.lean').write_text(
            'import WeightedChain\nimport InputSpec\nimport Dep\n'
            'namespace AffinityEngine.End2End\n'
            'theorem mult (i : Nat → Bool) :\n'
            + ENTRY_CONCL.format(order=0, bit=0) + ' := by\n'
            '  exact (fun _ : True => AffinityEngine.WeightedChain.retained i) dep\n'
            '#print axioms mult\nend AffinityEngine.End2End\n')
        # Compile a *benign* Dep into a stale object placed in the first root.
        (stale / 'Dep.lean').write_text('theorem dep : True := trivial\n')
        subprocess.run([str(self.lean), '-R', str(stale), '-o', str(stale / 'Dep.olean'),
                        str(stale / 'Dep.lean')], check=True)
        shutil.copyfile(stale / 'Dep.olean', proof / 'Dep.olean')
        (self.tmp / 'raw.aig').write_bytes(AND_RAW)
        spec = toy_spec()
        (self.tmp / 'spec.json').write_text(json.dumps(spec, sort_keys=True, separators=(',', ':')))
        (self.tmp / 'schema.json').write_text(json.dumps(SCHEMA))
        raw_sha = self.sha(self.tmp / 'raw.aig')
        manifest = {
            'source_sha256': raw_sha, 'raw_sha256': raw_sha,
            'spec_sha256': self.sha(self.tmp / 'spec.json'), 'spec_version': 1,
            'input_widths': [1, 1], 'product_bit': 0, 'output_index': 0,
            'entry': str(proof / 'End2End.lean'), 'roots': [str(proof), str(rows)],
            'audit_theorem': 'AffinityEngine.End2End.mult',
            'status': 'sources_generated_not_audited',
        }
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        self.policy = POLICY
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('Unapproved' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    # ---- index contract (the D5 blocker) ----------------------------------

    def test_signed_audit_index_conforms_to_frozen_contract(self):
        sys.path.insert(0, str(REPO / 'tests' / 'schema'))
        sys.path.insert(0, str(REPO / 'search'))
        from validator import validate_audit_index
        self.build_bundle()
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        validate_audit_index(index, manifest=manifest)

    # ---- strict identity / specification (the re-audit's §1.2 gaps) --------

    def test_rejects_missing_manifest_spec_version(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('spec_version', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('spec_version' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_missing_manifest_raw_sha256(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('raw_sha256', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw_sha256' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_missing_manifest_source_sha256(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('source_sha256', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('source_sha256' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_noninteger_manifest_c_width(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(c_width='bad'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('c_width' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_noninteger_manifest_input_widths(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(input_widths=[1, 1, False]))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('input_widths' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_conflicting_aggregate_theorem(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(
            aggregate_theorem='AffinityEngine.End2End.other'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('aggregate_theorem' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_null_aggregate_theorem(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(aggregate_theorem=None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('aggregate_theorem' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_embedded_spec_disagreement(self):
        def mutate(manifest):
            manifest['spec'] = toy_spec(result_bit=1)
        self.build_bundle(manifest_mutate=mutate)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('embedded specification' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_spec_with_assumed_base_and_null_width(self):
        spec = toy_spec()
        spec['result_width'] = None
        spec['base'] = toy_spec()
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('null' in r or 'unexpected member' in r
                            for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_primary_input_bit_with_extra_member(self):
        spec = toy_spec()
        spec['a']['bits'][0]['value'] = 1
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('unexpected member' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))

    def test_rejects_noncanonical_specification(self):
        self.build_bundle()
        spec = json.loads((self.tmp / 'spec.json').read_text())
        (self.tmp / 'spec.json').write_text(json.dumps(spec, indent=2))
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = self.sha(self.tmp / 'spec.json')
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('canonical' in r for r in index['blocked'].get('reasons', [])),
                        index['blocked'].get('reasons', []))


# The re-audit's private/public collision theorem, rebuilt on the new toy.
COLLISION_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'import Child\n'
    'axiom Foo._native.native_decide.ax_1_1 : False\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    + CONCL.format(order=0, bit=0) + ' := by\n'
    '  exact (fun _ : 1+2=3 => False.elim Foo._native.native_decide.ax_1_1) good\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)


if __name__ == '__main__':
    unittest.main()
