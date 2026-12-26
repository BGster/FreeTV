# FreeTV 仓库 Agent 约束

本文件约束所有在本仓库工作的会话与 worker。

## 必读

- 项目目标与架构方向：`docs/goals.md`
- 研发工作流程：`docs/workflow.md`
- 工单与决策台账：`ledger/`

## 硬约束

1. **需求工单**：有实质交付先登记 `ledger/tickets/<feature>.md` 并更新 `ledger/tickets/README.md` 索引；feature 名用语义化 kebab-case，不写顺序需求编号（rNN）。
2. **泳道隔离**：每个需求在独立 worktree 与 `feature/<slug>` 分支工作；主检出保持干净；不直接推 `develop` / `master`。
3. **不越权**：worker 不 push、不部署、不建 PR；`develop → master`、建 PR、tag、部署须用户当次显式触发。
4. **计划门禁**：命中 `docs/workflow.md` 计划门禁条件时，先落只读计划稿并获用户批准，再派实现。
5. **留痕**：里程碑、决策、经验教训及时写入 `ledger/` 或 `docs/`；图统一用 Mermaid，禁止 ASCII 画图。
6. **凭据安全**：文档、工单、汇报只写键名，绝不写凭据值。
7. **少问多做**：技术问题自行裁定并写「决定 + 理由 + 否决方案」；只上报业务口径、优先级、跨仓取舍、不可逆操作与授权门禁。
8. **证据汇报**：完成需附命令 / 实测 / diff 证据；长任务在关键节点主动汇报进度。
