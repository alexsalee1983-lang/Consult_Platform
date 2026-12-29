# 被 backup.sh / restore.sh / restore_drill.sh source：备份加密方式（#2387）。调用方先定义 die()。
# 两种方式：
#   公钥：设 BACKUP_GPG_RECIPIENT=<收件人主密钥指纹，40 或 64 位十六进制>，gpg --encrypt 给这把公钥；
#         部署机只放公钥，私钥离机保管，恢复机的 gpg 密钥环里要有私钥（私钥有口令时可用 BACKUP_PASSPHRASE_FILE 给出）。
#   对称：不设 BACKUP_GPG_RECIPIENT 时沿用 BACKUP_PASSPHRASE_FILE 口令文件（AES-256），行为与以前一致。
# 清单 manifest.json 的 encryption 只记方式和收件人指纹，不记口令。
BACKUP_GPG_WARN_DAYS="${BACKUP_GPG_WARN_DAYS:-14}"

norm_fpr() { printf '%s' "$1" | tr -d '[:space:]' | tr 'a-f' 'A-F'; }

# 核对收件人公钥：存在、主密钥指纹与配置一致、未吊销未过期、有可用的加密子钥；剩余不足 BACKUP_GPG_WARN_DAYS 天在标准错误告警
check_recipient() {
  local fpr info now exp left
  fpr="$(norm_fpr "$1")"
  [[ "$fpr" =~ ^([0-9A-F]{40}|[0-9A-F]{64})$ ]] || die "BACKUP_GPG_RECIPIENT 要写完整指纹（40 或 64 位十六进制），不要用邮箱或短 ID"
  info="$(gpg --batch --with-colons --fixed-list-mode --list-keys -- "$fpr" 2>/dev/null)" || die "gpg 密钥环里没有收件人公钥 $fpr"
  # 主密钥：pub 行之后紧跟的第一条 fpr 行（子钥指纹不算）
  [ "$(printf '%s\n' "$info" | awk -F: '$1=="pub"{p=1;next} p&&$1=="fpr"{print $10;exit}')" = "$fpr" ] \
    || die "收件人公钥指纹与 BACKUP_GPG_RECIPIENT 不一致（$fpr 不是主密钥指纹）"
  now="$(date +%s)"
  # 有效期 = min(主密钥到期, 可用加密子钥里最晚的到期)；0 表示不过期。吊销(r)/过期(e)/禁用(d)/无效(i) 的不算
  exp="$(printf '%s\n' "$info" | awk -F: -v now="$now" '
    function ok(v, x) { return v !~ /[redi]/ && (x == "" || x > now) }
    $1=="pub" { if (!ok($2, $7)) { print "bad"; exit } pe = ($7 == "" ? 0 : $7); if ($12 ~ /e/) best = pe; next }
    $1=="sub" && $12 ~ /e/ && ok($2, $7) { x = ($7 == "" ? 0 : $7); if (best == "" || (best != 0 && (x == 0 || x > best))) best = x }
    END { if (pe == "" && best == "") exit
          if (best == "") { print "nosub"; exit }
          if (pe == 0) print best; else if (best == 0 || pe < best) print pe; else print best }')"
  case "$exp" in
    bad) die "收件人公钥已过期或已吊销：$fpr" ;;
    nosub|"") die "收件人公钥没有可用的加密子钥（已过期、已吊销或不支持加密）：$fpr" ;;
  esac
  if [ "$exp" != 0 ]; then
    left=$(( (exp - now) / 86400 ))
    [ "$left" -ge "$BACKUP_GPG_WARN_DAYS" ] \
      || echo "备份告警：收件人公钥 $fpr 还有 $left 天过期（$(date -u -d "@$exp" +%Y-%m-%d)），请尽快续期或换钥" >&2
  fi
}

# 备份前：定 ENC_MODE（pubkey/symmetric）与 ENC_RECIPIENT，并逐项核对
enc_setup() {
  command -v gpg >/dev/null || die "没有 gpg（Ubuntu：apt-get install gnupg）"
  if [ -n "${BACKUP_GPG_RECIPIENT:-}" ]; then
    ENC_MODE=pubkey
    ENC_RECIPIENT="$(norm_fpr "$BACKUP_GPG_RECIPIENT")"
    check_recipient "$ENC_RECIPIENT"
  else
    ENC_MODE=symmetric
    ENC_RECIPIENT=""
    local pf="${BACKUP_PASSPHRASE_FILE:-}"
    [ -n "$pf" ] && [ -r "$pf" ] || die "要设置 BACKUP_GPG_RECIPIENT（公钥指纹）或 BACKUP_PASSPHRASE_FILE（备份口令文件，只放部署机）"
    case "$(stat -c %a "$pf")" in 600|400) ;; *) die "备份口令文件权限要是 600 或 400";; esac
    [ "$(wc -c < "$pf")" -ge 20 ] || die "备份口令至少 20 个字符"
  fi
}

enc() {  # 标准输入 → 加密文件
  if [ "$ENC_MODE" = pubkey ]; then
    gpg --batch --yes --quiet --trust-model always --recipient "$ENC_RECIPIENT" \
        --encrypt --compress-algo none -o "$1"   # 指纹已逐项核对，信任模型不再另要签名链
  else
    gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
        --symmetric --cipher-algo AES256 --compress-algo none -o "$1"
  fi
}

enc_manifest() {  # 清单里的 encryption 字段（不含口令）
  if [ "$ENC_MODE" = pubkey ]; then printf '{"mode": "pubkey", "recipient": "%s"}' "$ENC_RECIPIENT"
  else printf '{"mode": "symmetric"}'; fi
}

# 恢复前：按清单定方式（旧备份没有 encryption 字段，按对称），参数为清单里的 mode 和 recipient
dec_setup() {
  command -v gpg >/dev/null || die "没有 gpg"
  DEC_MODE="${1:-symmetric}"
  case "$DEC_MODE" in
    pubkey)
      [ -n "${2:-}" ] || die "清单里公钥加密没有收件人指纹"
      gpg --batch --list-secret-keys -- "$2" >/dev/null 2>&1 \
        || die "gpg 密钥环里没有备份收件人 $2 的私钥（公钥加密的备份要在有私钥的机器上恢复）" ;;
    symmetric)
      [ -n "${BACKUP_PASSPHRASE_FILE:-}" ] && [ -r "$BACKUP_PASSPHRASE_FILE" ] || die "要设置 BACKUP_PASSPHRASE_FILE" ;;
    *) die "清单里的加密方式不认识：$DEC_MODE" ;;
  esac
}

dec() {  # 加密文件 → 明文文件
  if [ "$DEC_MODE" = pubkey ] && [ -z "${BACKUP_PASSPHRASE_FILE:-}" ]; then
    gpg --batch --yes --quiet -d "$1" > "$2"
  else   # 对称口令，或私钥本身有口令
    gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" -d "$1" > "$2"
  fi
}
