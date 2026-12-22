import { escapeHtml } from "./shared.js";

function hasRemotePrefix(p: string): boolean {
  // Normalize backslashes to forward slashes (matching shared.ts resolveFile) so mixed
  // separators like `/\host/share` or `\/host/share` cannot smuggle UNC/network paths.
  return p.replace(/\\/g, "/").startsWith("//");
}

function normalizeLocalFileTarget(rawTarget: string): { filePath: string; displayLabel: string } | null {
  let target = rawTarget.trim();
  if (!target || /^(?:mailto:|javascript:|data:|vbscript:|#)/i.test(target)) return null;
  // Block protocol-relative URLs (//host/...), UNC paths (\\host\...), and mixed-slash variants (/\host/...).
  if (hasRemotePrefix(target)) return null;
  if (/^file:\/\//i.test(target)) {
    // Allow ONLY local file:///... or file://localhost/... — reject remote file://host/...
    if (/^file:\/\/\/+/i.test(target)) {
      target = target.replace(/^file:\/+/i, "");
    } else if (/^file:\/\/localhost\//i.test(target)) {
      target = target.replace(/^file:\/\/localhost\//i, "");
    } else {
      return null;
    }
    try {
      target = decodeURIComponent(target);
    } catch {
      // Keep raw target if percent-encoding is malformed.
    }
    // Reject encoded/decoded UNC or mixed-slash hosts (e.g. file:///%5Cremote-host/share)
    if (/^[/\\]/.test(target) || hasRemotePrefix(target)) {
      // Single leading slash on POSIX paths (/usr/...) is valid ONLY when next char is not a slash/backslash.
      if (hasRemotePrefix(target) || /^[/\\]{2}/.test(target) || /^\\/.test(target)) return null;
    }
    if (!/^[A-Za-z]:[\\/]/.test(target) && !target.startsWith("/")) {
      target = `/${target}`;
    }
  }
  // Strip line/column anchors (#L10-L20 or :10 or :10:5) for file open target.
  const withoutAnchor = target
    .replace(/#L\d+(?:-L?\d+)?$/i, "")
    .replace(/(?<!^[A-Za-z]):\d+(?::\d+)?$/, "");
  const clean = withoutAnchor.trim();
  if (!clean || hasRemotePrefix(clean)) return null;
  const looksLocal =
    /^[A-Za-z]:[\\/]/.test(clean) ||
    clean.startsWith("/") ||
    clean.startsWith("./") ||
    clean.startsWith("../") ||
    /[\\/][^\\/]+\.[A-Za-z0-9_-]{1,12}$/.test(clean) ||
    /^[A-Za-z0-9_.-]+\.[A-Za-z0-9_-]{1,10}$/.test(clean);
  if (!looksLocal) return null;
  const parts = clean.split(/[\\/]/).filter(Boolean);
  const basename = parts[parts.length - 1] || clean;
  return { filePath: clean, displayLabel: basename };
}

function renderMarkdownLink(
  labelRaw: string,
  targetRaw: string,
  resolveStashedText: (raw: string) => string,
): string {
  const target = targetRaw.trim();
  const cleanLabel = resolveStashedText(labelRaw).trim();
  if (/^https?:\/\//i.test(target)) {
    return `<a class="md-link" href="${escapeHtml(target)}" target="_blank" rel="noopener noreferrer">${escapeHtml(cleanLabel || target)}</a>`;
  }
  const local = normalizeLocalFileTarget(target);
  if (local) {
    const label = cleanLabel && !/^[A-Za-z]:[\\/]|^file:\/\//i.test(cleanLabel)
      ? cleanLabel
      : local.displayLabel;
    return `<button type="button" class="md-file-pill" data-file="${escapeHtml(local.filePath)}" title="${escapeHtml(target)}">${escapeHtml(label)}</button>`;
  }
  return escapeHtml(cleanLabel || target);
}

function renderInline(raw: string): string {
  const tokens: { html: string; text: string }[] = [];
  const stash = (html: string, text = ""): string => {
    const idx = tokens.length;
    tokens.push({ html, text });
    return `\u0000MDTOK${idx}\u0000`;
  };
  const resolveStashedText = (s: string): string =>
    s.replace(/\u0000MDTOK(\d+)\u0000/g, (_m, i: string) => tokens[Number(i)]?.text ?? "");

  // 1. Protect inline code spans first so links/bold inside backticks are never mangled.
  let work = raw.replace(/`([^`]+)`/g, (_m, code: string) =>
    stash(`<code class="md-code">${escapeHtml(code)}</code>`, code),
  );

  // 2. Markdown links [label](target) -> clickable file pills or safe http(s) links.
  work = work.replace(/\[([^\]]+)\]\(([^)\s]+(?:\s+[^)]+)?)\)/g, (_m, label: string, target: string) =>
    stash(renderMarkdownLink(label, target, resolveStashedText), resolveStashedText(label)),
  );

  // 3. Escape remaining prose and format **bold**.
  let html = escapeHtml(work);
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

  // 4. Restore stashed HTML tokens.
  return html.replace(/\u0000MDTOK(\d+)\u0000/g, (_m, i: string) => tokens[Number(i)]?.html || "");
}

function splitTableCells(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
  return trimmed
    .split(/(?<!\\)\|/)
    .map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|") && !trimmed.includes("-")) return false;
  const cells = splitTableCells(trimmed);
  return cells.length >= 2 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
}

function renderTable(headerLine: string, bodyLines: string[]): string {
  const headers = splitTableCells(headerLine);
  const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h)}</th>`).join("")}</tr></thead>`;
  const tbody = bodyLines.length
    ? `<tbody>${bodyLines
        .map((rowLine) => {
          const cells = splitTableCells(rowLine);
          const padded = headers.map((_, idx) => cells[idx] ?? "");
          return `<tr>${padded.map((c) => `<td>${renderInline(c)}</td>`).join("")}</tr>`;
        })
        .join("")}</tbody>`
    : "";
  return `<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`;
}

export function renderLightMarkdown(source: string): string {
  const text = (source || "").replace(/\r\n/g, "\n").trim();
  if (!text) return "";

  const blocks = text.split(/```/);
  const parts: string[] = [];

  blocks.forEach((segment, idx) => {
    if (idx % 2 === 1) {
      const nl = segment.indexOf("\n");
      const code = nl >= 0 ? segment.slice(nl + 1) : segment;
      parts.push(`<pre class="detail-pre">${escapeHtml(code.trimEnd())}</pre>`);
      return;
    }

    const lines = segment.split("\n");
    let listBuffer: string[] = [];
    let paraBuffer: string[] = [];

    const flushPara = () => {
      if (!paraBuffer.length) return;
      parts.push(`<p>${paraBuffer.map(renderInline).join("<br/>")}</p>`);
      paraBuffer = [];
    };
    const flushList = () => {
      if (!listBuffer.length) return;
      parts.push(`<ul>${listBuffer.map((item) => `<li>${renderInline(item)}</li>`).join("")}</ul>`);
      listBuffer = [];
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) {
        flushPara();
        flushList();
        continue;
      }
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        isTableSeparator(lines[i + 1])
      ) {
        flushPara();
        flushList();
        const headerLine = line;
        i += 1; // skip separator
        const bodyLines: string[] = [];
        while (i + 1 < lines.length) {
          const nextTrim = lines[i + 1].trim();
          if (!nextTrim || !nextTrim.includes("|")) break;
          bodyLines.push(nextTrim);
          i += 1;
        }
        parts.push(renderTable(headerLine, bodyLines));
        continue;
      }
      const heading = line.match(/^#{1,3}\s+(.+)$/);
      if (heading) {
        flushPara();
        flushList();
        parts.push(`<div class="md-h">${renderInline(heading[1])}</div>`);
        continue;
      }
      const bullet = line.match(/^(?:[-*+]|\d+\.)\s+(.+)$/);
      if (bullet) {
        flushPara();
        listBuffer.push(bullet[1]);
        continue;
      }
      flushList();
      paraBuffer.push(line);
    }
    flushPara();
    flushList();
  });

  return `<div class="md-body">${parts.join("")}</div>`;
}
