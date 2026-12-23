"""Keep import-time side effects away from the repo's real data directory."""

import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="reelbrainsave-tests-"))
