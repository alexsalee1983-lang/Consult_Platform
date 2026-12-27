// 六期 A184（issue 1425）：长文本编辑的本地草稿与未保存登记。
// const { pending, restore, discard, clear } = useDraft(key, value, base, persist)
//   value：编辑中的值（不在编辑时传 null）；base：最后一次保存的值；persist：普通档 true、严格保护 false（不落盘）
//   编辑中且与 base 不同 → 写本机草稿并登记“未保存”；回到与 base 相同 → 清掉；保存成功或主动取消后调 clear()
//   pending：本机有上次没保存的草稿（且本次还没改过）→ 用 <DraftNotice> 提示恢复
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api.js";
import { fmtTime } from "../localDate.js";
import { clearLocalDraft, loadLocalDraft, sameValue, saveLocalDraft, setDirty } from "../resilience.js";

export function useDraft(key, value, base, persist = true) {
  const id = useId();
  const [stored, setStored] = useState(() => (persist && key ? loadLocalDraft(key) : null));
  const touched = useRef(false);   // 本次打开后改过：之后改回原样才清草稿（一直处于编辑态的表单刚载入时不误清）
  useEffect(() => { touched.current = false; setStored(persist && key ? loadLocalDraft(key) : null); }, [key, persist]);

  const editing = value !== null && value !== undefined;
  const changed = editing && base !== undefined && !sameValue(value, base);
  if (changed) touched.current = true;
  useEffect(() => {
    setDirty(id, changed);
    if (!persist || !key || !editing) return;
    if (changed) saveLocalDraft(key, value);
    else if (touched.current) clearLocalDraft(key);
  }, [id, key, persist, editing, changed, value]);
  useEffect(() => () => setDirty(id, false), [id]);

  const clear = useCallback(() => {
    if (key) clearLocalDraft(key);
    setStored(null);
    setDirty(id, false);
  }, [id, key]);
  const pending = !changed && !touched.current && stored && base !== undefined && !sameValue(stored.value, base) ? stored : null;
  return { pending, clear, dirty: changed };
}

// issue 2289：只知道项目码的表单用它判断能否落盘——普通档才存本机，严格保护或档位未知一律不落盘（只登记未保存）。
export function useTierPersist(code) {
  const [tier, setTier] = useState(null);
  useEffect(() => {
    let on = true;
    setTier(null);
    if (code) Promise.resolve().then(() => api.project(code)).then((p) => { if (on) setTier(p?.tier || null); }, () => {});
    return () => { on = false; };
  }, [code]);
  return Boolean(tier) && tier !== "strict";
}

export function DraftNotice({ draft, onRestore, onDiscard, what = "修改" }) {
  if (!draft) return null;
  return (
    <div className="row wrap g8 sub" role="status" aria-label="未保存的草稿">
      <span className="u-chip c-a">本机草稿</span>
      <span>{fmtTime(draft.at, { short: true })} 有一份未保存的{what}暂存在本机。</span>
      <button type="button" className="u-btn sm pri" onClick={onRestore}>恢复继续编辑</button>
      <button type="button" className="u-btn sm" onClick={onDiscard}>丢弃</button>
    </div>
  );
}
