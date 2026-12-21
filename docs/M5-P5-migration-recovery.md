# M5 P5 migration and recovery

Scope: M5 plan P5a (call semantics, atomic commit) and P5.1 (workspace commit and
recovery). Implementation: `cpp/include/affinity_engine/detail/workspace.hpp`,
`cpp/src/workspace.cpp`. Tests: `cpp/tests/workspace_test.cpp` (CTest
`workspace_p5_1`), `tests/schema/test_cpp_engine_p5.py`.

## 1. Run directory layout

Every call owns a fresh, exclusive run directory (`RunConfig::workspace`):

```
<workspace>/
  .owner                     # exclusive-create lock (owner tag)
  search/                    # committed search stage
    frontier/                # prepared frontier (copied in; self-contained evidence)
    candidates/candidate-roster.json
    edges/ tail/ terminal/   # receipts, graph.hex, mismatch.cnf, proof.lrat.zst
    stage-manifest.json      # published last
  proof/                     # committed proof stage (generated Lean source)
    original-source.hex
    Run_<leaf>.lean  FreshRawInput.lean  RawTerminal.lean  WeightedChain.lean
    build-manifest.json  stage-manifest.json
  audit/                     # committed audit stage (written by ae-audit)
    AuditCheck.lean  lean-audit.log  index.json  stage-manifest.json
  run-manifest.json          # published after all requested stages commit
```

`RunSession::create` uses `mkdir` (fails if the directory exists) plus an
`O_CREAT|O_EXCL` owner file, so two calls contending for the same output
directory cannot both win; the loser gets a clear `WorkspaceError` and never
deletes the winner's files.

## 2. Commit semantics

- **Search / audit stages** fill a private temporary directory (same
  filesystem) and atomically `rename` it onto the final stage path; the stage
  manifest is written into the temp directory last, so it is atomic with the
  rename.
- **Proof stage** is committed *in place*: the ported emitters embed their final
  absolute paths (`include_str "<out>/original-source.hex"`,
  `<evidence>/graph.hex`), so the modules are written directly into the final
  `proof/` directory — each *file* is still written via a sibling `.part` file
  and an atomic `rename` — and the stage manifest is published last.  This keeps
  the generated `include_str`/manifest paths pointing at the final files
  (P5.1).
- **Individual files** are always written atomically (temp `.part` + rename), so
  a crash or a disk-full failure mid-write cannot leave a short file that later
  looks like a valid leaf.

## 3. Stage manifest and run manifest

`stage-manifest.json` records, per file, the forward-slash relative path, byte
length and SHA-256, plus the original request identity (`raw_sha256`,
`spec_sha256`, `spec_version`), the certificate mode, and the producer version
(`AFFINITY_ENGINE_VERSION_STRING`). `run-manifest.json` aggregates every
committed stage, prefixing the relative paths with the stage name, and
cross-checks that no stage was produced for a different request
(`publish_run_manifest` rejects an identity mismatch).

## 4. Recovery

`verify_stage(run_dir, stage)` re-reads the stage manifest and compares every
listed file by length and SHA-256; a missing, truncated or tampered file raises
`WorkspaceError`. Recovery never trusts a stage whose manifest is absent
(a crash leaves a partial final directory with **no** manifest). To regenerate
into an existing run, open with `recover=true`; `begin_stage` then replaces a
committed stage (`atomic replace`) only when the evidence re-verifies. When the
run root moves, regenerate from the verified evidence rather than copying (the
generated `include_str` paths would otherwise point at the old root).

## 5. Fault-injection matrix (P5.1)

| Injection point | Expected reopening result | Mechanism / test |
| --- | --- | --- |
| Disk full / failed write while writing an LRAT/`.lrat.zst` | the partial file never becomes a valid leaf; the failing stage and reason are kept; the temp directory is cleaned | atomic `.part`+rename; `StageWriter::write` throws `WorkspaceError`; destructor `discard()` removes the temp dir. `test_disk_full_partial` |
| Cancelled during proof generation (after search) | the committed search evidence is reused; retry in a fresh proof directory; any tampered referenced input/evidence is rejected | `run_carry_search`/emit poll `RunControl`; on cancel the stage is `discard()`ed and `Error{Stage::Cancelled}` returned with no success marker. `test_cancel_no_marker`; Engine test `search`/`prove` cancellation |
| An old directory has a successful index but this run's Lean build fails | only *this* build's index, bound to this request and entry theorem, counts; the old result cannot make this run pass | fresh exclusive run directory; `ae-audit` writes its own `index.json`; `verify_stage` refuses a stage without this run's manifest. `test_old_index_not_reused` |
| Two calls contend for the same output directory | only one wins the write; the other returns a clear error; neither cleans the other's files | `RunSession::create` (`mkdir` + `O_EXCL` owner); loser gets `WorkspaceError`. `test_exclusive_run` |

## 6. Call semantics (P5a)

- Opaque session (`Engine` pImpl) and value types hide the implementation; the
  public headers carry no third-party type.
- Budget, concurrency (`Budget.jobs`/`cpus`), workspace, recovery and certificate
  mode are passed explicitly per call. There is no process-level exit, no
  `chdir` and no mutable global configuration in the library.
- Cancellation is a `CancelToken`; a cancelled or timed-out stage commits
  nothing, so no success marker is produced.
- One deadline is shared across `search` and `emit` inside `prove_unaudited`.
