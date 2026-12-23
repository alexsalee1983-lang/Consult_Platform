// 五期 A63 顾问对话 v2（docs/交付链人机分工与页面.md 第八节，示意 24）：每页右侧一个入口（#1236 全屏对话页下线，只有抽屉）。
// 在项目里：① 对话（带当前页上下文；同一项目同一会话，沿用最近一次对话；不选 Agent，平台路由），
//           会改变东西的事出落地卡、确认后进归属地；② 待我处理（复用“我的任务”，只列本项目）。
// 不在项目里：公司知识问答（只用公司知识库，不带项目资料）。
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { ADVISOR_OPEN, pageContext, pickConversation, projectTodos } from "../cockpitDrawer.js";
import AdvisorChat, { KbAsk } from "./AdvisorChat.jsx";
import Drawer from "./Drawer.jsx";
import { Loading } from "./common.jsx";
import { ModelDownBar } from "./ModelDown.jsx";

function Todos({ items, onGo }) {
  if (items === null) return <Loading inline />;
  if (items.length === 0) return <div className="sub">本项目暂时没有要你处理的事。</div>;
  return (
    <ul className="conv-list" aria-label="待我处理">
      {items.map((t) => (
        <li key={`${t.kind}:${t.ref_id}`}>
          <Link to={t.link} onClick={onGo} className="row g6 wrap lnk-tx">
            <span className="u-chip c-a">{t.kindName}</span>
            <span>{t.title}</span>
            {t.blocked && <span className="sub">卡在：{t.blocked}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function AdvisorDrawer({ code = null }) {
  const { pathname, state, key } = useLocation();
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("chat");
  const [todos, setTodos] = useState(code ? null : []);
  const [convId, setConvId] = useState(undefined);   // undefined 加载中；null 新对话
  const [draft, setDraft] = useState("");             // #1432：从搜索或页面带进来的问题，填进输入框由本人发送
  const page = code ? pageContext(pathname) : "";

  useEffect(() => {
    if (!code) return;
    setTodos(null);
    api.myTasks({ brief: true }).then((d) => setTodos(projectTodos(d, code))).catch(() => setTodos([]));
  }, [code, pathname]);

  // 切项目时重新取会话；同一项目里切页不换会话
  useEffect(() => {
    setConvId(undefined);
    if (!open || !code) return undefined;
    let alive = true;
    api.conversations(code).then((list) => alive && setConvId(pickConversation(list)?.id ?? null))
      .catch(() => alive && setConvId(null));
    return () => { alive = false; };
  }, [code, open]);

  useEffect(() => {      // 左栏“对话”入口（X15）
    const f = (e) => { setOpen(true); setDraft(e.detail?.ask || ""); };   // #1432：页面上“问顾问”带入问题文字
    window.addEventListener(ADVISOR_OPEN, f);
    return () => window.removeEventListener(ADVISOR_OPEN, f);
  }, []);

  useEffect(() => {      // 全局搜索“在顾问对话里问”带 openAdvisor 进来时自动打开抽屉（六期 A157 CS12、#1236）
    if (state?.openAdvisor) { setOpen(true); setDraft(state.ask || ""); }
  }, [state, key]);

  const close = useCallback(() => setOpen(false), []);
  const onConv = useCallback((c) => setConvId(c.id), []);

  const n = todos?.length || 0;
  return (
    <>
      {/* 六期 A139：右上角固定，所有页面都有 */}
      <button type="button" className="u-btn pri adv-fab" aria-label="打开顾问对话" onClick={() => setOpen(true)}>
        顾问对话{n > 0 && <span className="u-chip c-a ml6">待我处理 {n}</span>}
      </button>
      {open && (
        <Drawer title="顾问对话" onClose={close}>
          <ModelDownBar />
          {/* #2009 60-v10 顾问对话抽屉说明句（资质边界用语） */}
          <div className="sub" role="note" aria-label="顾问对话说明">可以问知识口径、请我改写段落、解释差距分析写法；回答只作差距分析、符合性初判和整改建议的参考 · 经网关调用公司私有化模型 · {code ? "只读本项目与知识库" : "只读知识库"}</div>
          {!code ? <KbAsk draft={draft} /> : (
            <>
              <nav className="u-tabs" aria-label="抽屉分类">
                <button type="button" className={tab === "chat" ? "on" : undefined} onClick={() => setTab("chat")}>对话</button>
                <button type="button" className={tab === "todo" ? "on" : undefined} onClick={() => setTab("todo")}>待我处理（{n}）</button>
              </nav>
              {tab === "todo" ? <Todos items={todos} onGo={close} /> : (
                <>
                  <div className="sub" role="status">当前页：{page} · 提问会带上这一页，回复均为草稿</div>
                  {convId === undefined ? <Loading inline />
                    : <AdvisorChat code={code} page={page} convId={convId} onConv={onConv} draft={draft} />}
                </>
              )}
            </>
          )}
        </Drawer>
      )}
    </>
  );
}
