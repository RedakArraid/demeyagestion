#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/demeyagestion}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
ENV_FILE="${ENV_FILE:-$APP_DIR/.env.production}"
DB_CONTAINER="${DB_CONTAINER:-demeya-db}"
WEB_CONTAINER="${WEB_CONTAINER:-demeya-web}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
STAMP="$(date +%Y%m%d-%H%M%S)"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

read_env_value() {
  local key="$1"
  local fallback="$2"
  if [ -f "$ENV_FILE" ]; then
    local val
    val="$(grep -E "^${key}=" "$ENV_FILE" | head -n 1 | cut -d '=' -f 2- | tr -d '\r' | sed 's/^"//; s/"$//' || true)"
    if [ -n "$val" ]; then
      printf '%s' "$val"
      return 0
    fi
  fi
  printf '%s' "$fallback"
}

DB_USER="$(read_env_value POSTGRES_USER demeya)"
DB_NAME="$(read_env_value POSTGRES_DB demeya)"

DB_TMP="$BACKUP_DIR/.db-${STAMP}.dump.tmp"
DB_OUT="$BACKUP_DIR/db-${STAMP}.dump"
MEDIA_TMP="$BACKUP_DIR/.media-${STAMP}.tar.gz.tmp"
MEDIA_OUT="$BACKUP_DIR/media-${STAMP}.tar.gz"

trap 'rm -f "$DB_TMP" "$MEDIA_TMP"' EXIT

docker exec "$DB_CONTAINER" pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc > "$DB_TMP"
docker exec -i "$DB_CONTAINER" pg_restore --list < "$DB_TMP" >/dev/null
mv "$DB_TMP" "$DB_OUT"
chmod 600 "$DB_OUT"

docker exec "$WEB_CONTAINER" tar -C /app -czf - media > "$MEDIA_TMP"
tar -tzf "$MEDIA_TMP" >/dev/null
mv "$MEDIA_TMP" "$MEDIA_OUT"
chmod 600 "$MEDIA_OUT"

find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) -mtime +"$RETENTION_DAYS" -delete

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Sauvegarde OK : $(basename "$DB_OUT") ($(du -h "$DB_OUT" | cut -f1)) + $(basename "$MEDIA_OUT") ($(du -h "$MEDIA_OUT" | cut -f1))"
