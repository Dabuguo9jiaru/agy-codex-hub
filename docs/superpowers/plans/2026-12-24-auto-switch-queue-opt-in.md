# Per-Account Smart-Switch Queue Opt-In / Exclusion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow users to include or exclude individual Antigravity (AGY) and Codex accounts from automatic smart-switching so excluded accounts are strictly manual-entry while retaining normal quota-exhaustion auto-exit to queued accounts.

**Architecture:** Persist an independent per-account opt-in boolean (`autoSwitchEnabled` in AGY `accounts.json` and `auto_switch_enabled` in Codex `codex_accounts`, both defaulting to `True` for backward compatibility). Filter excluded accounts out of all automatic candidate pickers, queue ordering ranks, upcoming-reset projections, and background calibration while keeping manual switch and Codex per-session pinning fully enabled, and expose a one-click `✓ 自动切号 / 仅手动` toggle pill across AGY Dashboard/Sidebar, Codex Dashboard/Sidebar, and the AGY Mobile Panel.

**Tech Stack:** Python 3 (stdlib + pytest), JSON Schema (`codex_mcp/agy/contracts/v1.json`), TypeScript + esbuild (`ui/`).

**Spec:** `docs/superpowers/specs/2026-12-24-auto-switch-queue-opt-in-design.md`

## Global Constraints

- Default for all existing accounts (missing field) and newly added/imported accounts MUST be `True` (included in smart-switch queue).
- Re-authenticating an existing AGY or Codex account MUST preserve its existing `autoSwitchEnabled` / `auto_switch_enabled` value.
- Codex MUST NOT overload existing `enabled` (which blocks manual switch and session pin); use dedicated `auto_switch_enabled`.
- Excluded accounts MUST NEVER be automatically switched into (normal, proactive earliest-reset, low-quota buffer, tail fallback, assumed-reset, implicit `remote_switch()`, Codex `rotate_next_account` / `switch_to_best_account`).
- Excluded accounts MUST remain manually switchable (AGY `switch_account` & explicit `remote_switch(account_id=...)`, Codex `switch_account` & per-session pin).
- While active on an excluded account, proactive earliest-reset preemption MUST be suppressed, while quota exhaustion / armed low-quota buffer MUST still auto-switch out to a queued account.
- Never run `git push` automatically; all commits stay local until user acceptance.

---

## File Structure

- `codex_mcp/agy/accounts.py` — Persist `autoSwitchEnabled` (default `True`), expose in `get_overview_state()`, add `set_account_auto_switch_enabled()`.
- `codex_mcp/agy/contracts/v1.json` — Add `autoSwitchEnabled` and `switchGroup: "manual_only"` to `account`, plus `autoSwitchAccountId`/`autoSwitchEnabled`/`updatedAccountAutoSwitch` to `set_auto_switch`.
- `codex_mcp/agy/service.py` — Project `autoSwitchEnabled` in `_project_account()`, handle toggle in `set_auto_switch()`.
- `codex_mcp/agy_tools.py` — Project `autoSwitchEnabled` in `_account()` and `updatedAccountAutoSwitch` in `_project()`.
- `codex_mcp/agy/auto_switch.py` — Skip `autoSwitchEnabled is False` in `rank_auto_switch_candidates()`, `upcoming_weekly_reset()`, suppress proactive preemption in `_qualifies_proactively()`, emit `switchGroup = "manual_only"` in `sort_accounts_by_switch_order()`.
- `codex_mcp/agy/mobile_panel.py` — Allow `autoSwitchAccountId`/`autoSwitchEnabled` on `/api/settings` and render toggle pill on mobile cards.
- `codex_mcp/prefs.py` — Add `auto_switch_enabled` boolean to `_CODEX_ACCOUNT_SCHEMA`.
- `codex_mcp/account_pool.py` — Normalize/expose `auto_switch_enabled`, skip excluded accounts in `_switch_candidates()` and standby `earliest_reset_timestamp()`, count `auto_switch_accounts` & `healthy_accounts`.
- `codex_mcp/client.py` — Extend `update_account_config()` with `auto_switch_enabled`, suppress `maybe_proactive_switch()` when active account has `auto_switch_enabled=False`, include per-account `auto_switch_enabled` in telemetry `pool_fp`.
- `codex_mcp/server/schemas.py` & `codex_mcp/server/dispatch.py` — Extend `codex_app_accounts_remove` schema and handler with `auto_switch_enabled`.
- `ui/src/i18n.ts` — Add bilingual (`zh` / `en`) queue toggle labels, tooltips, and toasts.
- `ui/src/agy-accounts.ts` — Add `autoSwitchEnabled` & `"manual_only"` types, card toggle pill, `toggle-auto-switch` action, rank-skipping & fallback sort update.
- `ui/src/shared.ts` — Add `auto_switch_enabled` type, Codex card toggle pill, manual-only ordering & rank-skipping.
- `ui/src/dashboard.ts` & `ui/src/sidebar.ts` — Wire `data-acc-auto-switch` click handlers calling `codex-app-accounts-remove`.
- Tests: `tests/test_agy_accounts_and_auto_switch.py`, `tests/test_agy_bridge.py`, `tests/test_agy_mobile_remote.py`, `tests/test_account_pool_switching.py`, `tests/test_prefs_and_reset_credit.py`, `tests/test_per_session_codex_accounts.py`.

---

### Task 1: AGY Account Store, Contracts & MCP Tool Projection

**Files:**
- Modify: `codex_mcp/agy/accounts.py` (`_sanitize_imported_account`, `set_account_auto_switch_enabled`, `get_overview_state`)
- Modify: `codex_mcp/agy/contracts/v1.json` (`definitions.account`, `tools.set_auto_switch`)
- Modify: `codex_mcp/agy/service.py` (`_project_account`, `set_auto_switch`)
- Modify: `codex_mcp/agy_tools.py` (`_account`, `_project`)
- Test: `tests/test_agy_accounts_and_auto_switch.py`, `tests/test_agy_bridge.py`

**Interfaces:**
- Consumes: Existing `NativeAccountsManager._load_store`, `_save_store`, `_resolve_email_in_store`, `AgyService.set_auto_switch`, `agy_tools._project`.
- Produces:
  - `NativeAccountsManager.set_account_auto_switch_enabled(email_or_id: str, auto_switch_enabled: bool) -> dict[str, Any]`
  - Account overview field `autoSwitchEnabled: bool` (default `True`)
  - `agy-app-set-auto-switch` input keys `autoSwitchAccountId: str`, `autoSwitchEnabled: bool` and output key `updatedAccountAutoSwitch: {accountId, email, autoSwitchEnabled}`

- [ ] **Step 1: Write failing tests for AGY persistence, re-auth preservation, and MCP contract projection**

Add tests in `tests/test_agy_accounts_and_auto_switch.py`:

```python
def test_agy_auto_switch_enabled_defaults_persists_and_survives_reauth(tmp_path):
    mgr = NativeAccountsManager(data_dir=tmp_path)
    enroll = mgr.enroll_oauth_account(
        email="alpha@example.com",
        name="Alpha",
        refresh_token="rt-alpha-1",
    )
    assert enroll["ok"] is True

    ov = mgr.get_overview_state()
    acc = next(a for a in ov["accounts"] if a["email"] == "alpha@example.com")
    assert acc["autoSwitchEnabled"] is True

    res = mgr.set_account_auto_switch_enabled(acc["accountScopeKey"], False)
    assert res["ok"] is True
    assert res["email"] == "alpha@example.com"
    assert res["autoSwitchEnabled"] is False

    # Reload from disk and re-authenticate; autoSwitchEnabled=False must be preserved.
    mgr2 = NativeAccountsManager(data_dir=tmp_path)
    ov2 = mgr2.get_overview_state()
    assert next(a for a in ov2["accounts"] if a["email"] == "alpha@example.com")["autoSwitchEnabled"] is False

    reauth = mgr2.enroll_oauth_account(
        email="alpha@example.com",
        name="Alpha Renewed",
        refresh_token="rt-alpha-2",
    )
    assert reauth["ok"] is True and reauth["existed"] is True
    ov3 = mgr2.get_overview_state()
    assert next(a for a in ov3["accounts"] if a["email"] == "alpha@example.com")["autoSwitchEnabled"] is False

    missing = mgr2.set_account_auto_switch_enabled("nonexistent@example.com", False)
    assert missing == {"ok": False, "reason": "account_not_found"}
```

Add contract projection test in `tests/test_agy_bridge.py`:

```python
def test_agy_tools_project_auto_switch_enabled_and_update():
    from codex_mcp import agy_tools

    overview = agy_tools._project(
        "get_overview",
        {
            "schemaVersion": 1,
            "available": True,
            "active": {"email": "a@example.com", "source": "host_live"},
            "accounts": [
                {
                    "accountId": "acc-a",
                    "email": "a@example.com",
                    "name": "A",
                    "tierLabel": "Pro",
                    "isActive": True,
                    "switchable": False,
                    "switchBlockReason": "already_active",
                    "quotaUpdatedAtMs": 1_700_000_000_000,
                    "autoSwitchEnabled": False,
                    "switchGroup": "active",
                    "pools": [],
                },
                {
                    "accountId": "acc-b",
                    "email": "b@example.com",
                    "name": "B",
                    "tierLabel": "Pro",
                    "isActive": False,
                    "switchable": True,
                    "switchBlockReason": None,
                    "quotaUpdatedAtMs": 1_700_000_000_000,
                    "autoSwitchEnabled": False,
                    "switchGroup": "manual_only",
                    "pools": [],
                },
            ],
            "switchState": {"status": "idle", "targetEmail": None, "rollback": "not_needed", "messageCode": None},
        },
        {},
        None,
        False,
    )
    assert overview["accounts"][0]["autoSwitchEnabled"] is False
    assert overview["accounts"][1]["autoSwitchEnabled"] is False
    assert overview["accounts"][1]["switchGroup"] == "manual_only"

    updated = agy_tools._project(
        "set_auto_switch",
        {
            "schemaVersion": 1,
            "autoSwitch": {
                "enabled": True,
                "proactiveEarliestReset": True,
                "lowQuotaThresholdPct": 10,
                "status": "watching",
                "reasonCode": None,
                "cooldownUntilMs": None,
                "nextCandidate": None,
                "fallbackCandidate": None,
                "upcomingReset": None,
                "lastEvent": None,
            },
            "updatedAccountAutoSwitch": {
                "accountId": "acc-b",
                "email": "b@example.com",
                "autoSwitchEnabled": False,
            },
        },
        {},
        None,
        False,
    )
    assert updated["updatedAccountAutoSwitch"] == {
        "accountId": "acc-b",
        "email": "b@example.com",
        "autoSwitchEnabled": False,
    }
```

- [ ] **Step 2: Run targeted tests to verify they fail**

Run: `pytest tests/test_agy_accounts_and_auto_switch.py::test_agy_auto_switch_enabled_defaults_persists_and_survives_reauth tests/test_agy_bridge.py::test_agy_tools_project_auto_switch_enabled_and_update -v`
Expected: FAIL (`AttributeError: 'NativeAccountsManager' object has no attribute 'set_account_auto_switch_enabled'`, `KeyError: 'autoSwitchEnabled'`).

- [ ] **Step 3: Implement AGY account store, contract, service, and tool boundary changes**

1. In `codex_mcp/agy/accounts.py`:
   - In `_sanitize_imported_account`, add `"autoSwitchEnabled": raw.get("autoSwitchEnabled") is not False,` right after `"mobileReady": bool(raw.get("mobileReady")),`.
   - Right after `set_account_mobile_ready`, add:
```python
    def set_account_auto_switch_enabled(self, email_or_id: str, auto_switch_enabled: bool) -> dict[str, Any]:
        with self._lock:
            store = self._load_store()
            if store.get("_readFailed") is True:
                return {"ok": False, "reason": "store_read_failed"}
            target_email = self._resolve_email_in_store(store, email_or_id)
            if not target_email or target_email not in store["accounts"]:
                return {"ok": False, "reason": "account_not_found"}
            rec = store["accounts"][target_email]
            if not isinstance(rec, dict):
                return {"ok": False, "reason": "account_not_found"}
            rec["autoSwitchEnabled"] = bool(auto_switch_enabled)
            saved = self._save_store(store)
            return {
                "ok": saved,
                "accountId": rec.get("accountScopeKey") or build_account_scope_key(target_email),
                "email": target_email,
                "autoSwitchEnabled": bool(rec["autoSwitchEnabled"]),
            }
```
   - In `get_overview_state`, add `"autoSwitchEnabled": rec.get("autoSwitchEnabled") is not False,` alongside `"mobileReady"`.

2. In `codex_mcp/agy/contracts/v1.json`:
   - Under `definitions.account.properties`, add `"autoSwitchEnabled": { "type": "boolean" },` after `"mobileReady"`.
   - Under `definitions.account.properties.switchGroup.enum`, add `"manual_only"` before `"unavailable"`.
   - Under `tools.set_auto_switch.inputSchema.properties`, add:
```json
          "autoSwitchAccountId": { "type": "string", "minLength": 1, "maxLength": 256 },
          "autoSwitchEnabled": { "type": "boolean" },
```
   - Under `tools.set_auto_switch.outputSchema.properties`, add:
```json
          "updatedAccountAutoSwitch": {
            "type": ["object", "null"],
            "additionalProperties": false,
            "required": ["accountId", "email", "autoSwitchEnabled"],
            "properties": {
              "accountId": { "type": "string" },
              "email": { "type": "string" },
              "autoSwitchEnabled": { "type": "boolean" }
            }
          }
```

3. In `codex_mcp/agy/service.py`:
   - In `_project_account`, add `"autoSwitchEnabled": record.get("autoSwitchEnabled") is not False,` after `"mobileReady"`.
   - In `AgyService.set_auto_switch`, add `updated_auto_switch: dict[str, Any] | None = None`, handle:
```python
            if isinstance(args.get("autoSwitchAccountId"), str) and isinstance(args.get("autoSwitchEnabled"), bool):
                as_res = self.manager.set_account_auto_switch_enabled(
                    args["autoSwitchAccountId"], args["autoSwitchEnabled"],
                )
                if as_res.get("ok"):
                    updated_auto_switch = {
                        "accountId": as_res["accountId"],
                        "email": as_res["email"],
                        "autoSwitchEnabled": bool(as_res["autoSwitchEnabled"]),
                    }
```
   - Include `or updated_auto_switch is not None` in the `auto_state` refresh condition and attach `if updated_auto_switch is not None: out["updatedAccountAutoSwitch"] = updated_auto_switch`.

4. In `codex_mcp/agy_tools.py`:
   - In `_account`, add `"autoSwitchEnabled": value.get("autoSwitchEnabled") is not False,`.
   - In `_project` (`method == "set_auto_switch"`), project `updatedAccountAutoSwitch` identically to `updatedAccountMobileReady`:
```python
        upd_as = _object(data.get("updatedAccountAutoSwitch"))
        if upd_as:
            as_id, as_email = _account_id(upd_as.get("accountId")), _email(upd_as.get("email"))
            if as_id and as_email and isinstance(upd_as.get("autoSwitchEnabled"), bool):
                result["updatedAccountAutoSwitch"] = {
                    "accountId": as_id, "email": as_email, "autoSwitchEnabled": upd_as["autoSwitchEnabled"],
                }
```

- [ ] **Step 4: Run targeted tests to verify they pass**

Run: `pytest tests/test_agy_accounts_and_auto_switch.py::test_agy_auto_switch_enabled_defaults_persists_and_survives_reauth tests/test_agy_bridge.py::test_agy_tools_project_auto_switch_enabled_and_update -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 1**

```powershell
git add codex_mcp/agy/accounts.py codex_mcp/agy/contracts/v1.json codex_mcp/agy/service.py codex_mcp/agy_tools.py tests/test_agy_accounts_and_auto_switch.py tests/test_agy_bridge.py; if ($LASTEXITCODE -eq 0) { git commit -m "feat(agy): persist autoSwitchEnabled and extend set_auto_switch contract" }
```

---

### Task 2: AGY Smart-Switch Filtering, Canonical Ordering & Mobile Panel

**Files:**
- Modify: `codex_mcp/agy/auto_switch.py` (`sort_accounts_by_switch_order`, `_is_auto_switch_included`, `upcoming_weekly_reset`, `rank_auto_switch_candidates`, `AutoSwitchController._qualifies_proactively`)
- Modify: `codex_mcp/agy/mobile_panel.py` (`/api/settings` allowed keys, mobile card badge & click handler)
- Test: `tests/test_agy_accounts_and_auto_switch.py`, `tests/test_agy_mobile_remote.py`

**Interfaces:**
- Consumes: `autoSwitchEnabled: bool` on projected AGY account dicts (from Task 1), `AgyService.set_auto_switch` accepting `autoSwitchAccountId` / `autoSwitchEnabled`.
- Produces:
  - `sort_accounts_by_switch_order` returning `switchGroup == "manual_only"` (tier 6) for non-active switchable accounts with `autoSwitchEnabled is False` (tier 7 for `"unavailable"`).
  - `rank_auto_switch_candidates` & `upcoming_weekly_reset` excluding `autoSwitchEnabled is False`.
  - `AutoSwitchController._qualifies_proactively` returning `False` when active account has `autoSwitchEnabled is False`.
  - Mobile panel `/api/settings` accepting `autoSwitchAccountId` + `autoSwitchEnabled` and rendering `toggle-auto-switch` button.

- [ ] **Step 1: Write failing tests for AGY auto-switch filtering, manual-entry/auto-exit, and mobile panel**

Add tests in `tests/test_agy_accounts_and_auto_switch.py`:

```python
def test_agy_manual_only_excluded_from_candidates_ordering_and_upcoming_reset():
    now_ms = 1_700_000_000_000
    active = _make_acc("active@example.com", active=True, h5=50, w7=60, w_reset=now_ms + 72 * 3600_000)
    excluded_ready = _make_acc("manual@example.com", h5=100, w7=100, w_reset=now_ms + 12 * 3600_000)
    excluded_ready["autoSwitchEnabled"] = False
    excluded_tail = _make_acc("manual-tail@example.com", h5=100, w7=3, w_reset=now_ms + 10 * 3600_000)
    excluded_tail["autoSwitchEnabled"] = False
    excluded_exhausted = _make_acc("manual-empty@example.com", h5=0, w7=0, w_reset=now_ms + 2 * 3600_000)
    excluded_exhausted["autoSwitchEnabled"] = False
    queued_ready = _make_acc("queued@example.com", h5=80, w7=80, w_reset=now_ms + 48 * 3600_000)
    accounts = [active, excluded_ready, excluded_tail, excluded_exhausted, queued_ready]

    ranked = rank_auto_switch_candidates(accounts, "active@example.com", now_ms)
    assert [c["email"] for c in ranked] == ["queued@example.com"]

    tail_ranked = rank_auto_switch_candidates(accounts, "active@example.com", now_ms, tail_only=True)
    assert tail_ranked == []

    assert upcoming_weekly_reset(accounts, "active@example.com", now_ms) is None

    ordered = sort_accounts_by_switch_order(accounts, "active@example.com", now_ms)
    groups = {a["email"]: a["switchGroup"] for a in ordered}
    assert groups["active@example.com"] == "active"
    assert groups["queued@example.com"] == "ready"
    assert groups["manual@example.com"] == "manual_only"
    assert groups["manual-tail@example.com"] == "manual_only"
    assert groups["manual-empty@example.com"] == "manual_only"
    assert [a["email"] for a in ordered[:2]] == ["active@example.com", "queued@example.com"]


def test_agy_active_manual_only_suppresses_proactive_but_auto_exits_on_exhaustion(tmp_path):
    now_ms = 1_700_000_000_000
    active_manual = _make_acc("manual@example.com", active=True, h5=80, w7=90, w_reset=now_ms + 96 * 3600_000)
    active_manual["autoSwitchEnabled"] = False
    queued_earlier = _make_acc("queued@example.com", h5=90, w7=90, w_reset=now_ms + 12 * 3600_000)

    commits: list[dict] = []
    view = {
        "active": {"email": "manual@example.com", "source": "host_live"},
        "accounts": [active_manual, queued_earlier],
        "directBackupQueryEnabled": False,
        "mobileRemoteGuardEnabled": False,
        "switchPending": False,
    }
    ctrl = AutoSwitchController(
        data_dir=tmp_path,
        read_overview=lambda: view,
        probe_trajectories=lambda **kw: {"trajectories": [], "activeEmail": "manual@example.com"},
        read_host_quota=lambda v: v["accounts"][0],
        commit_switch=lambda req: (commits.append(req) or {"status": "restart_scheduled"}),
        now_ms_fn=lambda: now_ms,
        idle_required_ms=0,
    )
    ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10})
    ctrl.evaluate_once()
    assert commits == []  # Never proactively preempts an active manual-only account.

    # Now exhaust the manually-entered account -> must auto-switch OUT to queued account after 2-tick confirmation.
    active_manual["pools"][0]["fiveHour"]["remainingPct"] = 0
    ctrl.evaluate_once()
    ctrl.evaluate_once()
    assert len(commits) == 1
    assert commits[0]["targetEmail"] == "queued@example.com"


def test_agy_all_standbys_excluded_reports_blocked_no_candidates(tmp_path):
    now_ms = 1_700_000_000_000
    active = _make_acc("active@example.com", active=True, h5=0, w7=50, w_reset=now_ms + 72 * 3600_000)
    excluded = _make_acc("manual@example.com", h5=100, w7=100, w_reset=now_ms + 12 * 3600_000)
    excluded["autoSwitchEnabled"] = False
    commits: list[dict] = []
    view = {
        "active": {"email": "active@example.com", "source": "host_live"},
        "accounts": [active, excluded],
        "directBackupQueryEnabled": False,
        "mobileRemoteGuardEnabled": False,
        "switchPending": False,
    }
    ctrl = AutoSwitchController(
        data_dir=tmp_path,
        read_overview=lambda: view,
        probe_trajectories=lambda **kw: {"trajectories": [], "activeEmail": "active@example.com"},
        read_host_quota=lambda v: v["accounts"][0],
        commit_switch=lambda req: (commits.append(req) or {"status": "restart_scheduled"}),
        now_ms_fn=lambda: now_ms,
        idle_required_ms=0,
    )
    ctrl.configure({"enabled": True, "proactiveEarliestReset": True, "lowQuotaThresholdPct": 10})
    ctrl.evaluate_once()
    ctrl.evaluate_once()
    assert commits == []
    st = ctrl.state(view)
    assert st["status"] == "blocked_no_candidates"
    assert st["reasonCode"] == "no_eligible_candidates"
    assert st["nextCandidate"] is None
```

Add mobile panel settings test in `tests/test_agy_mobile_remote.py` verifying POST `/api/settings` forwards `autoSwitchAccountId` and `autoSwitchEnabled` and mobile HTML renders `toggle-auto-switch`.

- [ ] **Step 2: Run targeted tests to verify they fail**

Run: `pytest tests/test_agy_accounts_and_auto_switch.py -k "manual_only or all_standbys_excluded" tests/test_agy_mobile_remote.py -v`
Expected: FAIL on the newly added tests.

- [ ] **Step 3: Implement AGY auto-switch logic and mobile panel toggle**

1. In `codex_mcp/agy/auto_switch.py`:
   - Add helper:
```python
def _is_auto_switch_included(account: dict[str, Any] | None) -> bool:
    return isinstance(account, dict) and account.get("autoSwitchEnabled", True) is not False
```
   - In `sort_accounts_by_switch_order`:
     - Change `unavailable` tier tuple index from `6` to `7`.
     - Right after `if acc.get("switchable") is not True: annotated.append(((7, acc_id), "unavailable", acc)); continue`, insert:
```python
        if not _is_auto_switch_included(acc):
            annotated.append(((6, normalize_email(acc.get("email")), acc_id), "manual_only", acc))
            continue
```
     - Also update the second `unavailable` append (missing `w_pct` / `h_pct`) from `(6, acc_id)` to `(7, acc_id)`.
   - In `upcoming_weekly_reset`: skip `if not _is_auto_switch_included(account): continue`.
   - In `rank_auto_switch_candidates`: right after `if not _is_standby(account, active_email): continue`, add:
```python
        if not _is_auto_switch_included(account):
            continue
```
   - In `AutoSwitchController._qualifies_proactively`: add `or not _is_auto_switch_included(active)` inside the early-return `if (...)` guard.

2. In `codex_mcp/agy/mobile_panel.py`:
   - In card HTML rendering, build `queueBadge`:
```python
      const autoIn = acc.autoSwitchEnabled !== false;
      const queueBadge = `<button type="button" class="pill ${{autoIn ? "is-accent" : "is-warn"}}" data-act="toggle-auto-switch" data-id="${{esc(acc.accountId)}}" ${{state.busy ? "disabled" : ""}}>${{autoIn ? "✓ 自动切号" : "仅手动"}}</button>`;
```
     and render `${{queueBadge}}` in `.acc-tags` next to `${{mobileBadge}}`. Update `.acc-meta` to display `"仅手动切入"` when `!acc.isActive && acc.switchGroup === "manual_only"`.
   - In the click listener, add:
```javascript
    else if (act === "toggle-auto-switch") {{
      const acc = (state.ov?.accounts || []).find((a) => a.accountId === btn.dataset.id);
      if (acc) await updateSettings({{ autoSwitchAccountId: acc.accountId, autoSwitchEnabled: acc.autoSwitchEnabled === false }});
    }}
```
   - In `/api/settings` `allowed` set, add `"autoSwitchAccountId"` and `"autoSwitchEnabled"`.

- [ ] **Step 4: Run AGY test suite to verify all pass**

Run: `pytest tests/test_agy_accounts_and_auto_switch.py tests/test_agy_bridge.py tests/test_agy_mobile_remote.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit Task 2**

```powershell
git add codex_mcp/agy/auto_switch.py codex_mcp/agy/mobile_panel.py tests/test_agy_accounts_and_auto_switch.py tests/test_agy_mobile_remote.py; if ($LASTEXITCODE -eq 0) { git commit -m "feat(agy): exclude manual-only accounts from smart-switch queue and mobile panel" }
```

---

### Task 3: Codex Account Pool `auto_switch_enabled` Schema, Persistence & Scheduling

**Files:**
- Modify: `codex_mcp/prefs.py` (`_CODEX_ACCOUNT_SCHEMA`)
- Modify: `codex_mcp/account_pool.py` (`normalize_accounts`, `_switch_candidates`, `earliest_reset_timestamp`, `build_status`, `prepare_imported_profile`, `finalize_browser_login`)
- Modify: `codex_mcp/client.py` (`update_account_config`, `maybe_proactive_switch`, telemetry `pool_fp`)
- Modify: `codex_mcp/server/schemas.py` (`codex_app_accounts_remove`)
- Modify: `codex_mcp/server/dispatch.py` (`_handle_accounts_remove`)
- Test: `tests/test_account_pool_switching.py`, `tests/test_prefs_and_reset_credit.py`, `tests/test_per_session_codex_accounts.py`

**Interfaces:**
- Consumes: Existing `AccountPoolStore`, `CodexClient`, `PREFS_UPDATE_SCHEMA`, `_handle_accounts_remove`.
- Produces:
  - Codex account field `auto_switch_enabled: bool` (default `True`) in prefs schema, `normalize_accounts()`, and `build_status()["accounts"]`.
  - `build_status()["auto_switch_accounts"]: int`.
  - `CodexClient.update_account_config(account_id, *, enabled=None, priority=None, auto_switch_enabled=None)`.
  - `codex-app-accounts-remove` accepting `auto_switch_enabled: bool`.

- [ ] **Step 1: Write failing tests for Codex `auto_switch_enabled` persistence, filtering, manual switch, session pin, and proactive/exhaustion rules**

Add tests in `tests/test_account_pool_switching.py`:

```python
def test_codex_excluded_account_skipped_by_pickers_and_upcoming_but_allows_manual_switch(tmp_path):
    store = AccountPoolStore(tmp_path / "pool.json", profiles_root=tmp_path / "profiles")
    home_a = tmp_path / "a"; home_a.mkdir(); (home_a / "auth.json").write_text('{"tokens":{}}')
    home_b = tmp_path / "b"; home_b.mkdir(); (home_b / "auth.json").write_text('{"tokens":{}}')
    home_c = tmp_path / "c"; home_c.mkdir(); (home_c / "auth.json").write_text('{"tokens":{}}')
    configured = [
        {"id": "a", "label": "A", "codex_home": str(home_a), "enabled": True, "auto_switch_enabled": True},
        {"id": "b", "label": "B", "codex_home": str(home_b), "enabled": True, "auto_switch_enabled": False},
        {"id": "c", "label": "C", "codex_home": str(home_c), "enabled": True, "auto_switch_enabled": True},
    ]
    now = 1_700_000_000.0
    store.set_active_account("a", configured)
    store.record_account_quota("b", primary_remaining_percent=100, secondary_remaining_percent=100, secondary_resets_at=int(now + 3600), now_ts=now)
    store.record_account_quota("c", primary_remaining_percent=80, secondary_remaining_percent=80, secondary_resets_at=int(now + 7200), now_ts=now)

    # B resets earlier with higher quota, but is excluded -> must pick C.
    cand = store.pick_auto_switch_candidate(configured, now_ts=now, min_remaining_percent=5.0)
    assert cand is not None and cand["id"] == "c"

    # Pause B; earliest_reset_timestamp must ignore non-active excluded B.
    store.record_account_quota("b", primary_remaining_percent=0, resets_at=int(now + 600), secondary_remaining_percent=50, paused=True, now_ts=now)
    store.record_account_quota("c", primary_remaining_percent=0, resets_at=int(now + 1800), secondary_remaining_percent=50, paused=True, now_ts=now)
    ts, aid = store.earliest_reset_timestamp(configured, now_ts=now)
    assert (ts, aid) == (int(now + 1800), "c")

    # Manual switch INTO excluded B succeeds, and when active B is paused its own reset IS reported.
    target = store.set_active_account("b", configured)
    assert target["id"] == "b"
    ts_b, aid_b = store.earliest_reset_timestamp(configured, now_ts=now)
    assert (ts_b, aid_b) == (int(now + 600), "b")

    # Status exposes auto_switch_enabled and auto_switch_accounts.
    st = store.build_status(configured, rotation_enabled=True, now_ts=now)
    assert st["auto_switch_accounts"] == 2
    by_id = {x["id"]: x for x in st["accounts"]}
    assert by_id["a"]["auto_switch_enabled"] is True
    assert by_id["b"]["auto_switch_enabled"] is False
    assert by_id["c"]["auto_switch_enabled"] is True
```

Add client + dispatch + session-pin tests in `tests/test_account_pool_switching.py` (and `tests/test_per_session_codex_accounts.py`) verifying:
1. `_handle_accounts_remove` with `{"account_id": "b", "auto_switch_enabled": False}` persists `auto_switch_enabled=False` and returns updated pool.
2. `client.switch_account("b")` succeeds when `enabled=True, auto_switch_enabled=False`, whereas `enabled=False` still raises `ValueError`.
3. `client.maybe_proactive_switch()` returns `None` when active account has `auto_switch_enabled=False` (even after `manual_pin_until` expires and a queued account resets earlier).
4. Exhaustion / low-quota auto-rotation while active on `auto_switch_enabled=False` switches OUT to a queued healthy account, and refuses to switch into another `auto_switch_enabled=False` account.
5. Per-session pin (`codex_account_id="b"`) resolves cleanly as `"ready"` when `enabled=True, auto_switch_enabled=False`.

- [ ] **Step 2: Run targeted Codex tests to verify they fail**

Run: `pytest tests/test_account_pool_switching.py -k "excluded" tests/test_per_session_codex_accounts.py -k "excluded" -v`
Expected: FAIL.

- [ ] **Step 3: Implement Codex schema, pool, client, and MCP dispatch changes**

1. In `codex_mcp/prefs.py` (`_CODEX_ACCOUNT_SCHEMA`):
   Add `"auto_switch_enabled": {"type": "boolean"},` right after `"enabled": {"type": "boolean"},`.

2. In `codex_mcp/account_pool.py`:
   - In `normalize_accounts`: add `"auto_switch_enabled": item.get("auto_switch_enabled", True) is not False,` to each normalized row and to the fallback default row.
   - In `prepare_imported_profile` and `finalize_browser_login`: include `"auto_switch_enabled": True` on newly created entries (existing re-auth in `finalize_browser_login` already returns `dict(acc)` preserving `auto_switch_enabled`).
   - In `_switch_candidates`: change `if acc["id"] in excluded or not acc["enabled"]:` to `if acc["id"] in excluded or not acc["enabled"] or not acc["auto_switch_enabled"]:`.
   - In `earliest_reset_timestamp`: resolve `active_id = self.get_active_account(accounts, persist=False)["id"]` (inside lock or before loop) and skip `if not acc["enabled"] or (not acc["auto_switch_enabled"] and acc["id"] != active_id): continue`.
   - In `build_status`:
     - For `healthy_count`: check `if acc["enabled"] and (acc["auto_switch_enabled"] or acc["id"] == active["id"]) and has_auth and not paused and _quota_tier(view, min_remaining_percent) == "normal":`.
     - Add `"auto_switch_enabled": acc["auto_switch_enabled"],` to each item in `items`.
     - Add `"auto_switch_accounts": sum(1 for i in items if i["enabled"] and i["auto_switch_enabled"]),` to the returned status dict.

3. In `codex_mcp/client.py`:
   - In `maybe_proactive_switch`: change `if snapshot is None or not active["enabled"]:` to `if snapshot is None or not active["enabled"] or not active.get("auto_switch_enabled", True):`.
   - In `update_account_config`: add `auto_switch_enabled: bool | None = None`:
```python
                    if auto_switch_enabled is not None:
                        if not isinstance(auto_switch_enabled, bool):
                            raise ValueError("auto_switch_enabled must be a boolean.")
                        next_acc["auto_switch_enabled"] = auto_switch_enabled
```
   - In telemetry `pool_fp`: append `tuple((a.get("id"), a.get("auto_switch_enabled", True)) for a in pool_state.get("accounts") or ())` to the tuple so Dashboard/Sidebar polling detects queue toggles immediately.

4. In `codex_mcp/server/schemas.py` (`codex_app_accounts_remove`):
   - Add `"auto_switch_enabled": {"type": "boolean"},` to `inputSchema.properties`.

5. In `codex_mcp/server/dispatch.py` (`_handle_accounts_remove`):
   - Allow `"auto_switch_enabled"` in the accepted keys set:
```python
    unknown = args.keys() - {"account_id", "enabled", "priority", "auto_switch_enabled"}
```
   - Parse `auto_switch_enabled = _optional_bool(args, "auto_switch_enabled") if "auto_switch_enabled" in args else None` and pass `auto_switch_enabled=auto_switch_enabled` to `client.update_account_config(...)`.

- [ ] **Step 4: Run Codex test suite to verify all pass**

Run: `pytest tests/test_account_pool_switching.py tests/test_prefs_and_reset_credit.py tests/test_per_session_codex_accounts.py tests/test_codex_mcp.py -v`
Expected: All PASS.

- [ ] **Step 5: Commit Task 3**

```powershell
git add codex_mcp/prefs.py codex_mcp/account_pool.py codex_mcp/client.py codex_mcp/server/schemas.py codex_mcp/server/dispatch.py tests/test_account_pool_switching.py tests/test_prefs_and_reset_credit.py tests/test_per_session_codex_accounts.py; if ($LASTEXITCODE -eq 0) { git commit -m "feat(codex): add per-account auto_switch_enabled opt-in and exclusion" }
```

---

### Task 4: Frontend UI & Bilingual i18n (AGY + Codex Dashboard & Sidebar)

**Files:**
- Modify: `ui/src/i18n.ts`
- Modify: `ui/src/agy-accounts.ts`
- Modify: `ui/src/shared.ts`
- Modify: `ui/src/dashboard.ts`
- Modify: `ui/src/sidebar.ts`

**Interfaces:**
- Consumes:
  - AGY `autoSwitchEnabled: boolean`, `switchGroup: "manual_only"`, `agy-app-set-auto-switch({ autoSwitchAccountId, autoSwitchEnabled })` -> `updatedAccountAutoSwitch`.
  - Codex `auto_switch_enabled: boolean`, `auto_switch_accounts: number`, `codex-app-accounts-remove({ account_id, auto_switch_enabled })` -> `{ ok, pool }`.
- Produces:
  - Built bundles in `ui/` via `npm run typecheck && npm run build`.

- [ ] **Step 1: Add bilingual i18n strings in `ui/src/i18n.ts`**

Add to both `zh` and `en` dictionaries:
- `zh`:
  - `autoQueueBtnOn: "✓ 自动切号"`
  - `autoQueueBtnOff: "仅手动"`
  - `autoQueueTipOn: "已加入智能切号队列；点击移出队列（改为仅手动切入）"`
  - `autoQueueTipOff: "已排除出智能切号队列，仅可手动切入使用（额度耗尽后仍会自动切出）；点击重新加入队列"`
  - `autoQueueToastOn: "已加入智能切号队列"`
  - `autoQueueToastOff: "已移出智能切号队列（仅手动切入）"`
- `en`:
  - `autoQueueBtnOn: "✓ Auto Queue"`
  - `autoQueueBtnOff: "Manual Only"`
  - `autoQueueTipOn: "In smart-switch queue; click to exclude (manual switch only)"`
  - `autoQueueTipOff: "Excluded from smart-switch queue — switch manually to use (still auto-switches out on exhaustion); click to re-include"`
  - `autoQueueToastOn: "Added to smart-switch queue"`
  - `autoQueueToastOff: "Excluded from smart-switch queue (manual only)"`

- [ ] **Step 2: Update `ui/src/agy-accounts.ts`**

1. Types:
   - Add `"manual_only"` to `AgySwitchGroup`.
   - Add `autoSwitchEnabled?: boolean;` to `AgyAccountItem`.
   - Add `updatedAccountAutoSwitch?: { accountId: string; email: string; autoSwitchEnabled: boolean } | null;` to `AgySetAutoSwitchPayload`.
   - Extend `updateAutoSwitch` patch type with `autoSwitchAccountId?: string; autoSwitchEnabled?: boolean;`.
2. CSS:
   - Add `.agy-queue-tag` styles reusing `.agy-mobile-tag` geometry, with `.is-on` (accent tint) and `.is-manual` (warm/amber outline for clear visual distinction of manual-only accounts).
3. `sortAccounts` fallback:
   - In `rankBucket`: return `6` when `acc.autoSwitchEnabled === false` (for switchable non-active accounts) and `7` for `!acc.switchable` or missing quota.
4. `render()` standby sequence:
   - Compute `const isManualOnly = !acc.isActive && (acc.switchGroup === "manual_only" || acc.autoSwitchEnabled === false);`
   - Set `const order = acc.isActive || unavailable || isManualOnly ? null : ++standbySeq;`.
   - In `buildAccountCardHtml`: when `isManualOnly`, omit `orderPillHtml` (do not display `#1/#2` or "Unavailable"); render the interactive queue toggle button on **every** AGY card (active or standby):
```html
<button type="button" class="agy-queue-tag ${autoIncluded ? "is-on" : "is-manual"}" data-agy-action="toggle-auto-switch" data-agy-account-id="${escapeHtml(acc.accountId)}" title="${escapeHtml(autoIncluded ? t("autoQueueTipOn") : t("autoQueueTipOff"))}" ${this.autoSwitchSaving ? "disabled" : ""}>${escapeHtml(autoIncluded ? t("autoQueueBtnOn") : t("autoQueueBtnOff"))}</button>
```
5. Click action & persistence check:
   - In `handleClick`: handle `action === "toggle-auto-switch"` calling `this.updateAutoSwitch({ autoSwitchAccountId: accountId, autoSwitchEnabled: targetAcc.autoSwitchEnabled === false })`.
   - In `updateAutoSwitch`: verify `autoSwitchAccountPersistedOk` against `data.updatedAccountAutoSwitch`, optimistically update `acc.autoSwitchEnabled`, set `shouldRefreshOverview = true` when `patch.autoSwitchAccountId !== undefined` so `switchRank`/`switchGroup`/`offloadAdvice` re-sync cleanly, and toast `patch.autoSwitchEnabled ? t("autoQueueToastOn") : t("autoQueueToastOff")`.

- [ ] **Step 3: Update Codex account rendering in `ui/src/shared.ts` and click handlers in `ui/src/dashboard.ts` & `ui/src/sidebar.ts`**

1. In `ui/src/shared.ts`:
   - Add `auto_switch_enabled?: boolean;` to `CodexAccountEntry` and `auto_switch_accounts?: number;` to `AccountPoolPayload`.
   - In `renderAccountPoolPanel`:
     - In `orderedCodexAccounts` sort `rankOf(acc)`: return `4.5` when `!acc.is_active && acc.enabled && acc.has_auth && acc.auto_switch_enabled === false`.
     - For each card:
       - `const autoIncluded = acc.auto_switch_enabled !== false;`
       - `const isManualOnly = !isActive && acc.enabled && acc.has_auth && !autoIncluded;`
       - `const codexOrder = !multi || isActive || isCodexUnavail || isManualOnly ? null : ++codexStandbySeq;`
       - Omit `codexOrderPillHtml` when `isManualOnly`.
       - Render the interactive toggle pill in `.agy-card-name-row` (when `acc.enabled`):
```html
<button type="button" class="agy-queue-tag ${autoIncluded ? "is-on" : "is-manual"}" data-acc-auto-switch="${prefix}" data-acc-id="${escapeHtml(acc.id)}" title="${escapeHtml(autoIncluded ? t("autoQueueTipOn") : t("autoQueueTipOff"))}" ${busy ? "disabled" : ""}>${escapeHtml(autoIncluded ? t("autoQueueBtnOn") : t("autoQueueBtnOff"))}</button>
```
       - Keep manual switch (`data-acc-switch`) and Sidebar session pin (`data-acc-pin`) enabled for `isManualOnly` accounts.
2. In `ui/src/dashboard.ts`:
   - Handle `button.dataset.accAutoSwitch === "d"`: read current account's `auto_switch_enabled`, call `MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE` with `{ account_id: accId, auto_switch_enabled: nextVal }`, update `accountPoolData`, show toast `nextVal ? t("autoQueueToastOn") : t("autoQueueToastOff")`, and re-render.
3. In `ui/src/sidebar.ts`:
   - Handle `button.dataset.accAutoSwitch === "sb"`: same call, update `accountPoolData`, show toast, and call `renderHeaderPills()` + `renderDrawer()`.

- [ ] **Step 4: Run TypeScript typecheck and production UI build**

Run: `Set-Location ui; npm run typecheck; if ($LASTEXITCODE -eq 0) { npm run build }`
Expected: Exit code 0, zero TypeScript errors, CSP gate passes, bundled UI outputs updated.

- [ ] **Step 5: Commit Task 4**

```powershell
git add ui/; if ($LASTEXITCODE -eq 0) { git commit -m "feat(ui): add per-account smart-switch queue toggle for AGY and Codex" }
```

---

### Task 5: Full Regression Verification

**Files:**
- Verify all modified files & built artifacts.

- [ ] **Step 1: Run full pytest suite and UI typecheck/build**

Run: `pytest`
Expected: All tests PASS with 0 failures.

- [ ] **Step 2: Verify git status and commit log**

Run: `git status --short; git log -n 6 --oneline`
Expected: Clean working tree, local commits ready for user review (do NOT push).
