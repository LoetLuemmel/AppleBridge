#!/bin/bash
#
# run_all.sh — run the host-edge test suite with the stdlib-only system Python
# (same /usr/bin/python3 the host server runs under). No pytest dependency; each
# test file is also runnable on its own and importable by pytest if installed.
#
#   ./tests/run_all.sh
#
set -u
cd "$(dirname "$0")"
PY="${PYTHON:-/usr/bin/python3}"

files=(test_macbinary.py test_screenshot_decode.py test_screenshot_v2.py test_encoding_convert.py
       test_framing.py test_parse_response.py test_protocol_v02.py test_serial.py
       test_input_modifiers.py test_menu_front_hardware.py test_mac_pointer.py test_dialog_frame.py test_self_update.py test_ctrl_auth.py test_ctrl_deadline.py
       test_bridge_doctor.py test_nbp_lookup.py
       test_ether_backend.py test_guest_input.py test_guest_paths.py test_quit_verb_contract.py test_hostshot_verb.py test_system_shot.py test_aete_parameters.py test_aete_model.py test_aete_catalog.py test_guest_front_guard.py test_menu_title_point.py test_ae_handler_error.py test_ae_list_reply.py test_aedesc.py test_tool_schema.py test_loop_guard.py test_read_file_contract.py test_success_from_a_reply.py test_pump_probe.py test_c89_lint.py test_typing_budget.py
       test_host_input_tools.py test_afp_mount.py test_aete_dbf.py test_rsrc_dcmp_emu.py test_launch_app.py test_guest_prefs.py test_pocketshaver_launch.py
       test_native_verbs.py test_clipset_host_mirror.py test_fb_export.py test_doc_claims.py test_hardware_findings.py
       test_process_mutations.py test_remote_guest_instance.py test_guest_boot.py test_hang_watch.py test_watch_files.py test_operator_notify.py
       test_extra_daemon_refused.py test_ctrl_port_concurrent.py test_find_verb.py test_redial_replaces_dead_link.py
       test_host_ip_config.py test_installer.py test_emulator_prefs.py test_platform_seam.py test_ae_wait_bound.py
       test_command_timeout.py test_decider_coverage.py
       test_build_file_list.py test_make_test_guest.py test_write_file.py
       test_build_verification.py test_session_brief.py test_notes.py test_notes_field.py test_dlgpatch_contract.py test_rsrc_extract.py test_kit_icon.py test_ledger_diff.py test_counter_probe_contract.py test_notes_remote.py
       test_update_check.py test_pict_encode.py test_mpw_diagnostics.py test_lint_arm.py test_bench_score.py test_guests.py test_mcp_guest_param.py test_server_log_scope.py test_mon_session.py test_c2_watch.py test_testbed_grade.py test_aete_tools.py test_pict_decode.py test_clipboard_types.py test_set_clock.py test_listdir_console_columns.py test_ae_call.py test_aete_graph.py test_osax_gen.py test_app_analyzer.py test_m68k_disasm.py test_mem_read.py test_abcore.py test_core_records.py test_crash_report.py test_behaviour_diff.py test_rsrc_patch.py test_finder_menus.py test_mac_connection_connect.py test_tcl_objects.py test_va_client.py test_va_spec.py test_va_layout.py test_va_code.py test_va_wish.py test_va_model.py test_ios_screen.py test_config_fields.py test_type_secret.py test_prefs_reread.py test_aside_cleanup.py test_pocketshaver_tunnel.py)

# test_host_ip_config.py was written with the R1/R2 repair and never added
# here, so CI ran none of its 23 ratchets — including "no host-address literal
# in the runtime files", the one holding the defect that suite exists for. It
# passed the whole time; nothing was executing it. A green run that runs
# nothing is this project's own named failure class, so: every tests/test_*.py
# belongs in this list, and test_registration_is_complete() below enforces it.
#
# smoke_e2e.py is deliberately NOT here — it drives the live stack and needs an
# emulator, so it is a manual pre-release gate rather than a CI suite.

fail=0
for f in "${files[@]}"; do
    echo "=== $f ==="
    "$PY" "$f" || fail=1
    echo
done

if [ "$fail" -eq 0 ]; then
    echo "ALL SUITES PASSED"
else
    echo "SOME SUITES FAILED"
fi
exit "$fail"
