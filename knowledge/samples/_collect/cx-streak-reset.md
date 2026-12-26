---
sample: cx-streak-reset
client: GRID-B
check: streak
spec: {seq: [fail, fail, fail, ok, fail]}
why: 满 3 次后成功一次清零，再失败 1 次从 1 重新计：卡消失、不出卡（反例）。
---
# 情形说明（虚拟）

GRID-B 虚拟情形：满 3 次后成功一次清零，再失败 1 次从 1 重新计：卡消失、不出卡（反例）。
