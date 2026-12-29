#!/usr/bin/env bash
# Cron, nightly: two weeks of copies of the only things that cannot be rebuilt: the statistics and the map from Slack
# files to Drive documents. To restore, stop the container, copy both files into data/ and chown them to 999:999.
set -euo pipefail
umask 077

DATA=/root/apps/transponster/data
ROOT=/var/backups/transponster
TODAY=$ROOT/$(date -u +%F)

# Inside the container, as the owner of the database: root would leave its own -wal and -shm next to it,
# and the bot could not write any more.
docker exec -i transponster-container python - <<'PY'
import json, shutil, sqlite3, sys
from pathlib import Path

data = Path("/app/data")
target = data / ".backup"
shutil.rmtree(target, ignore_errors=True)
target.mkdir()
copy = sqlite3.connect(target / "stats.db")
sqlite3.connect(data / "stats.db", timeout=30).backup(copy)
copy.execute("PRAGMA journal_mode=DELETE")
if (verdict := copy.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
    sys.exit(f"stats.db: {verdict}")
rows = copy.execute("SELECT COUNT(*) FROM transcriptions").fetchone()[0]
copy.close()
mappings = json.loads((data / "file_mappings.json").read_text())  # a half-written file fails here
(target / "file_mappings.json").write_text(json.dumps(mappings, ensure_ascii=False, indent=2))
print(f"{rows} transcriptions, {len(mappings)} mappings")
PY

mkdir -p "$TODAY"
mv -f "$DATA"/.backup/stats.db "$DATA"/.backup/file_mappings.json "$TODAY"/
rmdir "$DATA"/.backup
find "$ROOT" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -r {} +
echo "[$(date -u +%FT%TZ)] $TODAY"
