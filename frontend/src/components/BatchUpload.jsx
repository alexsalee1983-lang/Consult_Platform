import { useEffect, useRef, useState } from "react";
import { failReason, preCheck } from "../uploadQueue.js";

// 五期 A23 批量上传：一次选多个（或拖入多个），逐个上传并显示进度；
// 失败给中文原因和下一步，可重试的一键重试；机密级拦截只列类别，不回显原文。
// send(file, onProgress) 返回 Promise；onDone(result, file) 每成功一个调用一次；doneText(result) 成功后的说明。
let seq = 0;
const STATE = {
  queued: ["等待", "u-chip c-n"], uploading: ["上传中", "u-chip c-a"], done: ["已收到", "u-chip c-g"], failed: ["失败", "u-chip c-r"],
};

export default function BatchUpload({ accept, maxBytes, send, onDone, doneText, disabled, compact, icon, label = "拖入文件，或点击选择（可多选）", children }) {
  const input = useRef(null);
  const [items, setItems] = useState([]);
  const patch = (id, p) => setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...p } : x)));

  function add(list) {
    const files = [...(list || [])];
    if (input.current) input.current.value = "";
    if (!files.length) return;
    setItems((xs) => [...xs.filter((x) => x.status !== "done"), ...files.map((file) => {
      const bad = preCheck(file, accept || "", maxBytes);
      return { id: ++seq, file, status: bad ? "failed" : "queued", progress: 0, fail: bad, note: "" };
    })]);
  }

  // 逐个上传：没有在传的就取下一个排队的
  const running = items.some((x) => x.status === "uploading");
  const next = items.find((x) => x.status === "queued");
  useEffect(() => {
    if (running || !next) return;
    const { id, file } = next;
    patch(id, { status: "uploading", progress: 0, fail: null });
    send(file, (p) => patch(id, { progress: p }))
      .then((r) => { patch(id, { status: "done", progress: 1, note: doneText ? doneText(r) : "" }); onDone?.(r, file); })
      .catch((e) => patch(id, { status: "failed", fail: failReason(e) }));
  }, [running, next?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const retry = (id) => patch(id, { status: "queued", fail: null, progress: 0 });
  const retryable = items.filter((x) => x.status === "failed" && x.fail?.retry);
  const busy = running || !!next;
  const failed = items.filter((x) => x.status === "failed").length;
  const done = items.filter((x) => x.status === "done").length;

  return (
    <div className="upq">
      {compact ? (
        <button type="button" className="u-btn sm" disabled={disabled} onClick={() => input.current?.click()}>{label}</button>
      ) : (
        <label className={`drop${disabled ? " busy" : ""}`}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.preventDefault(); if (!disabled) add(e.dataTransfer.files); }}>
          {icon && <span className="drop-ic" aria-hidden="true">{icon}</span>}
          <span style={{ fontWeight: 700 }}>{label}</span>
          {children}
        </label>
      )}
      <input ref={input} type="file" multiple hidden accept={accept} disabled={disabled}
        aria-label="选择文件" onChange={(e) => add(e.target.files)} />
      {items.length > 0 && (
        <div aria-label="上传队列">
          <div className="row upq-head">
            <span className="sub" role="status">
              共 {items.length} 个 · 已收到 {done}{failed ? ` · 失败 ${failed}` : ""}{busy ? " · 上传中…" : ""}
            </span>
            {retryable.length > 1 && <button type="button" className="u-btn sm" onClick={() => retryable.forEach((x) => retry(x.id))}>全部重试（{retryable.length}）</button>}
            {!busy && <button type="button" className="u-btn sm" onClick={() => setItems([])}>清空列表</button>}
          </div>
          <ul className="lst upq-lst">
            {items.map((x) => {
              const [name, cls] = STATE[x.status];
              return (
                <li key={x.id} className="upq-row">
                  <div className="row">
                    <span className="upq-name">{x.file.name}</span>
                    <span className={cls}>{x.status === "uploading" ? `${name} ${Math.round(x.progress * 100)}%` : name}</span>
                    {x.status === "failed" && x.fail?.retry && <button type="button" className="u-btn sm" onClick={() => retry(x.id)}>重试</button>}
                  </div>
                  {x.status === "uploading" && <div className="bar"><i style={{ width: `${Math.round(x.progress * 100)}%`, background: "var(--amber)" }} /></div>}
                  {x.status === "done" && x.note && <div className="sub">{x.note}</div>}
                  {x.status === "failed" && x.fail && (
                    <div className="sub" role="alert">
                      <span className="err">{x.fail.reason}</span>{x.fail.hint ? `。${x.fail.hint}` : ""}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
