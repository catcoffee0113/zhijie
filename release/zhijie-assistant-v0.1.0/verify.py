"""Offline checks for the isolated Genesis development source tree."""
import argparse
from pathlib import Path
import sys, os, unittest, hashlib, json
ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'source'
BASE = ["test_genesis","test_genesis_v2","test_genesis_v3","test_genesis_bridge","test_world196","test_world197","test_world_interface","test_unified_world_interface","test_world_sandbox","test_volume_outline","test_rolling_progress_contract","test_production_architecture","test_production_collaboration","test_production_engine","test_production_repairs","test_production_staged","test_outline_revision","test_actor_context_growth","test_actor_lifecycle_contract","test_prompt_context_budget"]
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', action='store_true', help='check original files against the manifest before editing')
    parser.add_argument('--v4', action='store_true', help='require and run new test_genesis_v4*.py tests as well')
    args = parser.parse_args()
    os.chdir(SRC)
    sys.path.insert(0, str(SRC))
    if args.baseline:
        manifest = json.loads((ROOT / 'MANIFEST.json').read_text('utf8'))
        for rel, expected in manifest['sha256'].items():
            p = ROOT / rel
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
                raise SystemExit('baseline changed: '+rel)
        print('Verified',len(manifest['sha256']),'baseline files',flush=True)
    loader = unittest.defaultTestLoader
    tests = loader.loadTestsFromNames(BASE)
    old_count = tests.countTestCases()
    if old_count != 127:
        raise SystemExit('Baseline test count differs: '+str(old_count)+' (expected 127). Run python -B -X utf8 -m unittest discover -s source for details.')
    if args.v4:
        new = loader.discover(str(SRC),pattern='test_genesis_v4*.py')
        if not new.countTestCases():
            raise SystemExit('No test_genesis_v4*.py tests found')
        print('V4 tests:',new.countTestCases(),flush=True)
        tests.addTests(new)
    res = unittest.TextTestRunner(verbosity=1).run(tests)
    return int(not res.wasSuccessful())
if __name__ == '__main__':
    sys.exit(main())
