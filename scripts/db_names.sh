# 被 backup.sh / restore.sh / restore_drill.sh source：取后端实际连接的主库名 MAIN_DB 和知识区库名 KB_DB（#2266）。
# 以 docker compose config 合并 override 后 backend 的 DATABASE_URL / KB_DATABASE_URL 为准，不用 .env 默认值：
# 试用机曾经 override 到 consult_atest / consult_kb_atest，按默认名备份的是空壳库。KB_DB 为空表示未分库。
db_from_url() { sed -n "s#^ *$1: *[\"']\?[^ ]*/\([A-Za-z0-9_]\+\)\(?[^ \"']*\)\?[\"']\?\$#\1#p" | head -1; }
_cfg="$(docker compose config backend 2>/dev/null || true)"
MAIN_DB="$(printf '%s\n' "$_cfg" | db_from_url DATABASE_URL)"; MAIN_DB="${MAIN_DB:-consult}"
KB_DB="$(printf '%s\n' "$_cfg" | db_from_url KB_DATABASE_URL)"
unset _cfg
