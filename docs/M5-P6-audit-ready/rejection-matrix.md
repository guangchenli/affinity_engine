# M5 P6 rejection matrix (B1 / B2 / B3 / arithmetic)

Rejection evidence for the M4 re-audit boundaries, re-run on the candidate. Each
row lists the mutation, the expected verdict, the command and the observed
evidence. The cheap (Lean-free) rows are part of the non-gated suite; the
certified rows are gated replays run in this pass.

## B1 — aggregate attribution

| Mutation | Expected | Command / evidence |
| --- | --- | --- |
| Changed circuit + synchronised raw identity | reject | `tests.test_m4_w17_fixes.AggregateShadowingE2ETest.test_changed_circuit_without_shadow_is_refused` → ok (`g2_w17_e2e.log`) |
| Smuggled `AffinityEngine.Word.End2End.ReqSource.source` shadow | reject (`AE_AGGREGATE_NAMESPACE_SHADOW`) | `...AggregateShadowingE2ETest.test_smuggled_namespace_shadow_is_refused` → ok |
| Genuine signed full `wordMac` | accept + audited | `...AggregateShadowingE2ETest.test_genuine_word_is_audited` → ok |
| Duplicated spec source root (first root shadows second) | reject | `tests.test_m4_w14_b3b1.ShadowingRootE2ETest.test_duplicated_spec_root_is_refused` → ok (`g2_w14_e2e.log`) |
| Shadowing duplicate logical module under ordered roots | reject (`resolves to`) | `...DuplicateResolutionTest.test_shadowing_duplicate_is_refused`, `...BuilderDuplicateResolutionTest.test_shadowed_module_fails_the_build` → ok (`g2_b1b2b3.log`) |
| Resolved-path content differs from requested regeneration | reject (`different specification`) | `...BindResolvedSourceTest.test_resolved_wrong_source_is_refused` → ok |
| Rebuild compiled a different source than verified | reject | `...RebuiltSourceHashTest.test_mismatched_rebuild_source_is_refused` → ok |
| Stale olean reused under a relabelled source | reject | `tests.test_m4_w12_fixes.RelabelWithOriginalOleansTest.test_relabelled_sources_with_original_oleans_are_rejected` → ok (`g2_word_batch2.log`) |
| Root-qualification of requested circuit refs | present | `tests.test_m4_w17_fixes.RootQualifyTest.*` → ok |
| Cross-model whole-word aggregation | reject (needs one model) | `g2_word_c3.log` (bit0=radix8, rest=simple → `emit_failed`, `cross-model aggregation is not audited`) |

## B2 — scenario B / W19 conditional identity

| Mutation | Expected | Command / evidence |
| --- | --- | --- |
| Flip embedded signedness / legacy signed impersonation | reject | `tests.test_m4_w19_fixes` non-gated + `tests.test_conditional_end_to_end.test_signed_assume_does_not_prove_an_unsigned_netlist` → ok (`g2_signed.log`) |
| Tamper picks / good chain | reject | `tests.test_conditional_end_to_end.ConditionalTransferTest.*`, `ConditionalEndToEndTest.test_wrong_assumption_*` → ok |
| Replace cofactor file / mismatched assumption | reject | `ConditionalTransferTest.test_transfer_query_refutes_a_mismatched_assumption` → ok |
| Conflicting theorem fields (`audit_theorem` + `aggregate_theorem`) | reject | `tests.test_m4_w19_fixes.ConflictingTheoremFieldsTest.*` → ok (`g2_b1b2b3.log`) |
| Scenario-B assumption not bound to outer status (base/raw/cofactor) | reject | `tests.test_m4_w19_fixes.ScenarioBAssumptionOuterBindingTest.*` → ok |
| Noncanonical `"c": null` (both identity gates + production resume) | reject | `tests.test_m4_w19_fixes.NoncanonicalNullAddendTest.*`, `NullAddendProductionResumeTest.test_null_addend_is_refused_by_production_resume` → ok |
| Wrong assumption is satisfiable and refuted | reject | `ConditionalEndToEndTest.test_wrong_assumption_good_is_satisfiable_and_refuted` → ok |
| Conditional resume identity (AE_F2_REPLAY certified) | accept genuine / reject mixed | `tests.schema.test_f2_bindings.ConditionalResumeIdentityTest` (ran under `g0.schema_f2_replay`) |

## B3 — axiom provenance

| Mutation | Expected | Command / evidence |
| --- | --- | --- |
| Public/private `native_decide` name collision | reject | `tests.test_m4_w14_b3b1.NativeCollisionAuditTest.test_private_public_collision_is_rejected` → ok |
| Hand-written public `_native...ax_1_1 : False` (+ private twin) | reject (`ambiguous`) | `ProvenanceCollisionParsingTest.test_verdict_is_ambiguity_aware` → ok |
| Folded public+private printed tokens | unparsable (reject) | `ProvenanceCollisionParsingTest.test_folded_print_tokens_are_unparsable` → ok |
| Unapproved spaced axiom with report-like theorem type | reject | `tests.test_m4_w16_fixes` / `tests.test_m4_w17_fixes.StructuredAxiomAuditReplayTest.test_spaced_axiom_with_report_like_type_is_rejected` → ok |
| Fabricated `[propext]` in the theorem type | reject | `...test_fabricated_propext_in_type_is_rejected` → ok |
| `sorryAx` / dagger-named axiom | reject | `...test_dagger_named_axiom_is_rejected`; axiom policy `axiom-policy.json` |
| Missing end sentinel / count mismatch / malformed JSON line | reject | `StructuredAxiomParseTest.*` → ok |
| Genuine core `propext`, public/private `native_decide` | accept (audited) | `...test_genuine_core_axiom_is_audited`, `...test_genuine_public_native_decide_is_audited`, `...test_genuine_private_native_decide_is_audited` → ok |
| Policy replacement (`replaced_policy_sha256`) | reject | `tests.schema.test_f2_bindings.AuditIndexBindingTest.test_replaced_policy_sha256_is_rejected` → ok |

## Arithmetic and evidence

| Item | Expected | Command / evidence |
| --- | --- | --- |
| W5 terminal carry | pass | `tests.test_m4_w5_terminal.TerminalCarryAuditTest.test_full_unsigned_sparse_word_bits_all_audit` → ok (`g2_arith_gated.log`) |
| W6 shared DAG | pass | `tests.test_m4_w6_dag.DagCertifiedTest.*` → ok |
| W9 radix8 compact (search + audit) | pass | `tests.test_m4_w9_radix8_compact.Radix8Compact{,Search}AuditTest.*` → ok |
| Fixed signed MAC certificate | pass | `tests.test_fixed_mac_certificate.*` → ok (`g2_m4cert.log`) |
| Signed MAC / signed sparse MAC audits | pass | `tests.test_signed_mac.SignedMacAuditTest.*` → ok (`g2_signed.log`) |
| Whole-word (unsigned/signed/partial/acc-next) | pass | `tests.test_word_end_to_end.*` (observed ok; mac_narrow fixed) |
