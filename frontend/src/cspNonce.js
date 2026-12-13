// #1393：CSP 的 style-src 不再放 'unsafe-inline'。React 的 style 属性走 CSSOM 不受限，
// 但 CodeMirror（style-mod）要往 <head> 插 <style>，须带本次请求的 nonce。
// nginx 用 sub_filter 把 index.html 里 meta 的占位符换成 $request_id（与 CSP 头里的 nonce 同值）。
const NONCE = /^[A-Za-z0-9+/_-]+={0,2}$/;

export function cspNonce(doc = globalThis.document) {
  const v = doc?.querySelector?.('meta[name="csp-nonce"]')?.content || "";
  return NONCE.test(v) && !v.startsWith("__") ? v : "";
}
