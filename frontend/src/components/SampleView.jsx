// 六期 issue 1741：总成 v3.5 附录 F.2 空态“看示例（BANK-A）”——打开只读示例（虚拟项目 BANK-A，“示例”水印，不进任何真实计数）。
// 示例只用前端静态数据：不建真实项目、不调后端、不碰权限；关闭后页面计数不变（AC-p59-onsite-ov-07）。
import { useState } from "react";
import Drawer from "./Drawer.jsx";

export const SAMPLE_PROJECT = "BANK-A";

// 空态里的入口按钮 + 只读示例层；children 是用示例数据渲染的只读视图
export function SampleEntry({ what, children }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="u-btn sm" onClick={() => setOpen(true)}>看示例（{SAMPLE_PROJECT}）</button>
      {open && (
        <Drawer title={`示例：${what}（虚拟项目 ${SAMPLE_PROJECT}，只读）`} onClose={() => setOpen(false)}>
          <div className="sample-box" aria-label="只读示例" data-sample="1">
            <span className="sample-mark" aria-hidden="true">示例</span>
            <span className="sub">这是示例数据，只读，不进任何真实计数。</span>
            {children}
          </div>
        </Drawer>
      )}
    </>
  );
}
