#!/usr/bin/env bash
# 镜像漏洞全量清单（#1388）：把 trivy JSON 结果按包统计成 Markdown，含暂无修复版本的条目，只统计不阻断。
# 用法：bash scripts/trivy_inventory.sh <trivy JSON> [镜像名]
# 每个包是否运行时可达、能否写进 .trivyignore.yaml，按 docs/安全扫描.md「暂无修复版本的处理」判断。
set -euo pipefail
json="$1"; img="${2:-}"
echo "## 镜像漏洞全量清单（含暂无修复版本）${img:+：\`$img\`}"
echo
jq -r '
  [.Results[]?.Vulnerabilities[]?] as $v
  | "高危 \([$v[] | select(.Severity=="HIGH")] | length) 条，严重 \([$v[] | select(.Severity=="CRITICAL")] | length) 条；"
    + "其中有修复版本 \([$v[] | select((.FixedVersion // "") != "")] | length) 条，暂无修复版本 \([$v[] | select((.FixedVersion // "") == "")] | length) 条。",
    "",
    "| 包 | 高危 | 严重 | 有修复版本 | 漏洞编号 |",
    "|---|---|---|---|---|",
    ($v | group_by(.PkgName)
        | map({pkg: .[0].PkgName,
               high: (map(select(.Severity=="HIGH")) | length),
               crit: (map(select(.Severity=="CRITICAL")) | length),
               fixed: (map(select((.FixedVersion // "") != "")) | length),
               ids: (map(.VulnerabilityID) | unique | join(" "))})
        | sort_by(-(.crit * 1000 + .high))[]
        | "| \(.pkg) | \(.high) | \(.crit) | \(.fixed) | \(.ids) |")
' "$json"
