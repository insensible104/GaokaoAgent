# Nanobot Alignment Full Run

日期：2026-08-07

范围：PathFinder Agent Harness 第二批 Nanobot 对齐实现，不是录取效果实验。

## PLAN

以 Nanobot 当前公开主线的 streaming、durable message delivery、automation/goal、SSRF/sandbox/pairing 为本轮对齐目标；保留 PathFinder Case/Run/RunEvent/Evidence/Claim/Gate/Replay 作为领域事实来源。

## MINI_RUN

新增和相关 Harness 测试覆盖：

- Provider SSE、typed delta、`[DONE]`、timeout/disconnect/rate-limit：通过。
- SQLite WAL durable bus：跨实例、lease recovery、retry/dead-letter、幂等和脱敏：通过。
- Automation/Trigger/Goal：interval、matcher、at-least-once、backoff、cancel、checkpoint/resume：通过。
- SSRF、sandbox decision、allowFrom/pairing：通过。
- ChannelManager、Worker durable message claim/ack、AsyncAgentRunner：通过。

## FULL_RUN

命令：

```text
$env:PATHFINDER_HARNESS_INSTALL_LEGACY_DEPS='0'
$env:PATHFINDER_HARNESS_MODEL_PROVIDER='none'
$env:PATHFINDER_HARNESS_RECOMMENDATION_FLOW='none'
$env:HARNESS_API_PORT='18083'
docker compose -p pf_nanobot_20260807 -f docker-compose.harness.yml up -d --build api worker
```

结果：

- API/Worker images build 成功。
- API health：`ok`。
- API ready：`ready`。
- Fixture Run：`completed`。
- Run events：`9`。
- Replay：`true`。
- 组合测试后已执行 compose down，未留下运行中的容器。

## MONITOR

两个容器均达到 healthy。Worker 独立 claim/execute Run，API 独立提供 command/query/SSE；本轮使用 `model_provider=none`，没有网络模型调用。

## AUDIT

- `backend/tests`：`285 passed, 2 warnings`。
- 独立 import-boundary smoke：`5 passed, 1 warning`。
- `compileall`：通过。
- Ruff E/F：通过。
- `git diff --check`：通过。
- 用户此前暴露的 DeepSeek key 在仓库搜索中为 `0` 命中；没有写入任何文件。
- 全量 `backend`：`510 passed, 5 failed`。5 个失败来自旧项目 import-boundary 测试在全量收集顺序下被其他 legacy 测试提前加载重型依赖；该测试文件单独运行 `5 passed`。这不是本轮 Harness 对齐测试失败，但全量绿灯仍未达成。

## HANDOFF

本轮已消除 `stream=true -> 501`、进程内 MessageBus 和无 Automation/Security runtime 这三个明确缺口。仍未完成：WebSocket transport、Heartbeat、Dream consolidation、完整异步 AgentLoop 状态机、Provider Router 对 chat adapter 的统一生产接入、Nanobot 级中文 WebUI，以及全量 backend import-order 回归治理。

这些结果只证明构建、运行、隔离、重放和策略边界，不证明真实高考录取效果，也不证明真实 provider streaming 质量。
