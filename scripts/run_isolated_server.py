"""Start the local app for isolated acceptance: no external credentials, no egress.

Usage (after activating/using .venv):
    python scripts/run_isolated_server.py --port 4199 --data-dir .acceptance/data

All DEEPSEEK/RAG/Tavily/OCR credentials are cleared in this process only, shared
team-embedding fallback is disabled mode and non-loopback DNS/HTTP/socket calls
are blocked before importing the app.  Use a disposable --data-dir; this command
must never be used for the production service.  For an isolated pytest run use:
    python -m scripts.check_isolated pytest -q ...
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=4199)
    parser.add_argument('--data-dir', default=str(ROOT / '.acceptance' / 'data'),
                        help='Disposable isolated data directory (default: .acceptance/data)')
    args = parser.parse_args(argv)
    os.environ['PORT'] = str(args.port)
    os.environ['XUEYA_DATA_DIR'] = str(Path(args.data_dir).resolve())
    # Import only after the guard has blanked credentials and blocked egress.
    from scripts.check_isolated import isolate
    isolate()
    from backend.xueya.server import serve
    asyncio.run(serve())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
