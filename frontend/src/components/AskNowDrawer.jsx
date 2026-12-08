// 六期 B49② 补经验一句话题（负责人 12-08：“当下一问”弹层改为“我的任务”里的补经验任务卡，签署 / 结项后不再弹窗）。
// 签署、结项、没按推荐选时后端落题；顾问在“我的任务”点卡打开本抽屉，2～4 个选项（末项“跳过”）点一下即答。
// 题面与选项是模板，不含客户信息与交付件编号；每人每周封顶由后端规则配置控制。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import Drawer from "./Drawer.jsx";

export default function AskNowDrawer({ id, onClose, onDone }) {
  const [q, setQ] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { api.askNowQuestion(id).then(setQ).catch((e) => setErr(e.message)); }, [id]);
  const pick = async (i) => {
    setBusy(true);
    setErr("");
    try {
      await api.askNowAnswer(id, i);
      onClose();
      onDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };
  return (
    <Drawer title="补经验" onClose={onClose}>
      {!q ? <div className="sub">{err || <Loading inline />}</div> : <>
        <div className="cap">{q.trigger_name}后 · 一句话，约 2 分钟</div>
        <div style={{ margin: "8px 0 12px" }}>{q.question}</div>
        {q.status === "asked" ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {q.options.map((o, i) => (
              <button key={o} type="button" className={i === q.options.length - 1 ? "btn sm" : "btnp sm"} disabled={busy}
                onClick={() => pick(i)}>{o}</button>
            ))}
          </div>
        ) : <div className="sub">这道题已答过。</div>}
        <div className="sub" style={{ marginTop: 8 }}>答案只记选项，同类情况汇总后由知识专家认可才成为公司做法。</div>
        {err && <div className="err" role="alert">{err}</div>}
      </>}
    </Drawer>
  );
}
