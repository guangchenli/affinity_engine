"""Global no-certificate switch (speed-first, trust the SAT solver).

When the environment variable ``AFFINITY_ENGINE_NO_CERT=1`` is set the whole pipeline
runs without producing certificate artifacts:

  * SAT screens call the solver without ``--lrat`` and skip the RUP checker;
    a solver ``UNSAT`` verdict is trusted directly;
  * Lean source generation and the kernel audit are skipped entirely.

Search decisions are otherwise unchanged, so a run closes on the same edges
it would in certified mode, but success means "the solver said UNSAT" rather
than "a checked proof exists". Statuses such as ``rup_checked`` / ``exact_RUP``
therefore mean *solver-trusted, unchecked* in this mode, and the top-level
status records ``cert_mode = "none"``.
"""
import os

ENV = 'AFFINITY_ENGINE_NO_CERT'


def enabled():
    return os.environ.get(ENV) == '1'


def enable():
    os.environ[ENV] = '1'


def mode():
    return 'none' if enabled() else 'lrat'
