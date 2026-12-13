import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import App from "./App.jsx";
import { AuthProvider } from "./auth.jsx";
import ErrorBoundary, { installGlobalErrorReporting } from "./components/ErrorBoundary.jsx";
import LeaveGuard from "./components/LeaveGuard.jsx";
import "./theme.css";

// 六期 A184：根级错误边界（路由级在 App 的 Shell 里），未捕获异常与 Promise 拒绝一并上报（不含原文）
installGlobalErrorReporting();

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
