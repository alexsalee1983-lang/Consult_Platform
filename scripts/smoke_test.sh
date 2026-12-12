#!/usr/bin/env bash
# 冒烟测试：在部署机上执行 ./scripts/smoke_test.sh
# 测试地址：第一个参数 > 环境变量 SMOKE_BASE > 仓库根目录 .env 的 WEB_PORT（http://localhost:<端口>）> 默认 8080，例如
#   ./scripts/smoke_test.sh http://127.0.0.1:18080
#   SMOKE_BASE=http://127.0.0.1:18080 ./scripts/smoke_test.sh
# 接了模型（含模拟模型）时加 SMOKE_EXPECT_LLM=ok，多检查一项“模型可用”（共 33 项，否则 32 项；向量服务未启用时再少 1 项）。
#
# 需要测试账号（只在 APP_ENV=dev/test 时由后端创建）：从环境变量读取，没有就读仓库根目录的 .env：
#   TEST_ACCOUNT_USERNAME / TEST_ACCOUNT_PASSWORD / TEST_ACCOUNT_TOTP_SECRET
# 动态码用 python3 标准库现算，不需要额外安装。
# 本机 https 用自签证书时加 SMOKE_INSECURE=1（curl 跳过证书校验，只用于本机/试用机），例如
#   SMOKE_INSECURE=1 SMOKE_BASE=https://localhost:8443 ./scripts/smoke_test.sh
set -u
if [ "${SMOKE_INSECURE:-}" = "1" ]; then curl() { command curl -k "$@"; }; fi
ENV_PORT="$(grep -E '^WEB_PORT=' "$(cd "$(dirname "$0")/.." && pwd)/.env" 2>/dev/null | tail -1 | cut -d= -f2 | tr -d '[:space:]"')"
BASE="${1:-${SMOKE_BASE:-http://localhost:${ENV_PORT:-8080}}}"
BASE="${BASE%/}"
echo "测试地址：$BASE"
# 先确认地址能连上，避免地址填错时每一项都报失败（状态码 000）
if ! curl -s -o /dev/null --max-time 10 "$BASE/api/health"; then
  echo "连不上 $BASE：检查地址和端口（第一个参数或 SMOKE_BASE），以及服务是否已启动（docker compose ps）" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
pass=0; fail=0
JAR="$(mktemp)"; BODY="$(mktemp)"
trap 'rm -f "$JAR" "$BODY"' EXIT

env_val() {  # 先取环境变量，再取 .env
  local v="${!1:-}"
  if [ -z "$v" ] && [ -f "$ROOT/.env" ]; then
    v="$(grep -E "^$1=" "$ROOT/.env" | tail -1 | cut -d= -f2-)"
  fi
  printf '%s' "$v"
}
USER_NAME="$(env_val TEST_ACCOUNT_USERNAME)"
USER_PASS="$(env_val TEST_ACCOUNT_PASSWORD)"
TOTP_SECRET="$(env_val TEST_ACCOUNT_TOTP_SECRET)"

totp() {
  python3 - "$TOTP_SECRET" <<'PY'
import base64, hashlib, hmac, struct, sys, time
s = sys.argv[1].strip().upper(); s += "=" * (-len(s) % 8)
h = hmac.new(base64.b32decode(s), struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
o = h[-1] & 15
print("%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000))
PY
}

json_field() {  # 从响应体取一个字段
  python3 -c "import json,sys; print(json.load(open(sys.argv[1], encoding='utf-8')).get(sys.argv[2], ''))" "$BODY" "$1"
}

check() {  # 名称 期望状态码 curl 参数...
  local name="$1" expect="$2"; shift 2
  local code
  code=$(curl -s -o "$BODY" -w '%{http_code}' -b "$JAR" -c "$JAR" "$@")
  if [ "$code" = "$expect" ]; then
    echo "  通过  $name"; pass=$((pass+1))
  else
    echo "  失败  $name（期望 $expect，实际 $code）"; head -c 300 "$BODY"; echo; fail=$((fail+1))
  fi
}

login_body() {
  python3 -c 'import json,sys; print(json.dumps({"username": sys.argv[1], "password": sys.argv[2], "totp": sys.argv[3]}))' \
    "$USER_NAME" "$USER_PASS" "$(totp)"
}

if [ -z "$USER_NAME" ] || [ -z "$USER_PASS" ] || [ -z "$TOTP_SECRET" ]; then
  echo "  失败  未配置测试账号（TEST_ACCOUNT_USERNAME / PASSWORD / TOTP_SECRET），无法测试登录后的接口"
  exit 1
fi

J='Content-Type: application/json'
check "首页可以打开"                 200 "$BASE/"
check "健康检查不需要登录"            200 "$BASE/api/health"
storage="$(curl -s "$BASE/api/health" | python3 -c "import json,sys; print(json.load(sys.stdin)['checks'].get('object_storage', ''))")"
if [ "$storage" = "ok" ]; then echo "  通过  对象存储可用（两区分桶、服务端加密）"; pass=$((pass+1)); else
  echo "  失败  对象存储状态：$storage"; fail=$((fail+1)); fi
# worker 刚启动时心跳可能还没写入，最多等 30 秒
for i in $(seq 1 10); do
  worker="$(curl -s "$BASE/api/health" | python3 -c "import json,sys; print(json.load(sys.stdin)['checks'].get('worker', ''))")"
  [ "$worker" = "ok" ] && break; sleep 3
done
if [ "$worker" = "ok" ]; then echo "  通过  后台任务 worker 在线"; pass=$((pass+1)); else
  echo "  失败  后台任务 worker 状态：$worker"; fail=$((fail+1)); fi
check "未登录访问项目列表被拒绝"       401 "$BASE/api/projects"
check "未登录提问被拒绝"              401 -X POST "$BASE/api/conversations/1/messages" -H "$J" -d '{"message":"x"}'

# 同一个动态码不能用两次：30 秒内重复运行时等到下一个时间步再登录
code=$(curl -s -o "$BODY" -w '%{http_code}' -c "$JAR" -X POST "$BASE/api/auth/login" -H "$J" -d "$(login_body)")
if [ "$code" = "401" ]; then
  sleep $(( 31 - $(date +%s) % 30 ))
  code=$(curl -s -o "$BODY" -w '%{http_code}' -c "$JAR" -X POST "$BASE/api/auth/login" -H "$J" -d "$(login_body)")
fi
if [ "$code" = "200" ]; then echo "  通过  测试账号登录"; pass=$((pass+1)); else
  echo "  失败  测试账号登录（期望 200，实际 $code）"; head -c 300 "$BODY"; echo; fail=$((fail+1)); fi
CSRF="$(json_field csrf_token)"
C="X-CSRF-Token: $CSRF"

check "项目列表"                     200 "$BASE/api/projects"
check "项目详情 BANK-A"              200 "$BASE/api/projects/BANK-A"
check "交付链运行列表可查看"          200 "$BASE/api/projects/BANK-A/runs"
check "不存在的项目返回 404"          404 "$BASE/api/projects/NOPE"
# 测试账号故意不是 GRID-B 的成员（app/core/bootstrap.py TEST_MEMBERSHIPS）
check "非项目成员访问 GRID-B 返回 404" 404 "$BASE/api/projects/GRID-B"
check "顾问不能查看审计日志"          403 "$BASE/api/audit"
check "顾问不能校验审计链"            403 "$BASE/api/audit/verify"
check "顾问不能管理账号"              403 "$BASE/api/admin/users"
# 顾问提问只经 Agent 对话（/api/chat 已删除）
check "新建咨询师 Agent 对话"          201 -X POST "$BASE/api/projects/BANK-A/conversations" -H "$J" -H "$C" \
      -d '{"agent_code":"consultant-lead"}'
CONV="$(json_field id)"
check "缺少 CSRF 令牌的提问被拒绝"    403 -X POST "$BASE/api/conversations/$CONV/messages" -H "$J" \
      -d '{"message":"一期人力模型怎么选？"}'
check "含口令和 IP 的内容被拦截"      422 -X POST "$BASE/api/conversations/$CONV/messages" -H "$J" -H "$C" \
      -d '{"message":"核心交换机 10.1.20.1 密码：Abc@12345"}'
check "咨询师 Agent 能读项目区"       200 -X POST "$BASE/api/agents/consultant-lead/tools/project.read" -H "$J" -H "$C" \
      -d '{"project_code":"BANK-A"}'
check "知识侧 Agent 读不到项目区"     403 -X POST "$BASE/api/agents/kb-builder/tools/project.read" -H "$J" -H "$C" \
      -d '{"project_code":"BANK-A"}'
check "流式提问可以通过"              200 -X POST "$BASE/api/conversations/$CONV/messages" -H "$J" -H "$C" \
      -d '{"message":"一期人力模型怎么选？"}'
if grep -q "^event: done" "$BODY"; then echo "  通过  流式输出正常结束"; pass=$((pass+1)); else
  echo "  失败  流式输出没有正常结束"; head -c 300 "$BODY"; echo; fail=$((fail+1)); fi
# 接了模型（含 CI 的模拟模型）时设 SMOKE_EXPECT_LLM=ok，要求模型可用、回复不是演示模式
if [ "${SMOKE_EXPECT_LLM:-}" = "ok" ]; then
  llm="$(curl -s "$BASE/api/health" | python3 -c "import json,sys; print(json.load(sys.stdin)['checks']['llm'])")"
  if [ "$llm" = "ok" ] && ! grep -q '"demo": true' "$BODY"; then echo "  通过  模型可用且不是演示回复"; pass=$((pass+1)); else
    echo "  失败  模型状态：$llm"; fail=$((fail+1)); fi
fi
# 知识投料：每次内容带一个 UUID，避免与上次运行重复（重复会返回 409）。
# 不用纳秒时间戳：19 位数字偶尔能通过 Luhn 校验，会被机密级检测当成银行卡号拦下
RUN_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
KB_OK="$(mktemp --suffix=.md)"; KB_BAD="$(mktemp --suffix=.md)"
printf '# 冒烟测试-值班交接（%s）

冒烟测试农商行的交接班时核对未闭环的一级事件。
' "$RUN_ID" > "$KB_OK"
printf '# 冒烟测试-网络改造

核心交换机 10.1.20.1 管理口令 Abc@12345
' > "$KB_BAD"
check "知识投料：普通文件可以上传"      201 -X POST "$BASE/api/kb/intake" -H "$C" -F "file=@$KB_OK;filename=smoke.md"
upload_id="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('id',''))" "$BODY" 2>/dev/null)"
check "知识投料：含口令和 IP 的文件被拦截" 422 -X POST "$BASE/api/kb/intake" -H "$C" -F "file=@$KB_BAD;filename=bad.md"
rm -f "$KB_OK" "$KB_BAD"
status=""
for i in $(seq 1 60); do   # 等 worker 解析并去标识，最多 180 秒
  [ -n "$upload_id" ] || break
  status="$(curl -s -b "$JAR" "$BASE/api/kb/intake/$upload_id" | python3 -c "import json,sys; print(json.load(sys.stdin).get('status',''))")"
  case "$status" in deid_pending|deid_passed) break;; esac; sleep 3   # deid_passed：去标识已自动通过，比 deid_pending 更靠后，同样说明 worker 跑完
done
# 四期 G7：这一项就是“经接口发起后台任务（kb.parse -> kb.deid，不依赖真实模型）-> worker 执行完成”的路径；
# 失败多半是处理器签名错、worker 少挂目录或 worker 没起（#307、#302）
if [ "$status" = "deid_pending" ] || [ "$status" = "deid_passed" ]; then echo "  通过  知识投料：后台解析和去标识完成（经接口发起的后台任务由 worker 执行）"; pass=$((pass+1)); else
  echo "  失败  知识投料：后台任务未完成，状态 ${status:-无}（期望 deid_pending 或 deid_passed；查 docker compose logs worker、worker 挂载目录、处理器签名）"; fail=$((fail+1)); fi
check "知识投料：去标识报告可查看"      200 "$BASE/api/kb/intake/${upload_id:-0}/deid"
if grep -q "冒烟测试农商行" "$BODY"; then echo "  失败  知识投料：去标识报告里仍有客户名"; fail=$((fail+1)); else
  echo "  通过  知识投料：去标识报告和预览不含客户名"; pass=$((pass+1)); fi
# #906：冒烟投料用完即撤回（删原件、解析和去标识结果），不在投料列表和统计里留残留
if [ -n "$upload_id" ]; then
  wcode=$(curl -s -o "$BODY" -w '%{http_code}' -b "$JAR" -c "$JAR" -X DELETE "$BASE/api/kb/intake/$upload_id" -H "$C")
  if [ "$wcode" = "204" ]; then echo "  通过  知识投料：冒烟投料已撤回，不留残留"; pass=$((pass+1))
  elif [ "$wcode" = "409" ]; then echo "  跳过  知识投料：去标识已自动通过并起草了草稿，未撤回（运维用 kb-intake-purge 清理，见 docs/模块约定.md）"
  else echo "  失败  知识投料：撤回冒烟投料（期望 204，实际 $wcode）"; head -c 300 "$BODY"; echo; fail=$((fail+1)); fi
fi
check "知识条目列表（已发布）"          200 "$BASE/api/kb/items?status=published"
check "知识检索可用"                  200 "$BASE/api/kb/search?q=%E5%80%BC%E7%8F%AD"
embedding="$(curl -s "$BASE/api/health" | python3 -c "import json,sys; print(json.load(sys.stdin)['checks'].get('embedding', ''))")"
if [ "$embedding" = "not enabled" ]; then echo "  跳过  向量服务未启用（EMBED_BASE_URL 为空），只用全文检索"
elif [ "$embedding" = "ok" ]; then echo "  通过  向量服务可用"; pass=$((pass+1))
else echo "  失败  向量服务状态：$embedding"; fail=$((fail+1)); fi
rerank_state() { curl -s "$BASE/api/health" | python3 -c "import json,sys; print(json.load(sys.stdin)['checks'].get('rerank', ''))"; }
rerank="$(rerank_state)"
for _ in $(seq 1 24); do   # 重排服务启动时要加载模型（几十秒），最多等 2 分钟
  case "$rerank" in down*) sleep 5; rerank="$(rerank_state)";; *) break;; esac
done
if [ "$rerank" = "not enabled" ]; then echo "  跳过  重排服务未启用（RERANK_BASE_URL 为空），检索只用 RRF 排序"
elif [ "$rerank" = "ok" ]; then echo "  通过  重排服务可用"; pass=$((pass+1))
else echo "  失败  重排服务状态：$rerank"; fail=$((fail+1)); fi
check "顾问不能查看知识审核队列"        403 "$BASE/api/kb/review-queue"
check "退出登录"                     204 -X POST "$BASE/api/auth/logout" -H "$C"
check "退出后旧会话失效"              401 "$BASE/api/projects"

# 登录按来源地址限流（白盒 W-10，#1310）：SMOKE_LOGIN_RATELIMIT=1 时连发不存在账号的登录，期望出现 429。
# 默认不跑：跑完本机地址约一分钟内登录会被限流；放在最后，不影响前面的检查。
if [ "${SMOKE_LOGIN_RATELIMIT:-}" = "1" ]; then
  got429=""
  for _ in $(seq 1 120); do
    code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/auth/login" -H "$J" \
      -d '{"username":"smoke-ratelimit-nobody","password":"x","totp":"000000"}')
    [ "$code" = "429" ] && { got429=1; break; }
  done
  if [ -n "$got429" ]; then echo "  通过  登录接口按来源地址限流（出现 429）"; pass=$((pass+1))
  else echo "  失败  登录接口连发 120 次未出现 429（查 nginx 配置 limit_req、LOGIN_RATE_*）"; fail=$((fail+1)); fi
fi

echo
echo "各组件状态："
curl -s "$BASE/api/health"; echo
echo
echo "结果：通过 $pass 项，失败 $fail 项"
[ "$fail" -eq 0 ]
