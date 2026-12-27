---
sample: cx-streak-reset-two
client: MFG-C
check: streak
spec: {seq: [fail, fail, ok, fail, fail]}
why: 失败 2 次后成功清零，再失败 2 次仍不足 3：不出卡（反例）。
---
# 情形说明（虚拟）

MFG-C 虚拟情形：失败 2 次后成功清零，再失败 2 次仍不足 3：不出卡（反例）。
