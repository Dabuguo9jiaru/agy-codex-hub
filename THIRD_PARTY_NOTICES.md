# Third-Party Notices

This project (`agy-codex-hub`) includes native Python implementations whose Antigravity Desktop 2.40+ slotted credential protocol (`slottedTokenStorage`), local Language Server loopback RPC discovery, detached desktop relaunch flow, and optional CloudCode quota adapter were informed by the open-source design of:

- **antigravity-context-viewer**  
  - License: MIT License  
  - Copyright (c) antigravity-context-viewer contributors  
  - Usage: Reference architecture for Antigravity Desktop credential slot format (`gemini:antigravity` / `gemini:antigravity-unified`), `state.vscdb` Protobuf topics, local daemon discovery, and CloudCode response normalization. All runtime code in `codex_mcp/agy/` is independently implemented in pure Python with zero runtime dependency on `antigravity-context-viewer`.
