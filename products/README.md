# 服务产品配置

每个产品一个 `<代号小写>.yaml`，格式见 `docs/接口约定.md` 第二节。门禁规则用到的清单文件（只写条款号，不写标准全文）放 `rules/`。

- 开发线 2 起草、负责人审批后合并；改配置只影响之后立项的项目（立项即冻结）。
- 本地校验：`cd backend && python -m app.cli catalog-check`（CI 由 `tests/test_product_config.py` 把关）。
- 新产品（六期 A19）：`python -m app.cli product-new XYZ --name … --domain GOV` 生成 draft 骨架和合同检查、题库、虚拟客户三个占位文件（不覆盖已有文件），随后 `product-check XYZ` 列出待补项；`app/kb/meta.py` 登记和 Agent md 产品段须手工补（后者须负责人同意）。
- 不写客户信息，配置里的文字都过机密级检测。
- 报价估算（#1090 C10）：可选 `quote:` 段覆盖 `app/project/quote.py` 的试行 r1 数值（`base_days.lite/standard/deep` 档位基准人日、`day_rate` 万元/人日、`per_org`、`per_system`/`free_systems`、`per_dept`/`free_depts`、`threshold` 偏差提示阈值、`rev`）；专家复核后再写。
