// 六期 A187（走查 N-12）：地址带 #锚点 时滚到对应元素。SPA 里浏览器不会自己滚，目标区块又常在接口返回后才渲染，
// 所以按间隔重找，找到即滚、最多等 tries × every 毫秒；地址没有 hash 时什么也不做。
import { useEffect } from "react";
import { useLocation } from "react-router";

export function anchorId(hash) {
  if (!hash || hash.length < 2) return "";
  try { return decodeURIComponent(hash.slice(1)); } catch { return hash.slice(1); }
}

export function useHashScroll({ tries = 40, every = 100 } = {}) {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    const id = anchorId(hash);
    if (!id) return undefined;
    let n = 0;
    const find = () => {
      const target = document.getElementById(id);
      if (target) { target.scrollIntoView?.({ block: "start" }); return true; }
      return ++n >= tries;
    };
    if (find()) return undefined;
    const t = setInterval(() => { if (find()) clearInterval(t); }, every);
    return () => clearInterval(t);
  }, [pathname, hash, tries, every]);
}
