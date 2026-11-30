// 五期 A23 资料上传体验：把上传失败翻成顾问看得懂的中文原因和下一步，判断能否一键重试。
// 机密级拦截只给命中类别和操作提示，不回显片段（红线 4：不回显原文）。

const RETRY_STATUS = new Set([0, 408, 429]);

export function failReason(e) {
  const status = e?.status ?? 0;
  const detail = e?.detail;
  if (status === 422 && detail?.blocked) {
    const categories = [...new Set((detail.findings || []).map((f) => f.label).filter(Boolean))];
    return {
      reason: `机密级检测拦截${categories.length ? `：${categories.join("、")}` : ""}，文件没有保存`,
      hint: "请在原文件里删去或改写这些内容（口令、密钥、IP 规划、个人信息样本等），另存后重新上传",
      blocked: true, categories, retry: false,
    };
  }
  const text = typeof detail === "string" ? detail : e?.message && !/^HTTP \d+$/.test(e.message) ? e.message : "";
  if (status === 0) return { reason: text || "网络中断，文件没有传完", hint: "检查网络后重试", retry: true };
  if (status >= 500) return { reason: "服务暂时不可用，文件没有保存", hint: "稍后重试；多次失败请联系管理员", retry: true };
  if (RETRY_STATUS.has(status)) return { reason: text || "服务忙，文件没有保存", hint: "稍后重试", retry: true };
  if (status === 409) {
    const dup = /已经上传过|已上传/.test(text);
    return { reason: text || "与已有资料冲突", hint: dup ? "不用再传；在列表里找到已有的那份" : "直接重试", retry: !dup };
  }
  if (status === 413) return { reason: text || "文件太大", hint: "拆分或压缩后重新上传", retry: false };
  if (status === 401) return { reason: "登录已过期", hint: "重新登录后重试", retry: false };
  if (status === 403 || status === 404) return { reason: text || "没有权限上传到这里", hint: "确认你是本项目成员", retry: false };
  return { reason: text || `上传失败（${status}）`, hint: "按提示修改文件后重新上传", retry: false };
}

// 上传前检查格式和大小，不符的直接标失败，不发请求
export function preCheck(file, accept, maxBytes) {
  const exts = accept.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
  const name = (file.name || "").toLowerCase();
  if (exts.length && !exts.some((x) => name.endsWith(x))) {
    return { reason: "不支持这种文件格式", hint: `支持 ${exts.join("、")}`, retry: false };
  }
  if (maxBytes && file.size > maxBytes) {
    return { reason: `文件超过 ${Math.round(maxBytes / 1024 / 1024)}MB`, hint: "拆分或压缩后重新上传", retry: false };
  }
  return null;
}
