"""NEXUS desktop application entry point."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == '--cloud-worker':
        from nexus_core import ENGINES
        script = ENGINES / 'CloudFinder' / 'cf.py'
        sys.argv = [str(script), *sys.argv[2:]]
        runpy.run_path(str(script), run_name='__main__')
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == '--self-test':
        from nexus_selftest import main as self_test
        raise SystemExit(self_test(sys.argv[2:]))
    from nexus_ui import main
    raise SystemExit(main())
