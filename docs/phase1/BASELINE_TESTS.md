# Phase 1 Baseline Test Suite Report

**Date:** 2026-12-22 (IST)  
**Git HEAD:** `9d8a399`  
**Interpreter:** `.venv/bin/python` (Python 3.14.4, `pytest 9.1.1`)  
**Pytest config:** `addopts = --import-mode=importlib -m "not integration"` ([pytest.ini](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/pytest.ini))  
**Condition:** Captured **before** creating or modifying any Phase 1 code files.

---

## Summary Counts

| Metric | Count | Notes |
| :--- | ---: | :--- |
| **Total Collected** | **5,763** | All non-integration tests under `tests/` |
| **Passed** | **5,620** | Baseline regression anchor — none of these may regress |
| **Failed (Pre-existing)** | **121** | Listed verbatim below |
| **Timed Out >25s (Pre-existing)** | **22** | Includes 1 confirmed lock deadlock (`test_absorption_and_nonblocking_registry`) and 21 slow/hung scheduler/orchestrator/ML endurance tests |
| **Skipped / Errors / Xfailed** | **0** | — |

### Diagnostic Note on Pre-existing Deadlock
Running the monolithic `pytest` command hung indefinitely at test #5374 (`tests/trading/test_microstructure_engine.py::test_absorption_and_nonblocking_registry`). A `faulthandler` trace confirmed a pre-existing non-reentrant `threading.Lock()` deadlock in `prediction_engine/lob_logger.py` (`get_global_lob_logger()` holds `_GLOBAL_LOB_LOCK` while calling `get_global_lob_health_monitor()`, which tries to acquire `_GLOBAL_LOB_LOCK`). To obtain the complete baseline without modifying pre-existing code prematurely, tests were executed via directory batches with a 90s batch / 45s file / 25s nodeid timeout.

---

## Pre-existing Failures (121)

- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_pipeline_returns_training_dataset`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_exposes_aligned_causal_strategy_context`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_dataset_has_exact_feature_schema`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_has_one_label_per_training_row`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_labels_are_canonical_three_class_target`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_does_not_require_phase8_strategy`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_excludes_unconstructable_candidate_rows`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_does_not_put_future_metadata_into_training_data`
- `FAILED tests/datasets/test_phase9_pipeline.py::test_phase9_identifiers_are_timezone_aware`
- `FAILED tests/desktop/test_conversation_interface.py::TestDesktopServerHttpEndpoints::test_post_chat_turn_removed_returns_404`
- `FAILED tests/desktop/test_live_market_data_synchronization.py::test_html_contains_all_overview_card_ids_and_dynamic_dom_updates`
- `FAILED tests/desktop/test_prospective_api.py::test_prospective_api_endpoints`
- `FAILED tests/desktop/test_snapshot_bridge.py::test_09_existing_chat_and_health_endpoints_continue_to_work`
- `FAILED tests/desktop/test_stock_details_symbol_switching_sync.py::TestSymbolSwitchingSynchronizationDefectAndFix::test_original_defect_reproduction_in_node`
- `FAILED tests/desktop/test_stock_details_workspace.py::TestStockDetailsHtmlComponents::test_streamlined_overview_grid_css_responsiveness`
- `FAILED tests/desktop/test_stock_details_workspace.py::TestCandleChartRemovalAndBackendPreservation::test_all_five_timeframes_remain_available_internally`
- `FAILED tests/desktop/test_stock_details_workspace.py::TestCandleChartRemovalAndBackendPreservation::test_technical_indicator_calculations_unaffected`
- `FAILED tests/desktop/test_trade_decision_and_news_risk_remediation.py::TestTradeDecisionAndNewsRiskRemediation::test_fix_1_confirmed_setup_preserves_genuine_entry_zone`
- `FAILED tests/desktop/test_trade_decision_and_news_risk_remediation.py::TestTradeDecisionAndNewsRiskRemediation::test_fix_4_uniform_m3_news_risk_gate_evaluation_without_hardcoded_symbol`
- `FAILED tests/desktop/test_unified_desktop_shell.py::TestUnifiedDesktopApplication::test_unified_application_view_order_and_counts`
- `FAILED tests/desktop/test_unified_desktop_shell.py::TestPaperTradingUIRemoval::test_paper_trading_removed_from_sidebar_and_redirects`
- `FAILED tests/execution/test_backtest_integration_certification.py::test_backtest_integration_certification_passes`
- `FAILED tests/integration/test_phase5_2_49_operational_continuation.py::test_03_block5_settlement_gate_blocked`
- `FAILED tests/integration/test_phase5_2_49_operational_continuation.py::test_04_extended_11_universe_and_expected_bars`
- `FAILED tests/jarvis/test_audio_device_bridge.py::test_http_api_voice_record_lifecycle`
- `FAILED tests/jarvis/test_audio_device_bridge.py::test_http_api_voice_record_cancel`
- `FAILED tests/jarvis/test_audio_device_bridge.py::test_http_api_voice_tts_speak_scrubbing`
- `FAILED tests/jarvis/test_audio_device_bridge.py::test_voice_ui_dom_contracts`
- `FAILED tests/jarvis/test_desktop_voice_intent_loop.py::TestDesktopChatAndVoiceHttpEndpoints::test_http_chat_multi_turn_and_reset`
- `FAILED tests/jarvis/test_minimal_intelligence_loop_phase2.py::TestDesktopEndToEndIntelligenceLoop::test_desktop_chat_endpoints_e2e_flow`
- `FAILED tests/jarvis/test_production_qualification.py::test_qualification_workstream_a_full_composition`
- `FAILED tests/jarvis/test_production_qualification.py::test_qualification_workstream_d_response_latencies`
- `FAILED tests/jarvis/test_stt.py::TestDesktopVoiceHttpEndpoints::test_get_voice_status_endpoint`
- `FAILED tests/jarvis/test_stt.py::TestDesktopVoiceHttpEndpoints::test_post_voice_transcribe_raw_binary_audio`
- `FAILED tests/jarvis/test_stt.py::TestDesktopVoiceHttpEndpoints::test_post_voice_transcribe_json_base64_audio`
- `FAILED tests/jarvis/test_stt.py::TestDesktopHtmlVoiceComponents::test_html_contains_push_to_talk_and_preview_elements`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_get_session_state_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_post_session_start_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_post_session_confirm_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_post_session_interrupt_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_post_session_cancel_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopVoiceSessionHttpEndpoints::test_post_tts_speak_endpoint`
- `FAILED tests/jarvis/test_voice_session.py::TestDesktopHtmlVoiceSessionUI::test_html_contains_session_controls_and_interruption`
- `FAILED tests/live_signal/test_engine.py::test_actionable_signal_reuses_strategy_and_risk_authorities`
- `FAILED tests/ml/test_block4_outcome_processing.py::test_block4_lifecycle_state_is_settled`
- `FAILED tests/ml/test_block5_initialization_and_reconciliation.py::test_block5_lifecycle_state_and_scheduler`
- `FAILED tests/ml/test_block5_prospective_monitoring.py::test_premature_settlement_prevention`
- `FAILED tests/ml/test_block5_prospective_monitoring.py::test_block_unit_independence_invariant`
- `FAILED tests/ml/test_final_probability_discrepancy_reconciliation.py::test_block5_invariants_and_governance`
- `FAILED tests/ml/test_p0_final_audit.py::TestSystemIntegrityAndGovernance::test_scheduler_state_is_b5_awaiting`
- `FAILED tests/ml/test_phase5_2_42_integer_ledger.py::test_block_4_in_progress`
- `FAILED tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_block_4_in_progress`
- `FAILED tests/ml/test_phase5_2_44_block5_prospective_observation.py::test_candle_completeness_and_provenance_tracking`
- `FAILED tests/ml/test_phase5_2_45_block5_coverage_and_reference_audit.py::test_no_live_broker_execution_or_actual_fill_claims`
- `FAILED tests/ml/test_post_audit_block5_governance.py::test_block5_fail_closed_non_settled_status`
- `FAILED tests/ml/test_post_audit_block5_governance.py::test_block5_governance_controls`
- `FAILED tests/ml/test_probability_audit.py::test_block5_invariants_and_governance`
- `FAILED tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_healthy_data_zero_qualified_produces_standby`
- `FAILED tests/nse_universe/test_v1_gates.py::test_v1_hard_gate_report_requires_all_named_gates`
- `FAILED tests/observation/test_controlled_observation_qualification.py::TestObservationDesktopIntegration::test_api_observation_endpoints`
- `FAILED tests/observation/test_controlled_observation_qualification.py::TestObservationDesktopIntegration::test_dashboard_and_api_statistical_consistency`
- `FAILED tests/paper/test_h05_paper_reliability_qualification.py::test_h05_reconcile_full_vs_in_sample_identical_pnl`
- `FAILED tests/paper/test_h05_paper_reliability_qualification.py::test_h05_audit_risk_gating_50_of_50_oos_signals`
- `FAILED tests/paper/test_h05_paper_reliability_qualification.py::test_h05_sequential_vs_independent_partition_accounting`
- `FAILED tests/research/test_risk_capacity_analysis.py::test_resize_counterfactual_can_convert_capacity_rejection_to_fill`
- `FAILED tests/scripts/test_analyze_empirical_paper.py::test_analyze_reports_decision_and_equity_coverage`
- `FAILED tests/scripts/test_analyze_empirical_paper.py::test_analyze_reports_rejection_reason`
- `FAILED tests/signals/test_adapter.py::test_long_decision_becomes_long_candidate`
- `FAILED tests/signals/test_adapter.py::test_short_decision_becomes_short_candidate`
- `FAILED tests/signals/test_candidate.py::test_candidate_config_defaults`
- `FAILED tests/signals/test_candidate_builder.py::test_long_uses_swing_and_atr_constraint`
- `FAILED tests/signals/test_candidate_builder.py::test_long_structure_closer_than_atr_wins`
- `FAILED tests/signals/test_candidate_builder.py::test_long_atr_constraint_closer_than_structure_wins`
- `FAILED tests/signals/test_candidate_builder.py::test_short_uses_swing_and_atr_constraint`
- `FAILED tests/signals/test_candidate_builder.py::test_short_structure_closer_than_atr_wins`
- `FAILED tests/signals/test_candidate_builder.py::test_short_atr_constraint_closer_than_structure_wins`
- `FAILED tests/signals/test_candidate_builder.py::test_long_falls_back_to_support_when_swing_missing`
- `FAILED tests/signals/test_candidate_builder.py::test_short_falls_back_to_resistance_when_swing_missing`
- `FAILED tests/signals/test_candidate_builder.py::test_long_rejects_structure_on_wrong_side`
- `FAILED tests/signals/test_candidate_builder.py::test_short_rejects_structure_on_wrong_side`
- `FAILED tests/signals/test_candidate_builder.py::test_missing_atr_is_rejected`
- `FAILED tests/signals/test_candidate_builder.py::test_candidate_policy_version_is_preserved`
- `FAILED tests/signals/test_candidate_builder.py::test_structural_lookback_selects_matching_support_column`
- `FAILED tests/signals/test_candidate_builder.py::test_structural_lookback_selects_matching_resistance_column`
- `FAILED tests/signals/test_directional.py::test_builds_long_and_short_candidates`
- `FAILED tests/signals/test_directional.py::test_long_stop_uses_structure_and_atr_constraint`
- `FAILED tests/signals/test_directional.py::test_short_stop_uses_structure_and_atr_constraint`
- `FAILED tests/signals/test_directional.py::test_falls_back_to_support_and_resistance`
- `FAILED tests/signals/test_directional.py::test_custom_candidate_config_is_applied`
- `FAILED tests/signals/test_directional.py::test_timestamp_is_preserved`
- `FAILED tests/signals/test_directional.py::test_symbol_is_preserved`
- `FAILED tests/signals/test_directional.py::test_missing_long_structural_reference_is_rejected`
- `FAILED tests/signals/test_directional.py::test_missing_short_structural_reference_is_rejected`
- `FAILED tests/signals/test_directional.py::test_no_future_columns_are_required`
- `FAILED tests/strategy/test_candidate_adapter.py::test_strategy_can_materialize_causal_candidate`
- `FAILED tests/trading/test_m3_news_risk_gate.py::test_build_live_money_decision_blocks_on_news_risk`
- `FAILED tests/trading/test_multi_timeframe_confirmation.py::test_mtf_bullish_alignment_happy_path`
- `FAILED tests/trading/test_multi_timeframe_confirmation.py::test_mtf_vetoes_overextended_rsi`
- `FAILED tests/trading/test_multi_timeframe_confirmation.py::test_mtf_vetoes_conflicting_timeframe_bias`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_1_no_relevant_news`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_2_adverse_company_specific_news`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_3_sector_macroeconomic_warning`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_4_regulatory_hard_block_event`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_5_positive_sentiment_cannot_override_hard_block`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_6_stale_or_unavailable_news_context`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_7_duplicate_syndicated_articles_do_not_inflate_risk`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_8_irrelevant_news_does_not_create_unjustified_block`
- `FAILED tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_9_ambiguous_entity_resolution_prevents_unsupported_block`
- `FAILED tests/trading/test_phase4_10_host_connectivity_and_live_feed.py::test_raj_jarvis_host_and_scheduler_evidence_queries`
- `FAILED tests/trading/test_phase4_11_first_prospective_observation.py::test_raj_jarvis_data_integrity_and_calendar_explanation`
- `FAILED tests/trading/test_phase4_12_dual_tier_and_ip_resolution.py::test_dynamic_egress_ip_detection`
- `FAILED tests/trading/test_phase4_8_prospective_operations.py::test_c9_trade_accounting_and_silent_soak`
- `FAILED tests/trading/test_phase4_8_prospective_operations.py::test_raj_jarvis_queries_with_persisted_evidence`
- `FAILED tests/trading/test_phase4_8_prospective_operations.py::test_raj_jarvis_trading_assistant_tool_integration`
- `FAILED tests/trading/test_phase4_9_live_shadow_operations.py::test_raj_jarvis_shadow_queries_use_persisted_evidence`
- `FAILED tests/v1_signal/test_contracts.py::test_builds_buy_contract_with_trade_levels_and_rr`
- `FAILED tests/v1_signal/test_contracts.py::test_scanner_consumes_canonical_v1_contract`
- `FAILED tests/test_experiment_executor.py::test_validation_executor_can_run_authoritative_backtest`
- `FAILED tests/test_freshness_and_market_review_recovery.py::test_data_fresh_and_news_risk_gates_fail_independently`
- `FAILED tests/test_strategy_risk_integration.py::test_paper_uses_risk_engine_position_size`
- `FAILED tests/test_strategy_risk_integration.py::test_paper_blocks_duplicate_open_symbol`

## Pre-existing Timeouts >25s (22)

- `tests/jarvis/test_task_registry_and_adapters.py::test_registry_executes_allowlisted_operations`
- `tests/maahi/test_orchestrator.py::TestMaahiOrchestrator::test_clean_stop_joins_worker_promptly`
- `tests/maahi/test_orchestrator.py::TestMaahiOrchestrator::test_repeated_start_prevents_duplicate_workers`
- `tests/maahi/test_orchestrator.py::TestMaahiOrchestrator::test_start_and_stop`
- `tests/maahi/test_orchestrator.py::TestMaahiOrchestrator::test_worker_failure_is_visible_in_health_telemetry_as_degraded`
- `tests/maahi/test_orchestrator.py::TestMaahiOrchestrator::test_worker_invokes_real_lifecycle_step_and_respects_cadence`
- `tests/ml/test_phase5_2_8_failure_injection.py::test_failure_duplicate_session_replay`
- `tests/research/test_evidence_lineage_and_journaling.py::test_13_scheduler_research_ingestion_adapter`
- `tests/trading/test_microstructure_engine.py::test_absorption_and_nonblocking_registry` *(verified deadlock on non-reentrant `_GLOBAL_LOB_LOCK` in `prediction_engine/lob_logger.py`)*
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py::TestPhase415ObservationPipelineIntegrity::test_persisted_tick_traced_to_original_payload_hash`
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py::TestPhase415ObservationPipelineIntegrity::test_duplicate_and_out_of_order_ticks_rejected`
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py::TestPhase415ObservationPipelineIntegrity::test_latency_percentiles_cannot_be_reported_from_unpersisted_samples`
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py::TestPhase415ObservationPipelineIntegrity::test_missing_subscription_prevents_affected_symbol_from_qualifying`
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py::TestPhase415ObservationPipelineIntegrity::test_restart_recovery_is_idempotent`
- `tests/trading/test_phase4_16_endurance_and_recovery.py::TestPhase416EnduranceAndRecovery::test_process_crash_and_restart_recovery`
- `tests/trading/test_phase4_16_endurance_and_recovery.py::TestPhase416EnduranceAndRecovery::test_candle_aggregation_and_geometry_validation`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_scheduler_owns_websocket_event_consumer`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_websocket_callbacks_reach_production_persistence`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_production_tick_count_increases_only_after_durable_commit`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_production_candle_count_increases_only_after_interval_completion`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_restart_recovery_restores_state_without_duplicates`
- `tests/trading/test_phase4_17_production_scheduler_runtime_integration.py::TestPhase417ProductionSchedulerRuntimeIntegration::test_missing_subscription_prevents_symbol_eligibility`
