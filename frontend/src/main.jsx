import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import App from "./App.jsx";
import { installAccordion } from "./accordion.js";
import { AuthProvider } from "./auth.jsx";
import ErrorBoundary, { installGlobalErrorReporting } from "./components/ErrorBoundary.jsx";
import LeaveGuard from "./components/LeaveGuard.jsx";
import { applyDensity } from "./components/ListTools.jsx";
import { loadDensity } from "./listTools.js";
import "./theme.css";

// 六期 A184：根级错误边界（路由级在 App 的 Shell 里），未捕获异常与 Promise 拒绝一并上报（不含原文）
installGlobalErrorReporting();
applyDensity(loadDensity());   // 六期 A200：列表密度全平台一个开关，开页即生效

installAccordion();   // v10.2（总成 2.13 第 2 条）：同级折叠卡片只展开一个

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary root>
      <BrowserRouter>
        <AuthProvider>
          <LeaveGuard />
          <App />
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </React.StrictMode>,
);
