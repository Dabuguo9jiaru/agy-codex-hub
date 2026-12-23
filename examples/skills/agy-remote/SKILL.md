---
name: agy-remote
description: >-
  Inspect Antigravity Desktop account quotas and safely switch Desktop accounts
  from Antigravity Mobile, Web Remote Control, or CLI chats without a desktop
  side panel. Trigger via `/agy-remote` or when the user asks from mobile/chat
  to check AGY quota or switch the AGY Desktop account.
---

# `/agy-remote` — 手机端 / 对话流远程查额度与安全切号

用于在 **Antigravity Mobile（iOS / Android）**、**Web Remote Control** 或 **CLI** 等无桌面侧边栏的环境中，直接通过对话查询桌面端 AGY 号池额度并安全切换账号。

## 必须遵守的两步确认流程

1. **先查询状态（只读）**：
   - 调用 `agy-remote-status`（如用户只想看手机端可用号，传 `mobileOnly: true`；如用户想在手机上打开**可视化切号面板**，传 `openPanel: true`，并将返回的 `http://localhost:<port>/?token=...` 链接原样输出，用户在手机 App 点击即可在内置隔离预览窗口打开，15 分钟闲置自动关闭）。
   - 向用户简洁汇报：当前活跃账号、Gemini 5h/周余量、Claude/GPT 副池余量、手机远程保护是否开启、以及各候选号的 `手机可用` / `Enterprise` 状态。
2. **先预览再确认（禁止直接静默切号）**：
   - 若用户要求切号（指定邮箱/账号或“切最优号”），**先调用 `agy-remote-switch(accountId=..., confirm=false)`** 获取预览信息（目标邮箱、预计切换方式 `service_reload` 或 `full_restart`、是否标记 `手机可用`、是否为不支持手机端的 Enterprise 账号）。
   - 使用 `ask_question` 向用户确认（在 Antigravity Mobile 上会触发**原生锁屏推送通知**，用户可一键点击确认）：
     - 明确告知目标邮箱、切换方式、以及**是否会导致手机 Remote Control 断开需要换号重连**；
     - 若目标账号未标「手机可用」或为 Gemini Enterprise，必须加粗警示。
     - 若当前账号的 Claude/GPT 副池或本地 Codex 仍有余量，可将「暂不切号，改用同号副池/Codex 撑完」作为备选项。
3. **获批后执行切换**：
   - 仅在用户明确确认后，调用 `agy-remote-switch(accountId=..., confirm=true)`（若收到 `confirmation_required`，必须二次确认后再传 `confirmationId`；若收到 `deferred_codex_busy`，先告知有 Codex 任务运行中，仅在用户确认中断后再传 `forceIfCodexBusy=true`）。
   - 切号指令下发后，立即在回复中清晰列出**目标邮箱**与对应模式的重连步骤（原生手机 App：复制邮箱 → 在 App 切到同一 Google 账号 → 面容/指纹解锁主机；Web 远程：打开 `AccountChooser` 链接），确保用户在 WebRTC 断开前看到指引。
