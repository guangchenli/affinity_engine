#!/usr/bin/env python3
"""Check the positive-hint RUP subset of textual LRAT (discovery screening)."""
import sys

def units_conflict(candidate, hints, db):
    assumed = {-v for v in candidate}
    if any(-v in assumed for v in assumed):
        return True
    for hint in hints:
        if hint <= 0 or hint not in db:
            return False
        clause = db[hint]
        if assumed.intersection(clause):
            return False
        left = {v for v in clause if -v not in assumed}
        if not left:
            return True
        if len(left) != 1:
            return False
        assumed.update(left)
    return False

def check(path, proof):
    db = {}
    with open(path) as src:
        clauses = []
        count = maxvar = None
        for line in src:
            fields = line.split()
            if not fields or fields[0] == "c":
                continue
            if fields[0] == "p":
                if len(fields) != 4 or fields[1] != "cnf" or count is not None:
                    return False
                maxvar, count = map(int, fields[2:])
                if min(maxvar, count) < 0:
                    return False
                continue
            for n in map(int, fields):
                if n == 0:
                    db[len(db)+1] = frozenset(clauses)
                    clauses.clear()
                elif maxvar is None or abs(n) > maxvar:
                    return False
                else:
                    clauses.append(n)
        if clauses or count != len(db):
            return False
        if frozenset() in db.values():
            return True
    last = len(db)
    for line in proof:
        t = line.split()
        if not t or t[0] == "c":
            continue
        cid = int(t[0])
        if len(t) < 2 or t[-1] != '0':
            return False
        if t[1] == 'd':
            for d in t[2:-1]:
                db.pop(int(d), None)
            continue
        t = list(map(int, t[1:]))
        end = t.index(0)
        candidate, hints = frozenset(t[:end]), t[end+1:-1]
        if cid <= last or not units_conflict(candidate, hints, db):
            return False
        if not candidate:
            return True
        db[cid] = candidate
        last = cid
    return False

if __name__ == '__main__':
    try:
        ok = len(sys.argv)==2 and check(sys.argv[1], sys.stdin)
    except (ValueError, IndexError):
        ok = False
    if ok:
        print("VERIFIED RUP UNSAT")
    raise SystemExit(0 if ok else 1)
