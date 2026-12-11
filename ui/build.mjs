import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const distDir = path.join(__dirname, "dist");
fs.mkdirSync(distDir, { recursive: true });

async function buildSingleHtml(entryFile, title, outFile) {
  const res = await esbuild.build({
    entryPoints: [path.join(__dirname, "src", entryFile)],
    bundle: true,
    format: "esm",
    minify: true,
    write: false,
    target: ["es2022"],
  });

  const jsCode = res.outputFiles[0].text.replaceAll("</script>", "<\\/script>").trim();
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
`;
  const target = path.join(distDir, outFile);
  fs.writeFileSync(target, html, "utf-8");
  console.log(`Built ${outFile} (${Buffer.byteLength(html, "utf-8")} bytes)`);
}

await buildSingleHtml("sidebar.ts", "AGY-Codex Status", "sidebar.html");
await buildSingleHtml("dashboard.ts", "AGY-Codex Hub", "dashboard.html");
await buildSingleHtml("card.ts", "AGY-Codex Card", "card.html");
