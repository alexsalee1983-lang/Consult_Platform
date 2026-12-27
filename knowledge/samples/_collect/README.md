# 采集与例外卡四类虚拟样例（六期 #2239，后续 #2231）

依据总成 v3.5 6.5“采集与例外卡（走查 B2）”：知识管理员例外卡四类——整包拒收（白名单外）、同一网址采集失败连续 3 次、付费标准拿不到原件、需求未定义；各落知识运营对应页签那一行。规则在 `backend/app/kb/acquisition.py`（verify_return）、`url_streak.py`、`gap_purchase.py`、`reconcile.py`，本目录只补内容口径，不改代码。
评测题 `knowledge/eval/collect_exceptions.yaml`（CX-*），校验测试 `backend/tests/test_collect_exceptions_samples_eval.py`，只调本地函数，不调模型与外网。
头部字段：sample / client / check（offlist / streak / purchase / undefined）/ spec / why。
网址都是虚拟占位（example 域名摘要），审计与卡面只给网址摘要哈希、次数、原因类别，不含网址原文。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
