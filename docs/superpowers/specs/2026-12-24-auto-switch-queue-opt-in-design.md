# Per-Account Smart-Switch Queue Opt-In / Exclusion Design

**Date**: 2026-12-24  
**Status**: Draft for User Review  
**Scope**: Antigravity (AGY) account pool & Codex account pool (backend persistence, smart-switch scheduling, MCP contracts, Dashboard/Sidebar UI, AGY Mobile Panel UI)

---

## 1. Problem & Goal

Both Antigravity (AGY) and Codex account pools currently include every usable account in their automatic smart-switch queue. Users who want to keep certain accounts reserved for manual use (e.g., a personal/secondary account whose quota should only be consumed on demand) have no way to exclude an account from automatic switching without removing it or disabling it completely.

**Goal**: Allow users to toggle any AGY or Codex account in or out of the smart-switch queue:

1. **Manual-only entry**: An excluded account is never automatically switched *into* by smart-switch (no proactive earliest-reset switch, no low-quota buffer switch, no quota-exhausted switch, no tail fallback, and no automatic "best/next" picker). Users must explicitly switch into it manually (or pin a Codex session to it).
2. **Existing rules on exit**: Once the user manually switches into an excluded account, normal usage rules apply. Proactive earliest-reset will not preempt the user off that manually entered account, while quota exhaustion / low-quota buffer triggers still automatically switch *out* to a healthy account that **is** in the smart-switch queue.
3. **Not part of the queue**: Excluded accounts do not occupy `#1 / #2 / Next / Fallback` queue positions, do not appear as `nextCandidate` / `fallbackCandidate` / `upcomingReset`, and do not trigger background calibration probes in AGY.
4. **Backward compatibility**: All existing accounts and newly logged-in / imported accounts default to **included** (`true`).

---

## 2. Data Model & Persistence

### 2.1 Antigravity (AGY) Accounts

- **Storage (`accounts.json` via `codex_mcp/agy/accounts.py`)**:
  - Add boolean field `autoSwitchEnabled` to each account record, defaulting to `True` when absent (`raw.get("autoSwitchEnabled") is not False`).
  - `_sanitize_imported_account`: preserve `autoSwitchEnabled` (default `True`).
  - Re-authentication / upsert flows (`enroll_oauth_account`, credential sync): preserve existing `autoSwitchEnabled` if the account already exists; default to `True` for newly created accounts.
  - `get_overview_state()`: emit `"autoSwitchEnabled": rec.get("autoSwitchEnabled") is not False` on every account dict.
  - Add `NativeAccountsManager.set_account_auto_switch_enabled(email_or_id: str, auto_switch_enabled: bool) -> dict[str, Any]` mirroring `set_account_mobile_ready`: validates store readability and account existence, updates `rec["autoSwitchEnabled"] = bool(auto_switch_enabled)`, saves atomically, and returns `{ok, accountId, email, autoSwitchEnabled}`.
- **Projection & Contract (`codex_mcp/agy/service.py`, `codex_mcp/agy_tools.py`, `codex_mcp/agy/contracts/v1.json`)**:
  - `definitions.account.properties`:
    - Add `"autoSwitchEnabled": { "type": "boolean" }` (not added to `required` for forward/backward schema tolerance; always emitted as boolean by `_project_account` and `_account`).
    - Add `"manual_only"` to `switchGroup.enum`.
  - `tools.set_auto_switch.inputSchema.properties`:
    - Add `"autoSwitchAccountId": { "type": "string", "minLength": 1, "maxLength": 256 }`.
    - Add `"autoSwitchEnabled": { "type": "boolean" }`.
  - `tools.set_auto_switch.outputSchema.properties`:
    - Add optional `"updatedAccountAutoSwitch"`: `{ accountId, email, autoSwitchEnabled }`.
  - `AgyService.set_auto_switch(args)`: handle `autoSwitchAccountId` + `autoSwitchEnabled`, call `self.manager.set_account_auto_switch_enabled(...)`, recompute `autoSwitch` state from updated `_automation_view()`, and attach `updatedAccountAutoSwitch` to the response.
  - `codex_mcp/agy_tools.py`: project `autoSwitchEnabled` in `_account()` and `updatedAccountAutoSwitch` in `_project()` for `set_auto_switch`.

### 2.2 Codex Accounts

- **Storage (`codex_accounts` in `codex_mcp/prefs.py` & `codex_mcp/account_pool.py`)**:
  - Do **not** overload existing `enabled` (which means completely disabled and blocks manual switch and per-session pinning).
  - Add `"auto_switch_enabled": {"type": "boolean"}` to `_CODEX_ACCOUNT_SCHEMA` in `codex_mcp/prefs.py`.
  - In `AccountPoolStore.normalize_accounts`: emit `"auto_switch_enabled": item.get("auto_switch_enabled", True) is not False`.
  - In `prepare_imported_profile` and `finalize_browser_login`: default new accounts to `"auto_switch_enabled": True`; preserve existing value on re-authentication.
- **API & MCP Boundary (`codex_mcp/server/schemas.py`, `codex_mcp/server/dispatch.py`, `codex_mcp/client.py`)**:
  - Extend `codex_app_accounts_remove` input schema (`schemas.py`) and handler (`dispatch.py`) with optional `"auto_switch_enabled": {"type": "boolean"}`.
  - Extend `CodexClient.update_account_config(account_id, *, enabled=None, priority=None, auto_switch_enabled=None)` to validate and persist `auto_switch_enabled` via `self.set_prefs({"codex_accounts": updated})`.
  - Include `"auto_switch_enabled": acc["auto_switch_enabled"]` in every item of `AccountPoolStore.build_status()["accounts"]`.
  - Include per-account `auto_switch_enabled` state in `CodexClient`'s telemetry revision fingerprint (`pool_fp`) so Sidebar and Dashboard sync immediately when toggled from either surface.

---

## 3. Smart-Switch Scheduling & Edge-Case Semantics

### 3.1 Antigravity (AGY) (`codex_mcp/agy/auto_switch.py`, `codex_mcp/agy/service.py`)

- **Helper**: `_is_auto_switch_included(account) -> bool`: returns `account.get("autoSwitchEnabled", True) is not False`.
- **Candidate Filtering**:
  - `rank_auto_switch_candidates(...)`: skip any account where `not _is_auto_switch_included(account)`. This uniformly excludes manual-only accounts from:
    - Tier 0 (`ready`) candidates,
    - `assumed_reset` promotion candidates,
    - `tail_only` emergency fallback candidates,
    - `select_auto_switch_candidate` (both proactive and reactive),
    - `_project_offload_advice` (`hasEligibleStandby`),
    - `remote_status` (`recommendedTarget`).
  - `upcoming_weekly_reset(...)`: skip any account where `not _is_auto_switch_included(account)`.
- **Canonical Ordering (`sort_accounts_by_switch_order`)**:
  - `0`: `"active"` — active account is always first, regardless of `autoSwitchEnabled`.
  - `1`: `"ready"` — queued, confirmed healthy.
  - `2`: `"assumed_reset"` — queued, weekly reset passed.
  - `3`: `"tail_fallback"` — queued, `0 < weekly < 5%`.
  - `4`: `"five_hour_limited"` — queued, `5h <= buffer`.
  - `5`: `"weekly_exhausted"` — queued, `weekly <= 0%`.
  - `6`: `"manual_only"` — `switchable is True` and `autoSwitchEnabled is False` (sorted deterministically by `email`/`accountId`).
  - `7`: `"unavailable"` — not switchable or missing quota.
- **Background Calibration (`_calibrate_single_assumed_reset_candidate`)**:
  - Already filters strictly to `switchGroup == "assumed_reset"`, so `"manual_only"` accounts never trigger automatic direct-API calibration probes.
- **Manual Entry & Automatic Exit**:
  - `switch_account(account_id)` and `remote_switch(account_id=<explicit>)`: remain fully allowed for `autoSwitchEnabled == False` accounts.
  - `remote_switch(account_id=None)`: uses `recommendedTarget` (from `nextCandidate`), so it never auto-selects a manual-only account.
  - While active on an excluded account (whether manually switched into or toggled off while already active):
    - `_qualifies_proactively` explicitly returns `False` when `active.get("autoSwitchEnabled") is False` (in addition to `manualPinnedEmail` set on manual switch), guaranteeing `proactiveEarliestReset` never preempts a manual-only account.
    - Buffer arming behaves identically to existing rules (respects low entry, arms once healthy).
    - Confirmed quota exhaustion (or armed low-quota buffer breach) automatically switches out to the top queued candidate.
    - If all other accounts are excluded, `AutoSwitchController` reports `blocked_no_candidates` (`no_eligible_candidates`) without switching.

### 3.2 Codex (`codex_mcp/account_pool.py`, `codex_mcp/client.py`)

- **Candidate Filtering (`AccountPoolStore._switch_candidates`)**:
  - Skip any account where `not acc["enabled"] or not acc["auto_switch_enabled"]`.
  - This uniformly excludes manual-only accounts from:
    - `pick_auto_switch_candidate` (low-quota guard, usage-limit auto-rotation, proactive earliest-reset, `switch_to_best_account`),
    - `pick_next_available_account` (`rotate_next_account`),
    - `pick_fallback_candidate`,
    - `pick_upcoming_reset_account`,
    - `build_status` (`best_account_id`, `best_account_label`, `auto_switch.next_candidate`, `auto_switch.fallback_candidate`, `auto_switch.upcoming_reset`).
- **Reset Countdown (`earliest_reset_timestamp`)**:
  - Skip paused accounts where `not acc["enabled"]` OR (`not acc["auto_switch_enabled"]` and `acc["id"] != active_id`).
  - Rationale: if the currently active manual-only account is paused, its own reset time still tells the user when the active account will unlock; non-active excluded accounts cannot be rotated to and must not promise automatic rotation recovery.
- **Pool Counts (`build_status`)**:
  - `healthy_accounts`: count accounts where `acc["enabled"] and (acc["auto_switch_enabled"] or acc["id"] == active["id"]) and has_auth and not paused and _quota_tier(view, min_remaining_percent) == "normal"`.
  - Add `auto_switch_accounts`: `sum(1 for i in items if i["enabled"] and i["auto_switch_enabled"])` for optional UI summary display.
- **Manual Entry, Session Pin & Automatic Exit**:
  - `switch_account(account_id, ..., manual_pin=True)`: allowed when `candidate["enabled"]` is `True`, regardless of `auto_switch_enabled`.
  - Per-session account binding (`codex_account_id` in session prefs / `account_routing.py`): allowed when `enabled` is `True`, regardless of `auto_switch_enabled`.
  - **Proactive Earliest-Reset Guard (`CodexClient.maybe_proactive_switch` / `proactive_switch_ready`)**: when `active["auto_switch_enabled"]` is `False`, do **not** proactively preempt the user to an earlier-resetting queued account (matching AGY's manual-entry stay behavior).
  - **Reactive Exit**: when the active manual-only account hits 5h low-quota buffer or `usageLimitExceeded`, existing auto-rotation triggers and switches out to the best healthy queued account (`auto_switch_enabled == True`). If no queued candidate is eligible, standard exhaustion disposition (`handback_local` / `wait_for_reset` / `ask_user_choice`) applies without switching into another excluded account.

---

## 4. UI & UX Design

### 4.1 AGY Account Cards (`ui/src/agy-accounts.ts`)

- Add `autoSwitchEnabled?: boolean` to `AgyAccountItem` and `"manual_only"` to `AgySwitchGroup`.
- Render a compact toggle pill in `.agy-card-name-row` matching `.agy-mobile-tag` styling (`data-agy-action="toggle-auto-switch"`, `data-agy-account-id`):
  - Included (`acc.autoSwitchEnabled !== false`): `✓ 自动切号` / `✓ Auto Queue` (`is-on` active style; tooltip explains clicking excludes this account from automatic switching).
  - Excluded (`acc.autoSwitchEnabled === false`): `仅手动` / `Manual Only` (muted/amber pill style; tooltip explains smart-switch will never enter this account automatically, switch manually to use, click to re-include).
- Available on **all** AGY cards (including the currently active card, so users can adjust its queue membership without switching away first).
- Queue rank pill (`orderPillHtml`): when `!acc.isActive && (acc.switchGroup === "manual_only" || acc.autoSwitchEnabled === false)`, do **not** increment `standbySeq` and omit `#1 / #2` rank badge (the `仅手动` pill already communicates its status clearly).
- Manual `切换` (`switch`) and `刷新` (`refresh-one`) buttons remain completely unaffected and enabled.
- Click handler calls `this.updateAutoSwitch({ autoSwitchAccountId: accountId, autoSwitchEnabled: !current })` and refreshes overview + shows toast feedback.

### 4.2 AGY Mobile Panel (`codex_mcp/agy/mobile_panel.py`)

- Allow `autoSwitchAccountId` and `autoSwitchEnabled` in the `/api/settings` patch handler (`_ALLOWED_SETTINGS_KEYS` / validation).
- Render the same `✓ 自动切号` / `仅手动` toggle pill on each mobile account card alongside `手机可用`, calling `updateSettings({ autoSwitchAccountId, autoSwitchEnabled })`.
- Keep manual `切换到此号` enabled for `manual_only` accounts.

### 4.3 Codex Account Cards (`ui/src/shared.ts`, `ui/src/dashboard.ts`, `ui/src/sidebar.ts`)

- Add `auto_switch_enabled?: boolean` to `CodexAccountEntry` and `auto_switch_accounts?: number` to `AccountPoolStatus` in `ui/src/shared.ts`.
- Render the matching compact toggle pill in `.agy-card-name-row` (`data-acc-auto-switch="${prefix}"`, `data-acc-id="${acc.id}"`):
  - Included (`acc.auto_switch_enabled !== false`): `✓ 自动切号` / `✓ Auto Queue` (`is-on`).
  - Excluded (`acc.auto_switch_enabled === false`): `仅手动` / `Manual Only`.
- Account sorting in `renderAccountPoolPanel`:
  - `active` (0) → queued accounts (`1..4`) → manual-only accounts (`4.5`, excluded from `codexStandbySeq` `#1/#2` numbering) → disabled / missing-auth (`5`).
- Manual `切换` (`data-acc-switch`) and Sidebar `绑定此会话` (`data-acc-pin`) remain enabled for `auto_switch_enabled === false` accounts (still gated only on `acc.enabled && acc.has_auth`).
- Click handlers in `ui/src/dashboard.ts` and `ui/src/sidebar.ts` call `MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE` with `{ account_id, auto_switch_enabled: !current }`, update `accountPoolData` from `res.pool`, re-render, and show toast feedback.

### 4.4 Internationalization (`ui/src/i18n.ts`)

Add bilingual (`zh` & `en`) strings:
- `autoQueueBtnOn`: `✓ 自动切号` / `✓ Auto Queue`
- `autoQueueBtnOff`: `仅手动` / `Manual Only`
- `autoQueueTipOn`: `已加入智能切号队列；点击移出队列（改为仅手动切入）` / `In smart-switch queue; click to exclude (manual switch only)`
- `autoQueueTipOff`: `已排除出智能切号队列，仅可手动切入使用（额度耗尽后仍会自动切出）；点击重新加入队列` / `Excluded from smart-switch queue — switch manually to use (still auto-switches out on exhaustion); click to re-include`
- `autoQueueToastOn`: `已加入智能切号队列` / `Added to smart-switch queue`
- `autoQueueToastOff`: `已移出智能切号队列（仅手动切入）` / `Excluded from smart-switch queue (manual only)`

---

## 5. Error Handling & Edge Cases

- **All accounts excluded**: Allowed. Auto-switch cleanly reports `blocked_no_candidates` (`no_eligible_candidates`) rather than throwing errors or violating user intent by entering an excluded account.
- **Toggling the currently active account**: Allowed. Does not trigger an immediate switch away; merely determines whether future auto-switches can return to it and suppresses proactive earliest-reset preemption while active on it.
- **Invalid/unknown `account_id`**: AGY returns `{ok: false, reason: "account_not_found"}` without mutating state; Codex raises `ValueError("Unknown Codex account id: ...")`.
- **Legacy config files without the new field**: Both AGY (`accounts.json`) and Codex (`codex-mcp-dev-prefs.json`) treat missing values as `true` without requiring a migration script.
- **Atomic writes & concurrency**: Both `NativeAccountsManager` and `CodexClient` execute mutations under their existing locks (`self._lock` / `self._lifecycle_lock`) with atomic JSON writes.

---

## 6. Testing & Verification Plan

1. **AGY Backend & Contract Tests (`tests/test_agy_accounts_and_auto_switch.py`, `tests/test_agy_bridge.py`, `tests/test_agy_mobile_remote.py`)**:
   - Default `autoSwitchEnabled=True` on legacy records and newly enrolled OAuth accounts; persistence across reload; preservation on re-auth.
   - `set_auto_switch` with `autoSwitchAccountId` / `autoSwitchEnabled` round-trips through `agy_tools` schema projection.
   - Excluded accounts skipped in `rank_auto_switch_candidates` (normal, `tail_only`, `allow_assumed_weekly_reset`), `select_auto_switch_candidate`, `upcoming_weekly_reset`, `_project_offload_advice`, `_calibrate_single_assumed_reset_candidate`, and `remote_status.recommendedTarget`.
   - `sort_accounts_by_switch_order` assigns `switchGroup="manual_only"` when standby and `"active"` when active.
   - Manual `switch_account` and explicit `remote_switch(account_id=...)` succeed on excluded accounts; implicit `remote_switch()` skips excluded accounts.
   - Active excluded account exhausts quota → `AutoSwitchController` automatically switches out to a queued candidate; when all others are excluded → `blocked_no_candidates`.
   - Mobile panel `/api/settings` accepts `autoSwitchAccountId` + `autoSwitchEnabled`.
2. **Codex Backend Tests (`tests/test_account_pool_switching.py`, `tests/test_prefs_and_reset_credit.py`, `tests/test_per_session_codex_accounts.py`)**:
   - `auto_switch_enabled` default `True`, schema validation in `PREFS_UPDATE_SCHEMA`, update via `codex_app_accounts_remove` / `update_account_config`.
   - Excluded accounts skipped by `pick_auto_switch_candidate`, `pick_next_available_account`, `pick_fallback_candidate`, `pick_upcoming_reset_account`, `rotate_next_account`, `switch_to_best_account`, and `build_status().auto_switch`.
   - Manual `switch_account` and per-session pin (`codex_account_id`) succeed on excluded accounts while `enabled=False` remains blocked.
   - Active excluded account is not preempted by `maybe_proactive_switch` / `proactive_switch_ready`, while low-quota / usage-limit exhaustion auto-rotates out to a queued account.
   - `earliest_reset_timestamp` ignores paused excluded standbys but retains a paused active excluded account.
3. **Frontend & Full Suite**:
   - `cd ui && npm run typecheck && npm run build`
   - `pytest` across the full repository test suite.
