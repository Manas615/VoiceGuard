from pathlib import Path

# Recreate only the dedicated test database and its SQLite sidecars for each session.
test_root = Path(__file__).resolve().parents[1]
for suffix in ("", "-wal", "-shm"):
    (test_root / f"test_voiceguard.db{suffix}").unlink(missing_ok=True)
