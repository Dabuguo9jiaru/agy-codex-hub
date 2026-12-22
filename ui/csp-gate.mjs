/**
 * Zero-dependency strict CSP & integrity build gate (safe to import without node_modules/esbuild).
 */

export function verifyBundleCspAndIntegrity(outFile, html, jsCode, metafile = null) {
  if (metafile !== null) {
    if (!metafile || typeof metafile !== "object" || !metafile.inputs || typeof metafile.inputs !== "object") {
      throw new Error(`CSP gate failed for ${outFile}: metafile.inputs missing.`);
    }
    const hasZodCsp = Object.keys(metafile.inputs).some((k) => {
      const normalized = k.replaceAll("\\", "/");
      return normalized === "src/zod-csp.ts" || normalized.endsWith("/src/zod-csp.ts");
    });
    if (!hasZodCsp) {
      throw new Error(`CSP gate failed for ${outFile}: src/zod-csp.ts bootstrap missing from bundle inputs.`);
    }
  }
  if (!/\{\s*jitless\s*:\s*(?:!0|true)\s*\}/.test(jsCode)) {
    throw new Error(`CSP gate failed for ${outFile}: active {jitless:true} configuration call missing from bundle.`);
  }
  const scriptTags = html.match(/<script\b[^>]*>/gi) || [];
  if (scriptTags.length !== 1) {
    throw new Error(`Integrity gate failed for ${outFile}: expected 1 <script> tag, found ${scriptTags.length}.`);
  }
  const maxBytes = 10 * 1024 * 1024; // Antigravity 10 MiB MCP App cap
  const sizeBytes = Buffer.byteLength(html, "utf-8");
  if (sizeBytes > maxBytes) {
    throw new Error(`Size gate failed for ${outFile}: ${sizeBytes} bytes exceeds 10 MiB cap.`);
  }
  return sizeBytes;
}
