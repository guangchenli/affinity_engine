#!/usr/bin/env python3
"""Materialise the trusted AEAudit support + request module for the Python
reference generator (M5 D8, design §2/§3; D6 audit §3.4).

The reference generator ``prepare_lean.py`` emits interface-v3 proof sources
that import ``AEAudit.Request``/``AEAudit.Finish`` and the fixed arithmetic
support (``BoothMathSign``/``PartialProductModels``/``SignedArithmetic``), but
it neither generates the auditor-owned request module nor compiles the trusted
support.  The frozen ``lean_build_graph.py`` can only compile and audit those
sources when the modules are resolvable on ``LEAN_PATH``.

This helper reproduces the auditor's *data-only* request encoding from the two
trusted byte strings (raw AIG + canonical specification), materialises it and
the fixed arithmetic support into a private directory, and compiles them so the
reference pipeline can actually audit a v3 entry without changing the frozen
reader's decision logic.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from aigio import read  # noqa: E402

SUPPORT_MODULES = [
    "BoothMathSign", "PartialProductModels", "SignedArithmetic",
    "AEAudit/Semantics", "AEAudit/Finish",
]


def aig_literal(raw_path):
    n, gates, outputs = read(Path(raw_path))
    ands = ", ".join("(%d, %d)" % (x, y) for x, y in gates)
    outs = ", ".join(str(o) for o in outputs)
    return ("{ ninputs := %d, ands := #[%s], outputs := #[%s], aBits := #[], bBits := #[] }"
            % (n, ands, outs))


def _operand_body(op):
    bits = []
    for bit in op["bits"]:
        if bit["kind"] == "pi":
            bits.append("AEAudit.Bit.pi %d" % bit["index"])
        else:
            bits.append("AEAudit.Bit.const %s" % ("true" if bit["value"] else "false"))
    return ("{ signed := %s, width := %d, bits := [%s] }"
            % ("true" if op["signed"] else "false", op["width"], ", ".join(bits)))


def request_name(raw_bytes, spec_obj):
    canon = json.dumps(spec_obj, sort_keys=True, separators=(",", ":")).encode()
    return "r_" + hashlib.sha256(raw_bytes).hexdigest() + "_" + hashlib.sha256(canon).hexdigest()


def request_source(raw_path, spec_obj):
    """The data-only ``AEAudit.Request`` module the entry references."""
    raw_bytes = Path(raw_path).read_bytes()
    name = request_name(raw_bytes, spec_obj)
    a = _operand_body(spec_obj["a"])
    b = _operand_body(spec_obj["b"])
    c = "some " + _operand_body(spec_obj["c"]) if "c" in spec_obj else "none"
    return ("import AEAudit.Semantics\n\n"
            "namespace AEAudit.Request\n\n"
            "def %s : AEAudit.Request :=\n"
            "  { graph := (%s : PacSat.Aig),\n"
            "    resultWidth := %d,\n"
            "    resultBit := %d,\n"
            "    outputIndex := %d,\n"
            "    a := %s,\n"
            "    b := %s,\n"
            "    c := %s }\n\n"
            "end AEAudit.Request\n"
            % (name, aig_literal(raw_path), spec_obj["result_width"], spec_obj["result_bit"],
               spec_obj["output_index"], a, b, c))


def _compile(lean, root, module, lean_path):
    src = Path(root) / (module + ".lean")
    olean = Path(root) / (module + ".olean")
    olean.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["LEAN_PATH"] = str(root) + (":" + ":".join(str(p) for p in lean_path) if lean_path else "")
    subprocess.run([str(lean), "-R", str(root), "-o", str(olean), str(src)],
                   check=True, env=env)


def materialise(raw_path, spec_obj, out_dir, lean, lean_paths, trusted_lean):
    """Write + compile the request module and fixed support into ``out_dir``.

    Returns ``out_dir`` (a ``LEAN_PATH`` entry for the frozen reader)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    trusted = Path(trusted_lean)
    for module in SUPPORT_MODULES:
        src = trusted / (module + ".lean")
        dst = out_dir / (module + ".lean")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    (out_dir / "AEAudit" / "Request.lean").write_text(request_source(raw_path, spec_obj))
    for module in SUPPORT_MODULES:
        _compile(lean, out_dir, module, lean_paths)
    _compile(lean, out_dir, "AEAudit/Request", lean_paths)
    return out_dir


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("raw", type=Path)
    p.add_argument("spec", type=Path, help="canonical InputSpec JSON")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--lean", type=Path, required=True)
    p.add_argument("--lean-path", type=Path, action="append", default=[])
    p.add_argument("--trusted-lean", type=Path, default=HERE.parent / "audit" / "lean")
    a = p.parse_args()
    spec = json.loads(a.spec.read_text())
    materialise(a.raw, spec, a.out, a.lean, a.lean_path, a.trusted_lean)
    print(a.out)


if __name__ == "__main__":
    main()
