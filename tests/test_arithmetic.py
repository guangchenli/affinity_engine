import io
import os
import random
import signal
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock
from aigio import Builder
from sign_tail import normalize_weighted_frontier, modular_signature
from screen_rup import check
from carry_edges import Carry, Rewriter, carry_groups, delta, recover_group_expression, run_solver
from carry_refine import implied
from certify_sparse_carry import dimacs

class SearchArithmeticTests(unittest.TestCase):
    def test_modular_affine_normalization(self):
        rng=random.Random(417)
        for w in (2,7,16,64,127):
            for _ in range(30):
                a=Counter()
                for _ in range(70):
                    a[rng.randrange(w),rng.randrange(40)]+=1+rng.randrange(8)
                b=normalize_weighted_frontier(a,w)
                self.assertEqual(modular_signature(a,w),modular_signature(b,w))

    def test_signed_carry_window(self):
        src=Carry(2,-1,1,((2,1),(4,2)))
        dst=Carry(4,1,0,((6,-1),))
        cells=[(0,2,1),(2,6,2),(3,3,1)]
        R=delta(src,dst,cells)
        for i in range(8):
            def v(l):
                return ((i>>(l//2-1))&1)^(l&1) if l>=2 else l
            real=src.offset+sum(k*v(l)for l,k in src.terms)
            real+=sum((1<<(c-src.cut))*k*v(l) for c,l,k in cells if src.cut<=c<dst.cut)
            real-= (1<<(dst.cut-src.cut))*(dst.offset+sum(k*v(l)for l,k in dst.terms))
            self.assertEqual(real,sum(k if l==-1 else k*v(l) for l,k in R.items()))

    def test_unit_guard(self):
        # z = x ∧ y. z implies x and y, but ¬z does not identify either input.
        values,trail,bad=implied([(4,2)],2,6)
        self.assertFalse(bad);self.assertEqual(values,{0:0,1:1,2:1,3:1})
        values,trail,bad=implied([(4,2)],2,7)
        self.assertFalse(bad);self.assertEqual(values,{0:0,3:0})

    def test_recovers_operands_across_two_carry_groups(self):
        builder = Builder(6)
        incoming = builder.land(2, 4)
        carry = incoming
        operands = ((6, 8), (10, 12))
        columns = []
        for k, (left, right) in enumerate(operands):
            propagate = builder.lor(left, right)
            generate = builder.land(left, right)
            carry = builder.land(generate ^ 1, builder.land(propagate, carry ^ 1) ^ 1)
            columns.extend(((k, left, 1), (k, right, 1)))
        source = Carry(0, 1, 0, ((incoming, -1),))
        dest = Carry(2, 1, 0, ((carry, -1),))
        group, = carry_groups(builder.n, builder.gates, source, dest)
        self.assertEqual(group[:2], (incoming, carry))
        initial = delta(source, dest, columns)
        reduced, scale, moves, pins, required = recover_group_expression(
            builder.n, builder.gates, initial, group, Rewriter([]))
        self.assertEqual((reduced, scale, moves), (initial, 1, ()))
        self.assertEqual(pins, {incoming // 2, 3, 4, 5, 6})
        self.assertEqual(required, set())

    def test_cut_cnf_retains_residual_gate_definitions(self):
        builder = Builder(3)
        residual = builder.land(2, 4)
        root = builder.land(6, residual)
        _, cut = dimacs(builder.gates, builder.n, root, {residual // 2})
        _, restored = dimacs(builder.gates, builder.n, root, {residual // 2}, {residual // 2})
        self.assertEqual(cut, [root // 2])
        self.assertEqual(restored, [residual // 2, root // 2])

    def test_solver_retries_when_lrat_reaches_file_limit(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'AFFINITY_ENGINE_NO_CERT':'0'}), \
                mock.patch('carry_edges.subprocess.run') as invoke:
            here=Path(d)
            (here/'mismatch.cnf').write_text('p cnf 1 1\n1 0\n')
            calls=[]
            def run(call,**kwargs):
                calls.append(call)
                if call[0]=='bash':
                    (here/'proof.lrat').write_text('proof\n')
                    rc=-signal.SIGXFSZ if len([c for c in calls if c[0]=='bash'])==1 else 20
                    return mock.Mock(returncode=rc)
                return mock.Mock(returncode=0)
            invoke.side_effect=run
            self.assertEqual(run_solver(Path('/bin/true'),Path('/bin/true'),here,1,64),'rup_checked')
            solver_calls=[c for c in calls if c[0]=='bash']
            self.assertEqual(len(solver_calls),2)
            self.assertEqual([c[4] for c in solver_calls],['65536','524288'])

    def test_solver_does_not_retry_an_unrelated_error(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'AFFINITY_ENGINE_NO_CERT':'0'}), \
                mock.patch('carry_edges.subprocess.run') as invoke:
            here=Path(d)
            (here/'mismatch.cnf').write_text('p cnf 1 1\n1 0\n')
            def run(call,**kwargs):
                (here/'proof.lrat').write_text('partial\n')
                return mock.Mock(returncode=1)
            invoke.side_effect=run
            self.assertEqual(run_solver(Path('/bin/true'),Path('/bin/true'),here,1,64),'solver_no_verdict')
            self.assertEqual(invoke.call_count,1)
            self.assertFalse((here/'proof.lrat').exists())

    def test_solver_timeout_removes_partial_proof(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'AFFINITY_ENGINE_NO_CERT':'0'}), \
                mock.patch('carry_edges.subprocess.run') as invoke:
            here=Path(d)
            (here/'mismatch.cnf').write_text('p cnf 1 1\n1 0\n')
            def run(call,**kwargs):
                (here/'proof.lrat').write_text('partial\n')
                raise subprocess.TimeoutExpired(call,kwargs['timeout'])
            invoke.side_effect=run
            self.assertEqual(run_solver(Path('/bin/true'),Path('/bin/true'),here,1,64),'timeout')
            self.assertFalse((here/'proof.lrat').exists())

    def test_rup_screen_requires_derivation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.cnf'
            p.write_text("p cnf 1 2\n1 0\n-1 0\n")
            self.assertTrue(check(p,io.StringIO("3 0 1 2 0\n")))
            self.assertFalse(check(p,io.StringIO("3 0 1 0\n")))
            self.assertFalse(check(p,io.StringIO("3 0 7 0\n")))
            self.assertFalse(check(p,io.StringIO("3 0 1 2\n")))
            p.write_text("p cnf 1 1\n1 0\n")
            self.assertFalse(check(p,io.StringIO("2 0 1 0\n")))

if __name__=='__main__':unittest.main()
