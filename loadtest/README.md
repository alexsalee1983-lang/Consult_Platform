# 压测（M5 ⑥）

方案、通过标准和步骤见 `docs/压测方案.md`。只在测试机本地运行，只用虚拟项目和压测账号。

- `locustfile.py`：场景与阈值判定（未达标退出码 1）
- `requirements.txt`：Locust，装在独立虚拟环境里
- `accounts.json`：`python -m app.cli loadtest-accounts` 生成的凭据，已在 `.gitignore`，压测完删除

## 按角色场景（六期 #1110）

`locustfile.py` 有五个场景类：`Consultant` 顾问、`ProjectManager` 项目经理、`KnowledgeExpert` 知识专家、`BusinessOwner` 咨询业务负责人、`SysAdmin` 系统管理员。
- 顾问和项目经理用 `accounts.json`（项目经理是第一个压测账号，也可用环境变量覆盖）。
- 其余角色的账号只从环境变量取，缺任何一项该角色自动跳过：`LT_EXPERT_USER` / `LT_EXPERT_PASSWORD` / `LT_EXPERT_TOTP`，同理 `LT_OWNER_*`、`LT_SYSADMIN_*`、`LT_PM_*`。账号用 `cli create-user` / `grant-role` 在测试环境建。
- 只跑部分角色：`locust -f locustfile.py --headless -u 20 -r 2 -t 5m -H http://127.0.0.1:8000 Consultant KnowledgeExpert`。
- 结束时每个接口打印 p50 / p95，阈值同 M5（失败 0；普通 p95 < 1 秒；检索 < 2 秒；对话 < 5 秒），未达标退出码 1。
- 实跑在测试机进行，留到 #1092 触发时做。

## 账号复用与拒绝计数（#1245）

- 同一账号全程只登录一次，其余虚拟用户复用会话；两次登录间隔 `LOGIN_GAP_S`（默认 0.5 秒），避开登录限流（每 IP 每分钟 20 次）。登录失败不重试，免得累加失败次数锁号。
- 角色账号登录后核对角色（OWNER 须有 project_lead，SYSADMIN 须有 sys_admin，EXPERT 须有 knowledge_expert），不符的角色整体停掉并在结论里列出。
- 401/403/429 单独列为“登录/权限/限流拒绝”，不计入性能失败；有拒绝时退出码仍为 1，先修账号或配置再看性能。
- 压测前若账号已被锁定，先在测试环境解锁再跑。
