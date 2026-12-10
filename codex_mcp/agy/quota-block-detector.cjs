'use strict';

const { loadViewerModule } = require('./viewer-config.cjs');

const idleStatuses = new Set(['IDLE', 'COMPLETED', 'FINISHED', 'ERROR', 'FAILED', 'CANCELED', 'CANCELLED']);
const cancelled = /\b(?:cancel(?:l?ed|lation)?|abort(?:ed)?|interrupt(?:ed|ion)?)\b/i;
const authError = /unauthenticated|unauthorized|permission[_ -]denied|invalid[_ -]grant|credential|\b(?:401|403)\b|auth(?:entication|orization)?[_ -](?:failed|required|expired)|\btoken (?:invalid|expired)\b/i;
const quotaExhausted = /resource[_ -]exhausted|\bquota\b.{0,55}\b(?:exhausted|exceeded|depleted|reached|used up)\b|\b(?:exhausted|exceeded|depleted|insufficient|out of)\b.{0,25}\bquota\b|\b(?:usage|quota) limit\b.{0,25}\b(?:reached|exceeded)\b|\b(?:usage limit|quota)\b.{0,25}\bno longer available\b/is;
const unsuccessfulStep = /error|failed|cancel|abort|running|pending|streaming|in_progress|queued/i;
const otherModel = /\b(?:claude|opus|sonnet|haiku|anthropic|gpt|openai|o[134]-mini|deepseek)\b/i;
const gemini = /\bgemini\b/i;
const transient = /\b(?:temporar(?:y|ily)|unavailable|service unavailable|500|502|503|504|bad gateway|timeout|timed out|econn\w*|network|overloaded|internal error|service error)\b/i;

function timestampMs(value) {
  if (Number.isFinite(value)) return value;
  if (Number.isFinite(Number(value?.seconds))) return Number(value.seconds) * 1000 + (Number(value.nanos) || 0) / 1e6;
  return typeof value === 'string' ? Date.parse(value) : NaN;
}

function modifiedAt(trajectory) {
  return Math.max(-Infinity, ...[
    trajectory.lastModifiedMs, trajectory.lastModifiedTime, trajectory.updatedAt, trajectory.lastStepTime
  ].map(timestampMs).filter(Number.isFinite));
}

function recent(trajectory, nowMs, failureWindowMs) {
  const at = modifiedAt(trajectory);
  return at <= nowMs && at >= nowMs - failureWindowMs;
}

async function probeLanguageServer({
  viewerDir, nowMs, failureWindowMs, summariesOnly = false, includeActive = false, identityOnly = false, localApi
}) {
  const connector = loadViewerModule(viewerDir, 'local-api.js', ['connect'], localApi);
  const api = await connector.connect();
  let activeEmail = null;
  if (includeActive || identityOnly) {
    const status = await api.rpc('GetUserStatus', {});
    activeEmail = status?.userStatus?.email ?? status?.email ?? null;
  }
  if (identityOnly) return { activeEmail };
  const result = await api.rpc('GetAllCascadeTrajectories', {});
  const summaries = result?.trajectorySummaries;
  if (!summaries || typeof summaries !== 'object' || Array.isArray(summaries)) throw new Error('Invalid trajectory summaries.');
  const trajectories = await Promise.all(Object.entries(summaries).map(async ([id, summary]) => {
    const trajectory = {
      id, status: summary?.status, lastModifiedMs: summary && modifiedAt(summary),
      model: summary?.model || summary?.modelId || summary?.modelName
    };
    // A trajectory can change while the summaries RPC is in flight.
    if (summariesOnly || !(trajectory.lastModifiedMs >= nowMs - failureWindowMs)) return trajectory;
    const stepOffset = Math.max(0, (Number(summary.stepCount) || 0) - 80);
    const page = await api.rpc('GetCascadeTrajectorySteps', { cascadeId: id, stepOffset, trajectoryVerbosity: 1 });
    if (!Array.isArray(page?.steps)) throw new Error('Invalid trajectory steps.');
    return { ...trajectory, stepOffset, steps: page.steps };
  }));
  return { trajectories, activeEmail };
}

function terminalError(trajectory, nowMs, failureWindowMs) {
  if (cancelled.test(String(trajectory.status || '').replaceAll('_', ' '))) return null;
  const steps = trajectory.steps || [];
  if (!(trajectory.stepOffset > 0) && !steps.some((step) => step?.userInput)) return null;
  for (let index = steps.length - 1; index >= 0; index--) {
    const step = steps[index];
    if (step?.userInput) return null;
    const status = [step?.status, step?.metadata?.status].filter(Boolean).join(' ').replaceAll('_', ' ');
    if (step?.plannerResponse && !step.errorMessage && !unsuccessfulStep.test(status)) return null;
    const error = step?.errorMessage?.error;
    if (!error) continue;
    const atMs = [step.metadata?.completedAt, step.metadata?.createdAt, step.metadata?.timestamp, step.timestamp]
      .map(timestampMs).find(Number.isFinite);
    if (atMs === undefined || atMs < nowMs - failureWindowMs || atMs > nowMs) return null;
    const text = (typeof error === 'string' ? [error] : [
      error.modelErrorMessage, error.shortError, error.fullError, error.code, error.status
    ]).filter((part) => typeof part === 'string' || Number.isFinite(part)).map(String).join(' ');
    const normalizedText = text.replaceAll('_', ' ');
    if (cancelled.test(`${status} ${normalizedText}`) || authError.test(text) || [401, 403].includes(error.code)) return null;
    const evidence = [
      error.model, error.modelName, error.modelId, error.modelInfo?.modelId, error.modelInfo?.model,
      step.model, step.modelId, step.modelName,
      step.metadata?.model, step.metadata?.modelId, step.metadata?.modelName,
      step.metadata?.requestedModel?.model, step.metadata?.requestedModel?.modelId,
      step.metadata?.generatorModel?.model, step.metadata?.generatorModel?.modelId,
      step.metadata?.modelInfo?.modelId, step.metadata?.modelInfo?.model,
      trajectory.model, text
    ].filter((part) => typeof part === 'string').join(' ').replaceAll('_', ' ');
    if (otherModel.test(evidence) || !gemini.test(evidence)) return null;
    const explicit = quotaExhausted.test(text);
    if (!explicit && transient.test(normalizedText)) return null;
    const sourceIndex = step.metadata?.sourceTrajectoryStepInfo?.stepIndex ?? step.stepIndex;
    const stepIndex = Number.isInteger(Number(sourceIndex)) && sourceIndex !== null && sourceIndex !== ''
      ? Number(sourceIndex) : (trajectory.stepOffset || 0) + index;
    return {
      eventKey: `${trajectory.id}:${stepIndex}`,
      explicit
    };
  }
  return null;
}

function trajectoryActivity(trajectories) {
  if (!Array.isArray(trajectories)) throw new Error('Invalid trajectory probe.');
  const statuses = trajectories.map((trajectory) => typeof trajectory?.status === 'string'
    ? trajectory.status.trim().toUpperCase().replace(/^CASCADE_RUN_STATUS_/, '') : '');
  return { anyRunning: statuses.includes('RUNNING'), idleVerified: statuses.every((status) => idleStatuses.has(status)) };
}

async function detectQuotaBlock(trajectories, { nowMs, failureWindowMs, hostQuotaExhausted }) {
  const activity = trajectoryActivity(trajectories);
  const errors = trajectories.filter((trajectory) => trajectory.id && recent(trajectory, nowMs, failureWindowMs))
    .sort((a, b) => modifiedAt(b) - modifiedAt(a) || String(a.id).localeCompare(String(b.id)))
    .map((trajectory) => terminalError(trajectory, nowMs, failureWindowMs)).filter(Boolean);
  const explicit = errors.find((error) => error.explicit);
  const eventKey = explicit?.eventKey ?? (activity.idleVerified && errors.length && await hostQuotaExhausted() ? errors[0].eventKey : null);
  return { ...activity, eventKey };
}

module.exports = { probeLanguageServer, trajectoryActivity, detectQuotaBlock };
