import { config as zodCoreConfig } from "zod/v4/core";

// Disable Zod v4 JIT `new Function(...)` compilation before `@modelcontextprotocol/ext-apps`
// initializes its schemas so strict CSP emits zero `script-src` eval violations.
// Importing directly from `zod/v4/core` ensures esbuild runs `init_core` before `config(...)`.
zodCoreConfig({ jitless: true });
