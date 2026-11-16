"""Run the reviewed source release gates serially, with durable failure evidence.

This is a selected regression gate, not a claim that the entire suite or a
customer's Windows/360 browser passed. Never run concurrently with pytest.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

PYTHON_TESTS = [
    'tests/test_data_startup.py', 'tests/test_data_startup_browser.py',
    'tests/test_release_candidate_tools.py', 'tests/test_release_identity.py',
    'tests/test_architecture_boundaries.py', 'tests/test_database_migrations.py',
    'tests/test_schema_upgrade_guard.py', 'tests/test_full_backup.py',
    'tests/test_desktop_lifecycle.py', 'tests/test_launcher_reservation.py',
    'tests/test_report_atomic_save.py', 'tests/test_report_snapshot_revisions.py',
    'tests/test_report_isolation.py', 'tests/test_saved_report_undo_browser.py',
    'tests/test_save_recovery_browser.py', 'tests/test_release_version_browser.py',
    'tests/test_operational_analysis.py', 'tests/test_analytics_cache.py', 'tests/test_fixed_tank_report.py',
    'tests/test_confirmed_tank_opening.py',
]
NODE_TESTS = [
    'tests/test_frontend_architecture.mjs', 'tests/test_browser_compatibility.mjs',
    'tests/test_save_outcome.mjs', 'tests/test_report_editor_modules.mjs',
    'tests/test_handover_close_runtime.mjs',
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--node', default='node')
    args = parser.parse_args()
    for name in PYTHON_TESTS + NODE_TESTS:
        if not (args.source/name).is_file(): raise ValueError('Missing gate: '+name)
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for name, command in [('python', [args.python,'-m','pytest',*PYTHON_TESTS,'-q','--tb=short']),
                          ('node', [args.node,'--test',*NODE_TESTS])]:
        with (args.output/(name+'.log')).open('x',encoding='utf-8') as log:
            result = subprocess.run(command, cwd=args.source, stdout=log, stderr=subprocess.STDOUT)
        results.append({'gate':name, 'command':command, 'exit_code':result.returncode, 'log':name+'.log'})
        print(name + ': ' + ('passed' if result.returncode == 0 else 'FAILED'), flush=True)
    record = {'checked_at':datetime.now(timezone.utc).isoformat(), 'gates':results,
              'passed':all(r['exit_code'] == 0 for r in results), 'full_suite':False,
              'customer_win11_360':'not executed', 'real_installation_modified':False}
    (args.output/'verification.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return 0 if record['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
