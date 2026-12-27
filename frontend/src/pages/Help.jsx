import { PageHeader } from "../components/kit.jsx";
import Practice from "../components/Practice.jsx";
import { KEYS } from "../hotkeys.js";

// issue 2071（负责人 12-23“按建议”）：帮助页——快捷键 + 练习项目入口。练习项目从项目列表底部移到这里（60-v10 项目列表只放项目卡），
// 练习功能本身不动（components/Practice.jsx）。入口：账户区菜单“帮助与快捷键”展开里的“帮助页”。
export default function Help() {
  return (
    <div className="col g12">
      <PageHeader cap="帮助 · 全部角色" title="帮助与快捷键" desc="快捷键一览；新人可在练习项目里走一遍交付流程" />
      <section className="pnl pad" aria-label="快捷键">
        <h2 className="h2">快捷键</h2>
        <dl className="acct-keys sub">
          {KEYS.map(([k, v]) => [<dt key={`k:${k}`}><kbd>{k}</kbd></dt>, <dd key={`v:${k}`}>{v}</dd>])}
        </dl>
      </section>
      <Practice />
    </div>
  );
}
