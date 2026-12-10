'use strict';

const { record } = require('./events.cjs');

const primary = { accountId: 'first', email: 'first@example.test', hasRefreshToken: true };
const backup = { accountId: 'backup', email: 'backup+test@example.test', hasRefreshToken: true };
const projectQuota = (account) => {
  const now = Date.now();
  return {
    ...account, lastQuotaUpdatedAtMs: now,
    quotaSnapshot: { pools: [{ poolKey: 'shared_gemini_main', buckets: [
      { windowKey: 'weekly', remainingFraction: 0.9, resetAtMs: now + 86_400_000 },
      { windowKey: '5h', remainingFraction: 0.8, resetAtMs: now + 3_600_000 }
    ] }] }
  };
};

exports.getSharedAccountsManager = () => ({
  async detectCurrentActiveAccount() {
    return { email: primary.email, sources: { hostEmail: primary.email } };
  },
  getOverviewState() {
    const accounts = [primary, backup];
    return {
      activeAccountEmail: primary.email,
      accounts: process.env.SWITCHER_TEST_MODE === 'auto-switch' ? accounts.map(projectQuota) : accounts
    };
  },
  async refreshAccountQuota() {
    return { status: 'unchanged', ok: true, account: primary };
  },
  async switchActiveAccount(email, { restartClient, preCommitCheck, trigger }) {
    if (trigger === 'auto') {
      const check = await preCommitCheck({ phase: 'before_credential_write', preActiveEmail: primary.email });
      if (!check.ok) return { ...check, abortedBeforeWrite: true };
    }
    record('switch-called');
    const staged = await restartClient();
    if (staged.ok) record('worker-ready');
    if (!staged.ok || process.env.SWITCHER_TEST_MODE === 'failed-switch') {
      record('credentials-restored');
      return { ok: false, rolledBack: true, error: 'fixture-only secret' };
    }
    return { ok: true, restartPending: true };
  }
});
