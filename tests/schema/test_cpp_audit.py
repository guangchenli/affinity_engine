"""Out-of-library auditor tests (M5 P5c, hardened by the M5 fix-audit line).

Builds a self-contained toy Lean bundle (Lean core only, no PacSat/Mathlib) whose
naming mirrors the ported proof emitters, then checks that ae-audit:

  * issues independently_audited=true only when the generated theorem
    type-checks against the auditor's own reconstructed proposition (whose
    result bit/output index come from the *trusted specification*), the manifest
    agrees, and the axiom set is inside the frozen policy;
  * rejects a weakened proposition (the spec bit is really used);
  * rejects an identity mismatch (a specification the manifest did not bind);
  * rejects a forbidden axiom (sorryAx);
  * rejects every native_decide forgery the Python auditor already rejects:
    a hand-written ``…ax_1_1 : False`` with no real parent (missing provenance),
    a name outside the frozen regex (``…ax_1_1_extra``), an explicit ``✝``
    collision (``«propext✝»``), a public/private collision that folds onto one
    user name, and a replaced/weakened axiom policy;
  * accepts a genuine ``by native_decide`` (public and private) proof;
  * binds each compiled source file's sha256 into the audit output.

The real foundation (PacSat + Mathlib) is not built in every worktree, so the
auditor's machinery is exercised on the toy bundle; the same binary is pointed at
the real generated sources when the toolchain is installed.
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
from aigio import Builder  # noqa: E402

TOY_SOURCES = {
    'FreshRawInput.lean': (
        'namespace AffinityEngine.FreshRawInput\n'
        'def F : Nat := 0\n'
        'def frontier : Nat := 0\n'
        'end AffinityEngine.FreshRawInput\n'
    ),
    'WeightedTraceGeneric.lean': (
        'namespace AffinityEngine.WeightedTraceGeneric\n'
        'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := 1\n'
        'end AffinityEngine.WeightedTraceGeneric\n'
    ),
    'RawTerminal.lean': (
        'namespace AffinityEngine.RawTerminal\n'
        'structure Source where\n'
        '  outputs : Array Nat\n'
        '  denote : (Nat → Bool) → Nat → Bool\n'
        'def den (_ : Nat → Bool) (_ : Nat) : Bool := true\n'
        'def source : Source := { outputs := #[0], denote := den }\n'
        'end AffinityEngine.RawTerminal\n'
    ),
    # The entry result module.  In the real emitter ``product``/``result``/
    # ``resultNat`` are the arithmetic the end-to-end theorem speaks about; the
    # auditor fixes which one by the trusted specification.  The toy makes all
    # three definitionally equal to the weighted total so an end-to-end theorem
    # can be derived from the weighted-chain sub-chain for any result bit.
    'InputSpec.lean': (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'namespace AffinityEngine.InputSpec\n'
        'def product (i : Nat → Bool) : Nat :=\n'
        '  AffinityEngine.WeightedTraceGeneric.total AffinityEngine.FreshRawInput.F i\n'
        '    AffinityEngine.FreshRawInput.frontier\n'
        'def result (i : Nat → Bool) : Nat := product i\n'
        'def resultNat (i : Nat → Bool) : Nat := product i\n'
        'end AffinityEngine.InputSpec\n'
    ),
}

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



def good_theorem(body='  rfl\n'):
    return (
        'import FreshRawInput\n'
        'import WeightedTraceGeneric\n'
        'import RawTerminal\n'
        'namespace AffinityEngine.WeightedChain\n'
        'theorem retained (i : Nat → Bool) :\n'
        + CONCL.format(order=0, bit=0) + ' := by\n'
        '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
        '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
        '  rw [show AffinityEngine.WeightedTraceGeneric.total '
        'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 '
        'from rfl]\n'
        + body +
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


GOOD_THEOREM = good_theorem()


def entry_theorem(bit=0, order=0, body='  exact AffinityEngine.WeightedChain.retained i\n',
                  prelude=''):
    """The end-to-end entry theorem the manifest asks to be audited.

    It speaks about the entry result module (``InputSpec.product``), not the
    weighted-chain sub-chain, and is derived from ``retained`` so the sub-chain's
    complete dependency set flows into the audited theorem.
    """
    return (
        'import WeightedChain\n'
        'import InputSpec\n'
        + prelude
        + 'namespace AffinityEngine.End2End\n'
        'theorem mult (i : Nat → Bool) :\n'
        + ENTRY_CONCL.format(order=order, bit=bit) + ' := by\n'
        + body
        + '#print axioms mult\n'
        'end AffinityEngine.End2End\n'
    )


def entry_from_axiom(stub='Unapproved', bit=0, order=0):
    """An entry theorem with the correct *type* but an unapproved axiom: the
    type-check succeeds and the complete axiom audit must still refuse it."""
    return entry_theorem(bit, order, body=f'  exact False.elim {stub}\n',
                         prelude=f'axiom {stub} : False\n')


GOOD_ENTRY = entry_theorem()

# A genuine native_decide proof: a closed lemma whose native stub the entry
# theorem actually uses.
NATIVE_GOOD_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'theorem totalOne : AffinityEngine.WeightedTraceGeneric.total 0 '
    '(fun _ => false) 0 = 1 := by native_decide\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    + CONCL.format(order=0, bit=0) + ' := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  have h : AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 1 := totalOne\n'
    '  rw [h]\n'
    '  rfl\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)

# The re-audit's private/public collision: a genuine private native stub and a
# hand-written public axiom that fold onto the same printed user name.
COLLISION_CHILD = (
    'private theorem Foo : 1 + 2 = 3 := by native_decide\n'
    'theorem good : 1 + 2 = 3 := Foo\n'
)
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
# ``OR`` and ``constant zero`` realise a different circuit and must be refused
# even though their digests match the (producer-controlled) manifest.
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

# The signed toy keeps the entry conclusion at result_bit 3, so the weighted
# total must carry bit 3 (total = 8); the entry theorem is then a plain ``rfl``.
SIGNED_TOY_SOURCES = dict(TOY_SOURCES)
SIGNED_TOY_SOURCES['WeightedTraceGeneric.lean'] = (
    'namespace AffinityEngine.WeightedTraceGeneric\n'
    'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := 8\n'
    'end AffinityEngine.WeightedTraceGeneric\n'
)
SIGNED_THEOREM = (
    'import FreshRawInput\n'
    'import WeightedTraceGeneric\n'
    'import RawTerminal\n'
    'namespace AffinityEngine.WeightedChain\n'
    'theorem retained (i : Nat → Bool) :\n'
    + CONCL.format(order=0, bit=3) + ' := by\n'
    '  rw [show (AffinityEngine.RawTerminal.source.outputs[0]?).map '
    '(AffinityEngine.RawTerminal.source.denote i) = some true from rfl]\n'
    '  rw [show AffinityEngine.WeightedTraceGeneric.total '
    'AffinityEngine.FreshRawInput.F i AffinityEngine.FreshRawInput.frontier = 8 from rfl]\n'
    '  rfl\n'
    '#print axioms retained\n'
    'end AffinityEngine.WeightedChain\n'
)


def build_truth_aig(n_inputs, tables):
    """AIGER bytes for one or more Boolean outputs given by truth tables.

    Single-input AND gates with complemented literals only (De Morgan for OR),
    so the auditor's own AIGER parser/evaluator is exercised on a non-trivial
    circuit.  All literal deltas stay below 128 for these tiny examples.
    """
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
    """AIGER bytes for bit ``bit`` of ``A*B`` over the given literal operands.

    The array multiplier is summed structurally (not by truth table), so it
    scales to the 13-input regression where a full DNF would be prohibitive.
    """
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
    """13 inputs; differs from ``A*B`` at bit 11 only on ``A = B = 1``.

    The old sampler used the all-zero/all-one anchors plus 256 pseudo-random
    probes and never set the two low operand bits to ``1`` while clearing the
    rest, so it signed this circuit off.
    """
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


def sources_with_total(total):
    src = dict(TOY_SOURCES)
    src['WeightedTraceGeneric.lean'] = (
        'namespace AffinityEngine.WeightedTraceGeneric\n'
        f'def total (_F : Nat) (_i : Nat → Bool) (_n : Nat) : Nat := {total}\n'
        'end AffinityEngine.WeightedTraceGeneric\n'
    )
    return src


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

    def build_bundle(self, theorem=GOOD_THEOREM, product_bit=0, output_index=0,
                     spec=None, extra=None, manifest_mutate=None, policy_mutate=None,
                     raw_bytes=AND_RAW, sources=None, entry=None):
        root = self.tmp / 'root'
        (root).mkdir(parents=True)
        for name, text in (sources or TOY_SOURCES).items():
            (root / name).write_text(text)
        for name, text in (extra or {}).items():
            (root / name).write_text(text)
        (root / 'WeightedChain.lean').write_text(theorem)
        (root / 'End2End.lean').write_text(entry if entry is not None else GOOD_ENTRY)
        (self.tmp / 'raw.aig').write_bytes(raw_bytes)
        spec_obj = spec if spec is not None else toy_spec()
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
        self.assertEqual(index['verified_axioms'], [])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.End2End.mult')
        self.assertEqual(index['subchain']['status'], 'pass')

    def test_genuine_native_decide_is_audited(self):
        self.build_bundle(theorem=NATIVE_GOOD_THEOREM)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])
        prov = index['native_provenance']
        self.assertTrue(prov and all(v == 'ok' for v in prov.values()), prov)

    def test_genuine_private_native_decide_is_audited(self):
        private_native = NATIVE_GOOD_THEOREM.replace('theorem totalOne', 'private theorem totalOne')
        self.build_bundle(theorem=private_native)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['axiom_violations'], [])

    def test_binds_each_compiled_source_hash(self):
        self.build_bundle()
        _, index = self.run_audit()
        artifacts = index['proof_artifacts']
        self.assertIn('entry', artifacts)
        self.assertIn('WeightedChain', artifacts)
        for name in ('FreshRawInput', 'WeightedTraceGeneric', 'RawTerminal', 'InputSpec'):
            self.assertIn(name, artifacts)
            self.assertEqual(len(artifacts[name]['source_sha256']), 64)

    # ---- proposition binding ----------------------------------------------

    def test_rejects_weakened_proposition(self):
        # The spec pins result_bit=1 (and the manifest agrees), so the auditor
        # reconstructs a 2^1 proposition the 2^0 theorem cannot prove.
        self.build_bundle(product_bit=1, output_index=0, spec=toy_spec(result_bit=1))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('type-check' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_spec_manifest_bit_mismatch(self):
        # The report's spec-mismatch probe: the spec says result_bit=5 while the
        # manifest pins product_bit=0.
        self.build_bundle(product_bit=0, output_index=0, spec=toy_spec(result_bit=5))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_bit' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_manifest_output_index_mismatch(self):
        self.build_bundle(output_index=1, spec=toy_spec(output_index=0))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('output_index' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_missing_operand_widths_in_manifest(self):
        def mutate(manifest):
            manifest.pop('input_widths', None)
        self.build_bundle(manifest_mutate=mutate)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('input_widths' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_identity_mismatch(self):
        self.build_bundle()
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = '0' * 64
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('specification' in r for r in index['blocked']['reasons']))

    # ---- trusted raw-AIG circuit semantics (the report's swap blocker) ----

    def test_accepts_raw_matching_spec(self):
        # Positive control: the auditor parses the raw AIG itself and finds it
        # realises the specification (A*B at the low bit), so the bundle audits.
        self.build_bundle(raw_bytes=AND_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])
        self.assertEqual(index['blocked']['reasons'], [])

    def test_rejects_swapped_zero_raw_circuit(self):
        # The re-audit's decisive counterexample: keep the source, specification
        # and theorem (the "old multiplication proof") but swap only the raw AIG
        # for a constant-zero circuit, updating the manifest digest with it.  The
        # independently evaluated raw AIG (0) disagrees with the requested
        # product bit (a0*b0) and the proof must be refused.
        self.build_bundle(raw_bytes=ZERO_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_semantically_different_raw_circuit(self):
        # A circuit that is not the requested one (OR instead of AND) must also
        # be refused; the manifest digest alone cannot bind the semantics.
        self.build_bundle(raw_bytes=OR_RAW)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_accepts_signed_raw_matching_spec(self):
        # The evaluator honours operand signedness: a real 2x2 two's-complement
        # multiplier realises the signed specification (result bit 3) and audits.
        raw = build_truth_aig(4, [_product_table(3, signed=True)])
        self.build_bundle(spec=SIGNED_SPEC, product_bit=3, output_index=0,
                          raw_bytes=raw, sources=SIGNED_TOY_SOURCES,
                          theorem=SIGNED_THEOREM, entry=entry_theorem(bit=3))
        rc, index = self.run_audit()
        self.assertEqual(rc, 0, index)
        self.assertTrue(index['independently_audited'])

    def test_rejects_unsigned_circuit_for_signed_spec(self):
        # The same shape but *unsigned* arithmetic (another circuit) disagrees
        # with the signed specification and is refused.
        raw = build_truth_aig(4, [_product_table(3, signed=False)])
        self.build_bundle(spec=SIGNED_SPEC, product_bit=3, output_index=0,
                          raw_bytes=raw, sources=SIGNED_TOY_SOURCES,
                          theorem=SIGNED_THEOREM, entry=entry_theorem(bit=3))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    # ---- reliable binding: exhaustive / CaDiCaL, never sampling (M5 D2) ----

    def test_rejects_13_input_mismatch_only_at_a_equals_b_equals_one(self):
        # The re-audit's decisive counterexample: a 13-input circuit identical to
        # A*B everywhere except ``A = B = 1``.  The previous >12-input sampler
        # never probed that assignment and signed it off; the exhaustive check
        # must now refuse it.
        self.build_bundle(theorem=bit_theorem(11, 2048), product_bit=11,
                          output_index=0, spec=mult_6x6_spec(11),
                          raw_bytes=wrong_13_input_aig(), sources=sources_with_total(2048),
                          entry=entry_theorem(bit=11))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG output' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_wide_input_mismatch_without_overflow(self):
        # 65 primary inputs: the old evaluator computed ``mask >> 64`` (UBSan).
        # The output is constant 0 while the specification asks for PI0 & PI1;
        # the refusal must come from the CaDiCaL miter, never an overflow.
        b = Builder(65)
        b.land(2, 4)  # an ordinary AIGER circuit; the output itself is constant 0
        self.build_bundle(product_bit=0, output_index=0, spec=UNIT_SPEC_65,
                          raw_bytes=b.encode([0]))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])

    def test_accepts_wide_input_matching_circuit(self):
        # The mirror positive control: a 65-input circuit that really is PI0 & PI1
        # is proven equivalent by the CaDiCaL miter and audits.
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
        # ``n + a`` overflows a signed 64-bit integer in the old header reader;
        # the malformed circuit must be refused without an overflow.
        raw = (b'aig 9999999999 9223372036854775807 0 1 '
               b'9223372036854775807\n0\n\x02\x02')
        self.build_bundle(product_bit=0, output_index=0, spec=UNIT_SPEC_65,
                          raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])

    # ---- axiom provenance (the report's B3 blocker) -----------------------

    def test_rejects_sorry(self):
        self.build_bundle(theorem=good_theorem('  sorry\n'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('sorryAx', index['axiom_violations'])

    def test_rejects_handwritten_native_stub(self):
        # ``…ax_1_1 : False`` matches the frozen regex but has no real parent:
        # the provenance introspection must refuse it (the report's fake_stub).
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('verified origin' in v for v in index['axiom_violations']),
                        index['axiom_violations'])

    def test_rejects_nonconforming_native_stub(self):
        # ``…ax_1_1_extra`` is outside the frozen regex: it is not approved.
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
        self.assertEqual(index['verified_axioms'], [f'propext{DAGGER}'])
        self.assertEqual(index['axiom_violations'], [f'propext{DAGGER}'])

    def test_rejects_private_public_collision(self):
        self.build_bundle(theorem=COLLISION_THEOREM, extra={'Child.lean': COLLISION_CHILD})
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(index['axiom_violations'])
        prov = index['native_provenance']
        self.assertEqual(prov.get('Foo._native.native_decide.ax_1_1'), 'ambiguous')
        self.assertEqual(prov.get('_private.Child.0.Foo._native.native_decide.ax_1_1'), 'ok')

    def test_rejects_same_verdict_collision(self):
        theorem = GOOD_THEOREM.replace('retained', 'plain').replace(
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
        self.assertEqual(index['native_provenance']['Foo._native.native_decide.ax_1_1'],
                         'ambiguous')

    # ---- theorem attribution (the re-audit's §1.3 blocker) -----------------

    def test_rejects_audit_theorem_outside_entry_namespace(self):
        # The auditor must audit the manifest's declared entry theorem, not the
        # schema's sub-chain: pointing ``audit_theorem`` at the (sound) sub-chain
        # ``WeightedChain.retained`` while the schema entry namespace is End2End
        # is refused.
        self.build_bundle(manifest_mutate=lambda m: m.update(
            audit_theorem='AffinityEngine.WeightedChain.retained'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('entry namespace' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_entry_theorem_with_unapproved_axiom(self):
        # The re-audit's tamper: the manifest still requests End2End.mult, but the
        # entry theorem (with the *correct* type) is proven from an unapproved
        # axiom.  The sub-chain is untouched and sound, yet the audit must refuse
        # because it audits the requested entry theorem's complete dependencies.
        self.build_bundle(entry=entry_from_axiom('Unapproved'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('Unapproved', index['axiom_violations'])
        self.assertEqual(index['audit_theorem'], 'AffinityEngine.End2End.mult')

    def test_rejects_entry_theorem_with_wrong_statement(self):
        # A restated entry theorem (``mult : True``) must fail the reconstructed
        # type-check even when the sub-chain is intact.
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
        self.assertTrue(any('type-check' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    # ---- strict trusted-request validation (the re-audit's §1.2) -----------

    def test_rejects_missing_result_width(self):
        spec = toy_spec()
        spec.pop('result_width')
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_width' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_nonnumeric_result_width(self):
        spec = toy_spec()
        spec['result_width'] = '2'
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('result_width' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_unknown_semantics(self):
        self.build_bundle(spec=toy_spec(semantics='other'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('semantics' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_nonnumeric_spec_version(self):
        self.build_bundle(spec=toy_spec(spec_version=True))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('spec_version' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_explicit_null_addend(self):
        spec = toy_spec()
        spec['c'] = None
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('addend' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_conflicting_raw_identity_fields(self):
        # ``raw_sha256`` pinned to all zeros while ``source_sha256`` is correct:
        # mutually conflicting identity fields are refused.
        self.build_bundle(manifest_mutate=lambda m: m.update(raw_sha256='0' * 64))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('conflicting' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])


    def test_rejects_duplicate_entry_module(self):
        other = self.tmp / 'other'
        other.mkdir()
        (other / 'WeightedChain.lean').write_text(evil_theorem('otherAxiom'))
        self.build_bundle(manifest_mutate=lambda m: m['roots'].append(str(other)))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('ambiguous generated module', ' '.join(index['blocked']['reasons']))

    def test_rejects_policy_with_changed_default(self):
        self.build_bundle(policy_mutate=lambda p: p.update(reject_all_other=False))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertIn('policy', ' '.join(index['blocked']['reasons']))

    def test_rejects_replaced_policy(self):
        def weaken(policy):
            policy['native_decide_axiom_pattern'] = '^.*$'
            policy['native_decide_provenance_required'] = False
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1_extra'),
                          policy_mutate=weaken)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_widened_core_axioms(self):
        def widen(policy):
            policy['core_axioms'] = policy['core_axioms'] + ['Evil._native.native_decide.ax_1_1']
        self.build_bundle(theorem=evil_theorem('Evil._native.native_decide.ax_1_1'),
                          policy_mutate=widen)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('policy' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    # ---- strict AIGER structure (the re-audit's malformed-AIGER blockers) --

    def test_rejects_aiger_header_with_trailing_token(self):
        # ``aig 3 2 0 1 1 bad``: the header's trailing non-numeric token used to
        # be silently ignored; the strict header must refuse it.
        self.build_bundle(raw_bytes=b'aig 3 2 0 1 1 bad\n6\n\x02\x02')
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_negative_output_literal(self):
        # ``std::stoull`` folded the negative spelling back onto literal 6; a
        # negative output literal is malformed AIGER and must be refused.
        raw = b'aig 3 2 0 1 1\n-18446744073709551610\n\x02\x02'
        self.build_bundle(raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_oversized_gate_delta(self):
        # An encoded delta wider than 64 bits truncated back onto a valid value
        # (bad first/second fanin checks passed); the 128-bit decoder must refuse
        # the oversized gate delta instead of signing the circuit.
        raw = b'aig 3 2 0 1 1\n6\n\x82' + b'\x80' * 8 + b'\x02\x02'
        self.build_bundle(raw_bytes=raw)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw AIG' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    # ---- strict identity / specification (the re-audit's §1.2 gaps) --------

    def test_rejects_missing_manifest_spec_version(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('spec_version', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('spec_version' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_missing_manifest_raw_sha256(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('raw_sha256', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('raw_sha256' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_missing_manifest_source_sha256(self):
        self.build_bundle(manifest_mutate=lambda m: m.pop('source_sha256', None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('source_sha256' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_noninteger_manifest_c_width(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(c_width='bad'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('c_width' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_noninteger_manifest_input_widths(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(input_widths=[1, 1, False]))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('input_widths' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_conflicting_aggregate_theorem(self):
        # A build manifest names its theorem under ``audit_theorem`` only; a
        # second ``aggregate_theorem`` (here naming a different theorem) is a
        # conflicting theorem field and is refused.
        self.build_bundle(manifest_mutate=lambda m: m.update(
            aggregate_theorem='AffinityEngine.End2End.other'))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('aggregate_theorem' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_null_aggregate_theorem(self):
        self.build_bundle(manifest_mutate=lambda m: m.update(aggregate_theorem=None))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('aggregate_theorem' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_embedded_spec_disagreement(self):
        # A manifest that carries its own ``spec`` for a different result bit
        # must not be able to hide the referenced specification.
        def mutate(manifest):
            embedded = toy_spec(result_bit=1)
            manifest['spec'] = embedded
        self.build_bundle(manifest_mutate=mutate)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('embedded specification' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_spec_with_assumed_base_and_null_width(self):
        # ``result_width: null`` with an assumed ``base`` wrapper used to fold
        # through; both the explicit null and the unexpected member are refused.
        spec = toy_spec()
        spec['result_width'] = None
        spec['base'] = toy_spec()
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('null' in r or 'unexpected member' in r
                            for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_primary_input_bit_with_extra_member(self):
        # A primary-input bit carrying an extra ``value`` is not a valid InputSpec
        # bit source; the strict member set must refuse it.
        spec = toy_spec()
        spec['a']['bits'][0]['value'] = 1
        self.build_bundle(spec=spec)
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('unexpected member' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])

    def test_rejects_noncanonical_specification(self):
        # The identity ``spec_sha256`` is over the canonical bytes; a reformatted
        # (indented) document is a different identity and must be refused even
        # when the manifest records its raw hash.
        self.build_bundle()
        spec = json.loads((self.tmp / 'spec.json').read_text())
        (self.tmp / 'spec.json').write_text(json.dumps(spec, indent=2))
        manifest = json.loads((self.tmp / 'build-manifest.json').read_text())
        manifest['spec_sha256'] = self.sha(self.tmp / 'spec.json')
        (self.tmp / 'build-manifest.json').write_text(json.dumps(manifest))
        rc, index = self.run_audit()
        self.assertEqual(rc, 1, index)
        self.assertFalse(index['independently_audited'])
        self.assertTrue(any('canonical' in r for r in index['blocked']['reasons']),
                        index['blocked']['reasons'])


if __name__ == '__main__':
    unittest.main()
