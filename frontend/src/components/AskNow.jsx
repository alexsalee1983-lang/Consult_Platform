// 六期 B49②“当下一问”（交付链人机分工与页面 第九节 6 ②）：签署、结项、选择与推荐不同时，操作成功后就地弹一句话问题，
// 2～4 个选项（末项“跳过”），点一下即答，不阻塞原操作；关掉不答也行。题面与选项是模板，不含客户信息。
// 复用右侧抽屉组件；每人每周封顶由后端规则配置控制。
import { useCallback, useEffect, useState } from "react";
import { api, ASK_NOW_EVENT } from "../api.js";
import Drawer from "./Drawer.jsx";

export default function AskNow() {
  const [q, setQ] = useState(null);
  const [busy, setBusy] = useState(false);
  const check = useCallback(() => {
    api.askNowPending().then((r) => setQ(r?.question || null)).catch(() => {});
  }, []);
  useEffect(() => {
    window.addEventListener(ASK_NOW_EVENT, check);
    return () => window.removeEventListener(ASK_NOW_EVENT, check);
  }, [check]);
  const close = useCallback(() => setQ(null), []);
  if (!q) return null;
  const pick = async (i) => {
    setBusy(true);
    try { await api.askNowAnswer(q.id, i); } catch { /* 答不上不影响原操作 */ }
    setBusy(false);
    setQ(null);
  };
  return (
    <Drawer title="当下一问" onClose={close}>
      <div className="cap">{q.trigger_name} · 一句话，帮公司沉淀经验</div>
      <div style={{ margin: "8px 0 12px" }}>{q.question}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {q.options.map((o, i) => (
          <button key={o} type="button" className={i === q.options.length - 1 ? "btn sm" : "btnp sm"} disabled={busy}
            onClick={() => pick(i)}>{o}</button>
        ))}
      </div>
      <div className="sub" style={{ marginTop: 8 }}>答案只记选项，汇总后由知识专家认可才成为公司做法。</div>
    </Drawer>
  );
}
