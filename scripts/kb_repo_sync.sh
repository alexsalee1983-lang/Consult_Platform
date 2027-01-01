# shellcheck shell=bash
# #1856：kb_acquire_sync.sh 用的资料仓函数（被 source，不单独运行；测试 backend/tests/test_kb_acquire_sync_repo.py）。
# 资料仓在部署机上只读、只拉取：
#   kb_repo_align <仓> <另存目录>  fetch 后对齐到上游。本地领先或工作区有改动时，先把本地提交和改动另存成
#       <另存目录>/<时间>-<原 HEAD 前 12 位>/stall.bundle（同时留本地引用 refs/kb-sync-stall/<时间>/*），
#       再 reset --hard 到上游；未跟踪文件不动。失败返回 1。
#   kb_repo_publish <仓> <仓内相对路径> <源文件> <提交说明>  不碰工作区和本地分支，直接在上游最新提交上
#       生成一个只改这一个文件的提交并推送；被别人抢先推送就重取上游重做（最多 3 次）。上游已有同样内容则不提交。
# 调用方须定义 kb_sync_record（参数原样转给 python -m app.cli kb-sync-record，走审计 + 指标 + 告警）；
# 只传状态、数量和提交哈希，不传任何文件名或内容。状态文件 KB_SYNC_REPO_STATE 一行：时间 状态 领先 落后 HEAD 上游。
# 同一状态只记一次：持续失败不重复告警；从失败恢复记一条 ok；每次另存对齐都记一条 realign。

_kb_repo_state() {  # <状态> [领先 落后 HEAD 上游]
  [ -n "${KB_SYNC_REPO_STATE:-}" ] || return 0
  printf '%s %s %s\n' "$(date -Is)" "$1" "${*:2}" > "$KB_SYNC_REPO_STATE"
}

_kb_repo_prev() {
  [ -n "${KB_SYNC_REPO_STATE:-}" ] && [ -f "$KB_SYNC_REPO_STATE" ] && cut -d' ' -f2 "$KB_SYNC_REPO_STATE" || true
}

_kb_repo_fail() {  # <阶段>
  local prev
  prev="$(_kb_repo_prev)"
  echo "资料仓同步失败（阶段 $1），已告警，本轮跳过" >&2
  [ "$prev" = "fail:$1" ] || kb_sync_record --state fail --stage "$1" || true
  _kb_repo_state "fail:$1"
  return 1
}

_kb_repo_upstream() {  # <仓> → 例如 origin/main
  git -C "$1" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || echo origin/main
}

kb_repo_align() {
  local repo="$1" stall_root="$2" up head uhead ahead behind dirty stamp dir w prev
  git -C "$repo" fetch -q --prune "$(_kb_repo_upstream "$repo" | cut -d/ -f1)" || { _kb_repo_fail fetch; return 1; }
  up="$(_kb_repo_upstream "$repo")"
  head="$(git -C "$repo" rev-parse HEAD)" && uhead="$(git -C "$repo" rev-parse "$up")" || { _kb_repo_fail fetch; return 1; }
  read -r ahead behind < <(git -C "$repo" rev-list --left-right --count "HEAD...$up")
  dirty="$(git -C "$repo" status --porcelain --untracked-files=no | wc -l | tr -d ' ')"
  if [ "$ahead" -eq 0 ] && [ "$dirty" -eq 0 ]; then
    if [ "$behind" -gt 0 ]; then
      git -C "$repo" merge -q --ff-only "$up" || { _kb_repo_fail merge; return 1; }
    fi
    prev="$(_kb_repo_prev)"
    case "$prev" in fail:*) kb_sync_record --state ok --behind "$behind" --upstream "$uhead" || true ;; esac
    _kb_repo_state ok 0 "$behind" "$head" "$uhead"
    return 0
  fi
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dir="$stall_root/$stamp-${head:0:12}"
  mkdir -p "$dir" || { _kb_repo_fail save; return 1; }
  local refs=()
  if [ "$ahead" -gt 0 ]; then
    git -C "$repo" update-ref "refs/kb-sync-stall/$stamp/head" "$head" || { _kb_repo_fail save; return 1; }
    refs+=("refs/kb-sync-stall/$stamp/head")
  fi
  if [ "$dirty" -gt 0 ]; then
    w="$(git -C "$repo" stash create "kb_acquire_sync 另存工作区改动")" && [ -n "$w" ] \
      && git -C "$repo" update-ref "refs/kb-sync-stall/$stamp/worktree" "$w" || { _kb_repo_fail save; return 1; }
    refs+=("refs/kb-sync-stall/$stamp/worktree")
  fi
  git -C "$repo" bundle create -q "$dir/stall.bundle" "${refs[@]}" "^$uhead" 2>/dev/null \
    || git -C "$repo" bundle create "$dir/stall.bundle" "${refs[@]}" "^$uhead" >/dev/null 2>&1 \
    || { _kb_repo_fail save; return 1; }
  git -C "$repo" reset -q --hard "$up" || { _kb_repo_fail reset; return 1; }
  echo "资料仓分叉（领先 $ahead、落后 $behind、改动 $dirty 个文件），已另存到 $dir 并对齐到 $up"
  kb_sync_record --state realign --ahead "$ahead" --behind "$behind" --dirty "$dirty" \
    --head "$head" --upstream "$uhead" --saved "$(basename "$dir")" || true
  _kb_repo_state realign "$ahead" "$behind" "$head" "$uhead"
}

kb_repo_publish() {
  local repo="$1" rel="$2" src="$3" msg="$4" up remote branch base blob old idx tree c i
  up="$(_kb_repo_upstream "$repo")"
  remote="${up%%/*}" branch="${up#*/}"
  idx="$(git -C "$repo" rev-parse --absolute-git-dir)/kb_sync_publish.index"
  for i in 1 2 3; do
    git -C "$repo" fetch -q "$remote" || continue
    base="$(git -C "$repo" rev-parse "$up")"
    blob="$(git -C "$repo" hash-object -w "$src")"
    old="$(git -C "$repo" rev-parse -q --verify "$base:$rel" 2>/dev/null || true)"
    if [ "$blob" = "$old" ]; then
      echo "下发包无变化：$rel"
      return 0
    fi
    rm -f "$idx"
    GIT_INDEX_FILE="$idx" git -C "$repo" read-tree "$base" \
      && GIT_INDEX_FILE="$idx" git -C "$repo" update-index --add --cacheinfo "100644,$blob,$rel" \
      && tree="$(GIT_INDEX_FILE="$idx" git -C "$repo" write-tree)" \
      && c="$(git -C "$repo" commit-tree "$tree" -p "$base" -m "$msg")" || { rm -f "$idx"; return 1; }
    rm -f "$idx"
    if git -C "$repo" push -q "$remote" "$c:refs/heads/$branch"; then
      git -C "$repo" fetch -q "$remote" || true
      # 本地干净且不领先时顺手快进；否则留给下一轮 kb_repo_align
      if [ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] \
         && git -C "$repo" merge-base --is-ancestor HEAD "$c"; then
        git -C "$repo" merge -q --ff-only "$c" || true
      fi
      echo "下发包已推送：$rel"
      return 0
    fi
    echo "下发包推送被拒（第 $i 次），重取上游重做" >&2
  done
  return 1
}

# #2100：回传批次逐个导入。kb_returns_import <资料仓> <已完成记录> <容器内资料仓根> <入库发起人>
#   调用方须定义 cli（转给 python -m app.cli）和 kb_sync_record。成功记进已完成记录；失败记进 <已完成记录>.fail
#   （一行：批次 清单哈希 连续失败次数），连续失败满 KB_SYNC_FAIL_MAX（默认 3）次记 kb.sync.fail（阶段 import）告警一次，
#   并推“回传批次连续失败”报警卡（#2099），之后暂停重试这一批，不再每轮整批重跑；采集机重传（manifest.json 变了）或删掉 .fail 里这一行就重新导入。
#   #2541：导入成功时平台（kb-acquire-import）自己把这一批从报警卡上去掉，重传或删 .fail 行后重导成功也会关卡。
kb_returns_import() {
  local repo="$1" state="$2" croot="$3" as="$4" max="${KB_SYNC_FAIL_MAX:-3}" fails="$2.fail" m id sum n
  touch "$state" "$fails"
  for m in "$repo"/sources/returns/*/manifest.json; do
    [ -f "$m" ] || continue
    id="$(basename "$(dirname "$m")")"
    grep -qxF "$id" "$state" && continue
    sum="$(sha256sum "$m" | cut -d' ' -f1)"
    n="$(awk -v i="$id" -v s="$sum" '$1 == i && $2 == s { print $3 }' "$fails")"
    n="${n:-0}"
    if [ "$n" -ge "$max" ]; then
      echo "回传批次 $id 已连续失败 $n 次（已告警），暂停重试；重传或删 $fails 里这一行后再试"
      continue
    fi
    if cli kb-acquire-import "$croot/sources/returns/$id" --auto-manifest --as "$as"; then
      echo "$id" >> "$state"
      [ "$n" -eq 0 ] || kb_sync_record --state ok --stage import --batch "$id" || true   # #2099：失败过的成功了关报警卡
      n=0
      echo "回传批次 $id 已导入"
    else
      n=$((n + 1))
      echo "回传批次 $id 导入失败（连续第 $n 次），下轮重试"
    fi
    { awk -v i="$id" '$1 != i' "$fails"; [ "$n" -eq 0 ] || echo "$id $sum $n"; } > "$fails.tmp" && mv "$fails.tmp" "$fails"
    if [ "$n" -ge "$max" ]; then
      kb_sync_record --state fail --stage import --batch "$id" || true
    fi
  done
}
