#!/usr/bin/env bash
# CI 生成 .env（compose、旧库升级检查两个 job 共用）：测试账号与密钥每次随机生成，不写死口令；接模拟模型。
# 用法（仓库根目录）：bash scripts/ci_env.sh
set -euo pipefail
cp .env.example .env
sed -i '/^MINIO_SECRET_KEY=$/d; /^MINIO_KMS_SECRET_KEY=$/d; /^TOTP_KEYS=$/d; /^KB_POSTGRES_PASSWORD=/d; /^APP_POSTGRES_PASSWORD=/d' .env   # 下面随机生成
python3 - >> .env <<'PY'
import base64, secrets
print("TEST_ACCOUNT_USERNAME=ci-smoke")
print("TEST_ACCOUNT_PASSWORD=Ci1!" + secrets.token_urlsafe(18))
print("TEST_ACCOUNT_TOTP_SECRET=" + base64.b32encode(secrets.token_bytes(20)).decode())
# 六期 #2564：业务负责人种子账号（#1855），v10.2 版面对比看知识全景、项目总览、资料删除用
print("TEST_LEAD_USERNAME=ci-lead")
print("TEST_LEAD_PASSWORD=Ci1!" + secrets.token_urlsafe(18))
print("TEST_LEAD_TOTP_SECRET=" + base64.b32encode(secrets.token_bytes(20)).decode())
print("MINIO_SECRET_KEY=" + secrets.token_urlsafe(30))
print("MINIO_KMS_SECRET_KEY=ci-key:" + base64.b64encode(secrets.token_bytes(32)).decode())
print("TOTP_KEYS=ci1:" + base64.b64encode(secrets.token_bytes(32)).decode())
print("GRAFANA_ADMIN_PASSWORD=" + secrets.token_urlsafe(18))
print("KB_POSTGRES_PASSWORD=" + secrets.token_hex(16))
print("APP_POSTGRES_PASSWORD=" + secrets.token_hex(16))
PY
# 接模拟模型（OpenAI 兼容），走网关的真实 HTTP 路径：重试、流式、可用性检查、用量计量
sed -i 's|^LLM_BASE_URL=.*|LLM_BASE_URL=http://mock-llm:8000/v1|' .env
