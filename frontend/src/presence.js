// 六期 #1859（总成附录 F.4）：多人编辑“正在编辑”通用 hook。只提示不阻止：保存照常走各自接口与乐观锁。
// 进入某段（focus / 开始改）调 enter(段落键)，离开调 leave；进入期间每 HEARTBEAT_MS 续期一次（服务端 TTL 60 秒）。
// 列表随推送通道 changed{tables:["presence"]} 重取；接口只给显示名与时间，不含正文。
import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "./api.js";
import { onChange } from "./push.js";

export const PRESENCE = "presence";
export const HEARTBEAT_MS = 20000;

export function presencePath(code, kind, obj, section) {
  const q = new URLSearchParams({ kind, obj });
  if (section) q.set("section", section);
  return `/api/projects/${encodeURIComponent(code)}/presence?${q}`;
}

// 纯逻辑：别人按段落分组 → { 段落键: [显示名…] }，本人不算，同一人同段只算一次
export function othersBySection(items) {
  const out = {};
  for (const it of items || []) {
    if (it.mine) continue;
    const names = (out[it.section] ||= []);
    if (!names.includes(it.display_name)) names.push(it.display_name);
  }
  return out;
}

// 段旁提示文字：一人“甲正在编辑”，两人“甲、乙正在编辑”，三人及以上“甲、乙等 3 人正在编辑”
export function presenceLabel(names) {
  if (!names || !names.length) return "";
  if (names.length <= 2) return `${names.join("、")}正在编辑`;
  return `${names.slice(0, 2).join("、")}等 ${names.length} 人正在编辑`;
}

export function usePresence(code, kind, obj) {
  const [items, setItems] = useState([]);
  const mine = useRef(new Set());
  const ok = Boolean(code && kind && obj);

  const load = useCallback(() => {
    if (!ok) return;
    request(presencePath(code, kind, obj), { method: "GET", cache: "no-store" })
      .then((d) => setItems(d?.items || []), () => {});   // 取不到只是少提示，不打扰编辑
  }, [code, kind, obj, ok]);

  const touch = useCallback((section) => request(`/api/projects/${encodeURIComponent(code)}/presence`, {
    method: "POST", body: JSON.stringify({ kind, obj, section }),
  }).catch(() => {}), [code, kind, obj]);   // 可忽略：登记失败只是少提示，TTL 到期自清

  useEffect(() => {
    if (!ok) return undefined;
    load();
    const off = onChange([PRESENCE], load);
    const held = mine.current;
    const beat = setInterval(() => { for (const s of held) touch(s); }, HEARTBEAT_MS);
    return () => {
      off();
      clearInterval(beat);
      for (const s of held) request(presencePath(code, kind, obj, s), { method: "DELETE" }).catch(() => {});   // 可忽略：释放失败只是多留一会提示，TTL 到期自清
      held.clear();
    };
  }, [ok, code, kind, obj, load, touch]);

  const enter = useCallback((section) => {
    if (!ok || mine.current.has(section)) return;
    mine.current.add(section);
    touch(section);
  }, [ok, touch]);

  const leave = useCallback((section) => {
    if (!mine.current.delete(section)) return;
    request(presencePath(code, kind, obj, section), { method: "DELETE" }).catch(() => {});   // 可忽略：释放失败只是多留一会提示，TTL 到期自清
  }, [code, kind, obj]);

  return { others: othersBySection(items), label: (section) => presenceLabel(othersBySection(items)[section]), enter, leave, reload: load };
}
