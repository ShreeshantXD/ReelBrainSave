"""Keep import-time side effects away from the repo's real data directory."""

import os
import tempfile

# Tests must never reach the real library, whatever .env says.
for name in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY"):
    os.environ[name] = ""
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="reelbrainsave-tests-"))
