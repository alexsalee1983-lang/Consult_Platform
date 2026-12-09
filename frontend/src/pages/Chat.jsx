// 五期 A63 顾问对话 v2 全屏模式（docs/交付链人机分工与页面.md 第八节，示意 24）：原独立“顾问对话”屏并为抽屉的全屏模式。
// 左栏：本项目的对话 + 新对话；“不在项目里”的公司知识问答。中间对话、右栏“这次对话要落地的”。
// 不选 Agent、不显示模型名和提示词版本、没有“转交专业 Agent”按钮：路由与转交由平台在后台完成。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, TIER } from "../api.js";
import { advisorBackPath } from "../cockpitDrawer.js";
import AdvisorChat, { KbAsk } from "../components/AdvisorChat.jsx";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";

function shortTime(at) {
  return new Date(at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
}

export default function Chat({ code = null }) {
  const [q, setQ] = useSearchParams();
  const [project, setProject] = useState(null);
  const [convs, setConvs] = useState([]);
  const kbMode = !code || q.get("kb") === "1";
  const convId = Number(q.get("c")) || null;

  const from = q.get("from");   // 六期 A157（CS12）：展开前所在页，“收回抽屉”回那里
  const keep = (o) => (from ? { ...o, from } : o);
  const [error, setError] = useState(null);
  const { bad, load: track } = useFails();
  const loadConvs = useCallback(() => {
    if (code) track("convs", api.conversations(code), setConvs);
  }, [code, track]);
  const loadProject = useCallback(() => {
    if (!code) return;
    setError(null);
    api.project(code).then(setProject).catch(setError);
  }, [code]);
  useEffect(() => {
    loadProject();
    loadConvs();
  }, [loadProject, loadConvs]);

  const pick = (id) => setQ(keep(id ? { c: String(id) } : {}));
  const onConv = useCallback((c) => { setQ(keep({ c: String(c.id) }), { replace: true }); loadConvs(); }, [setQ, loadConvs, from]);   // eslint-disable-line react-hooks/exhaustive-deps
  const tier = TIER[project?.tier] || TIER.standard;

  // 取项目失败（含 404：不存在或非成员）给错误态和返回，不再显示只剩代号的空对话页
  if (code && error) {
    return (
      <>
        <PageHeader cap={code} title="顾问对话" />
        <ProjectLoading code={code} error={error} onRetry={loadProject} />
        {error.status !== 404 && <div className="row"><Link className="btn sm" to={advisorBackPath(code, from)}>返回</Link></div>}
      </>
    );
  }
  return (
    <>
      <PageHeader cap={code ? `${code} · ${project?.service || ""}` : "不在项目里"} title="顾问对话">
        {code && <span className={`chip ${tier.cls}`}>{tier.label}{project?.tier === "strict" ? " · 只用摘要卡与公司知识库，输出使用占位符" : " · 资料不出公司"}</span>}
        <span className="chip c-a">输出均为草稿 · 对话不直接改交付件</span>
        {code && <Link className="btn sm" to={advisorBackPath(code, from)} state={{ openAdvisor: true }}>收回抽屉</Link>}
      </PageHeader>
      <div className="chat-layout">
        <aside className="pnl pad chat-side" aria-label="对话列表">
          {code && (
            <>
              <div className="cap">本项目的对话</div>
              {bad.convs && <LoadFail what="对话列表" onRetry={loadConvs} />}
              <ul className="conv-list">
                {convs.map((c) => (
                  <li key={c.id}>
                    <button type="button" className={!kbMode && convId === c.id ? "on" : undefined} onClick={() => pick(c.id)}>
                      <span className="t">{c.title || "（未命名）"}</span>
                      <span className="sub">{shortTime(c.updated_at)}</span>
                    </button>
                  </li>
                ))}
                {convs.length === 0 && !bad.convs && <li><EmptyState title="还没有对话">在右侧输入框提问，就会开始第一段对话。</EmptyState></li>}
              </ul>
              <button type="button" className="btn" onClick={() => pick(null)}>＋ 新对话</button>
            </>
          )}
          <div className="cap mt8">不在项目里</div>
          <ul className="conv-list">
            <li>
              <button type="button" className={kbMode ? "on" : undefined} onClick={() => code && setQ(keep({ kb: "1" }))}>
                <span className="t">公司知识问答</span>
                <span className="sub">只用公司知识库，不带任何项目资料</span>
              </button>
            </li>
          </ul>
        </aside>
        <section className="pnl pad" aria-label={kbMode ? "公司知识问答" : "对话"}>
          {kbMode ? <KbAsk height="65vh" />
            : <AdvisorChat code={code} page="全屏" convId={convId} onConv={onConv} full height="65vh" />}
        </section>
      </div>
    </>
  );
}
