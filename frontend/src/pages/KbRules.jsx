import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { access } from "../visibility.js";
import { Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import { useKbMeta } from "../components/kb.jsx";

// 五期 A52 规划与规则（知识中心改版方案 v3.1 第三节，咨询业务负责人）：v1 先只读列出现行的服务产品与行业；
// 新建 / 停用产品、行业、地区，新增来源，自动发布门槛与交付件自主度的页面编辑在后续工作项实现，
// 现阶段改动仍走仓库产品配置与运行层配置（系统管理员，须填理由）。
const RULES_CAP = { approve: "业务负责人审批", propose: "知识管理员提议", read: "项目经理只读" };

export default function KbRules() {
  const { user } = useAuth();
  const meta = useKbMeta();
  const [products, setProducts] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.catalogProducts().then(setProducts).catch(setError); }, []);
  if (!products || !meta) return <Loading error={error} />;
  return (
    <>
      <PageHeader cap={`知识中心 · ${RULES_CAP[access(user, "rules")] || "只读"}`} title="规划与规则" />
      <section className="pnl pad" aria-label="服务产品">
        <h2 className="h2">服务产品</h2>
        <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>编号</th><th>名称</th><th>版本</th><th>状态</th><th>模块</th><th>交付件</th></tr></thead>
          <tbody>
            {products.map((p) => (
              <tr key={p.code}>
                <td className="mono">{p.code}</td>
                <td>{p.name}</td>
                <td className="mono">{p.version}</td>
                <td><span className={`chip ${p.ready ? "c-g" : "c-a"}`}>{p.ready ? "可立项" : "筹备中"}</span>
                  {p.expert_review && <span className="chip c-a ml6">待专家复核</span>}</td>
                <td className="mono">{p.modules.length}</td>
                <td className="mono">{p.deliverables.length}</td>
              </tr>
            ))}
            {products.length === 0 && <tr><td colSpan={6} className="sub">产品配置有问题，暂无可列出的产品</td></tr>}
          </tbody>
        </table>
        </div>
      </section>
      <section className="pnl pad" aria-label="行业">
        <h2 className="h2">行业</h2>
        <div className="row g6 wrap">
          {(meta.industries || []).map((i) => <span key={i} className="chip">{i}</span>)}
        </div>
      </section>
      <div className="sub">新建或停用产品、行业、地区，新增来源，自动发布门槛和交付件自主度，页面编辑在下一步实现；
        现在的改动仍走产品配置变更和运行层配置（系统管理员操作，须填理由）。</div>
    </>
  );
}
