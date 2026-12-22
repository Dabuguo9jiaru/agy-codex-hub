import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const distDir = path.join(__dirname, "dist");
fs.mkdirSync(distDir, { recursive: true });

function verifyVersionConsistency() {
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, "package.json"), "utf-8"));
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
  if (!tomlVer || !pyVer || tomlVer !== pyVer || pkg.version !== pyVer || tsVer !== pyVer) {
    throw new Error(
      `Version mismatch detected: pyproject.toml="${tomlVer}", codex_mcp/__version__.py="${pyVer}", ui/package.json="${pkg.version}", ui/src/shared.ts="${tsVer}"`,
    );
  }
}

verifyVersionConsistency();

async function buildSingleHtml(entryFile, title, outFile) {
  const res = await esbuild.build({
    entryPoints: [path.join(__dirname, "src", entryFile)],
    bundle: true,
    format: "esm",
    minify: true,
    write: false,
    target: ["es2022"],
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
  const target = path.join(distDir, outFile);
  fs.writeFileSync(target, html, "utf-8");
  console.log(`Built ${outFile} (${Buffer.byteLength(html, "utf-8")} bytes)`);
}

await buildSingleHtml("sidebar.ts", "AGY-Codex Status", "sidebar.html");
await buildSingleHtml("dashboard.ts", "AGY-Codex Hub", "dashboard.html");
await buildSingleHtml("card.ts", "AGY-Codex Card", "card.html");
