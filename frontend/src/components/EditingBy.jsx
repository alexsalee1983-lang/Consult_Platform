// 六期 issue 1868（总成附录 F.4）：工作台段旁“〈某人〉正在编辑”。只提示不阻止，保存照常走乐观锁与冲突条。
import { useEffect } from "react";

// 进入编辑态（active=true）登记本段，退出或卸载时释放；pres 为 usePresence 的返回值，缺省时不做事
export function useEditPresence(pres, section, active) {
  const enter = pres?.enter;
  const leave = pres?.leave;
  useEffect(() => {
    if (!active || !enter || !section) return undefined;
    enter(section);
    return () => leave(section);
  }, [active, enter, leave, section]);
}

// 段旁提示：没有别人时什么都不显示
export default function EditingBy({ pres, section }) {
  const text = pres?.label ? pres.label(section) : "";
  if (!text) return null;
  return <span className="u-chip c-a" role="status" title="只是提示，不影响你编辑；同时保存会出冲突提示">{text}</span>;
}

export const outlineKey = "outline";
export const sectionKey = (seq) => `sec-${seq}`;
