import io
import random
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from p63_cold_sign_tail import normalize_weighted_frontier, modular_signature
from p63_screen_rup import check
from carry_edges import Carry, delta
from carry_refine import implied

class ColdSearch(unittest.TestCase):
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
