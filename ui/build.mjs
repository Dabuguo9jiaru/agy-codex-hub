import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";
import { verifyBundleCspAndIntegrity } from "./csp-gate.mjs";

export { verifyBundleCspAndIntegrity };

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const distDir = path.join(__dirname, "dist");

export function verifyVersionConsistency() {
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, "package.json"), "utf-8"));
  const plugin = JSON.parse(fs.readFileSync(path.join(repoRoot, "plugin.json"), "utf-8"));
  const pyprojectText = fs.readFileSync(path.join(repoRoot, "pyproject.toml"), "utf-8");
  const projectSection = pyprojectText.split(/^\[/m).find((sec) => sec.startsWith("project]")) || "";
  const tomlMatch = projectSection.match(/^version\s*=\s*"([^"]+)"/m);
  const pyVerText = fs.readFileSync(path.join(repoRoot, "codex_mcp", "__version__.py"), "utf-8");
  const sharedText = fs.readFileSync(path.join(__dirname, "src", "shared.ts"), "utf-8");
  const pyMatch = pyVerText.match(/__version__\s*=\s*"([^"]+)"/);
  const tsMatch = sharedText.match(/export\s+const\s+APP_VERSION\s*=\s*"([^"]+)"/);
  const tomlVer = tomlMatch?.[1] || "";
  const pyVer = pyMatch?.[1] || "";
  const tsVer = tsMatch?.[1] || "";
  const pluginVer = typeof plugin?.version === "string" ? plugin.version : "";
  if (
    !tomlVer ||
    !pyVer ||
    tomlVer !== pyVer ||
    pkg.version !== pyVer ||
    tsVer !== pyVer ||
    pluginVer !== pyVer
  ) {
    throw new Error(
      `Version mismatch detected: plugin.json="${pluginVer}", pyproject.toml="${tomlVer}", codex_mcp/__version__.py="${pyVer}", ui/package.json="${pkg.version}", ui/src/shared.ts="${tsVer}"`,
    );
  }
}

/**
 * Prune 63 unused Zod v4 locale modules (~255 KB per bundle) while keeping `en`.
 * `@modelcontextprotocol/ext-apps` / SDK imports `zod` which re-exports all 64 locales
 * through `zod/v4/locales/index.js`; only `en` is needed at runtime.
 */
const zodLocalePrunePlugin = {
  name: "zod-locale-prune",
  setup(build) {
    build.onLoad({ filter: /[\\/]zod[\\/]v4[\\/]locales[\\/]index\.js$/ }, () => ({
      contents: 'export { default as en } from "./en.js";\n',
      loader: "js",
    }));
  },
};

/**
 * Minify static CSS template blocks (`const ...CSS = \`...\`;`) at build time using
 * esbuild's native CSS minifier. Uses unique per-placeholder declarations so esbuild
 * never merges consecutive `${...}` interpolations (e.g. `${FROSTED_BASE_CSS}`).
 */
export async function minifyCssTemplateSource(source) {
  const regex = /(export\s+)?const\s+([A-Z0-9_]*CSS[A-Z0-9_]*)\s*=\s*`([\s\S]*?)`;/g;
  const matches = [...source.matchAll(regex)];
  if (!matches.length) return { contents: source, minifiedCount: 0, fallbackCount: 0 };

  let out = "";
  let cursor = 0;
  let minifiedCount = 0;
  let fallbackCount = 0;
  for (const m of matches) {
    const fullMatch = m[0];
    const start = m.index ?? 0;
    const exportKw = m[1] || "";
    const constName = m[2];
    const rawCss = m[3];

    out += source.slice(cursor, start);
    cursor = start + fullMatch.length;

    const exprs = [];
    let canMinify = true;
    const tokenized = rawCss.replace(/\$\{([^}]+)\}/g, (_all, expr) => {
      if (!/^[A-Za-z0-9_.$]+$/.test(expr.trim())) {
        canMinify = false;
        return _all;
      }
      const idx = exprs.push(expr.trim()) - 1;
      return `.__codex_css_ph_${idx}__{--codex-ph:${idx}}`;
    });

    if (!canMinify) {
      fallbackCount += 1;
      out += fullMatch;
      continue;
    }

    try {
      const transformed = await esbuild.transform(tokenized, {
        loader: "css",
        minify: true,
      });
      let minified = transformed.code.trim();
      let allRestored = true;
      for (let i = 0; i < exprs.length; i++) {
        const marker = `.__codex_css_ph_${i}__{--codex-ph:${i}}`;
        if (!minified.includes(marker)) {
          allRestored = false;
          break;
        }
        minified = minified.replace(marker, `\${${exprs[i]}}`);
      }
      if (!allRestored) {
        fallbackCount += 1;
        out += fullMatch;
      } else {
        minifiedCount += 1;
        const escaped = minified.replace(/\\/g, "\\\\").replace(/`/g, "\\`");
        out += `${exportKw}const ${constName} = \`${escaped}\`;`;
      }
    } catch {
      fallbackCount += 1;
      out += fullMatch;
    }
  }
  out += source.slice(cursor);
  return { contents: out, minifiedCount, fallbackCount };
}

const cssTemplateMinifyPlugin = {
  name: "css-template-minify",
  setup(build) {
    const srcDir = path.join(__dirname, "src");
    build.onLoad({ filter: /\.ts$/ }, async (args) => {
      if (!path.resolve(args.path).startsWith(srcDir)) return null;
      const raw = await fs.promises.readFile(args.path, "utf-8");
      if (!/CSS\s*=\s*`/.test(raw)) return null;
      const { contents } = await minifyCssTemplateSource(raw);
      return { contents, loader: "ts" };
    });
  },
};

/**
 * For lightweight bundles like `card.html`, prune `ui/src/i18n.ts` entries that never
 * appear anywhere in the entry's reachable source files. Keeps 100% of referenced keys.
 */
function createI18nPrunePlugin(reachableSourceFiles) {
  const srcDir = path.join(__dirname, "src");
  const i18nAbs = path.resolve(srcDir, "i18n.ts");
  const allowedKeys = new Set();
  for (const rel of reachableSourceFiles) {
    const txt = fs.readFileSync(path.join(srcDir, rel), "utf-8");
    for (const m of txt.matchAll(/\b([a-z][a-zA-Z0-9_]{2,})\b/g)) {
      allowedKeys.add(m[1]);
    }
  }
  return {
    name: "i18n-entry-prune",
    setup(build) {
      build.onLoad({ filter: /[\\/]i18n\.ts$/ }, async (args) => {
        if (path.resolve(args.path) !== i18nAbs) return null;
        const lines = (await fs.promises.readFile(args.path, "utf-8")).split(/\r?\n/);
        const kept = [];
        for (let i = 0; i < lines.length; i++) {
          const m = lines[i].match(/^\s{4}([a-zA-Z0-9_]+)\s*:\s*/);
          if (m && !allowedKeys.has(m[1])) {
            while (i < lines.length && !lines[i].trimEnd().endsWith(",")) {
              i++;
            }
            continue;
          }
          kept.push(lines[i]);
        }
        return { contents: kept.join("\n"), loader: "ts" };
      });
    },
  };
}

/**
 * Strict CSP & integrity build gate is implemented in zero-dep `./csp-gate.mjs`
 * so standalone Python CI can test it without `node_modules/esbuild`.
 */

async function buildSingleHtml(entryFile, title, outFile, extraPlugins = []) {
  const res = await esbuild.build({
    entryPoints: [path.join(__dirname, "src", entryFile)],
    bundle: true,
    format: "esm",
    minify: true,
    write: false,
    metafile: true,
    target: ["es2022"],
    plugins: [zodLocalePrunePlugin, cssTemplateMinifyPlugin, ...extraPlugins],
  });

  const jsCode = res.outputFiles[0].text.replaceAll("\r\n", "\n").replaceAll("</script>", "<\\/script>").trim();
  const buildHash = crypto.createHash("sha256").update(jsCode, "utf8").digest("hex").slice(0, 12);
  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="codex-ui-hash" content="${buildHash}" />
<title>${title}</title>
</head>
<body>
<div id="app"></div>
<script type="module">
${jsCode}
</script>
</body>
</html>
`.replaceAll("\r\n", "\n");
  const sizeBytes = verifyBundleCspAndIntegrity(outFile, html, jsCode, res.metafile);
  const target = path.join(distDir, outFile);
  fs.writeFileSync(target, html, "utf-8");
  console.log(`Built ${outFile} (${sizeBytes} bytes, ${(sizeBytes / 1024).toFixed(1)} KB, hash=${buildHash})`);
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  fs.mkdirSync(distDir, { recursive: true });
  verifyVersionConsistency();
  await buildSingleHtml("sidebar.ts", "AGY-Codex Status", "sidebar.html");
  await buildSingleHtml("dashboard.ts", "AGY-Codex Hub", "dashboard.html");
  await buildSingleHtml("card.ts", "AGY-Codex Card", "card.html", [
    createI18nPrunePlugin(["card.ts", "progress-ui.ts", "shared.ts", "markdown.ts", "icons.ts"]),
  ]);
}
