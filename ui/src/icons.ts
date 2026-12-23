/**
 * Zero-dependency 1.5px-stroke linear SVG icons (Linear / Raycast aesthetic).
 */

export const ICONS = {
  codexMark: `<svg class="brand-logo" viewBox="0 0 128 128" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id="ach-bg" x1="14" y1="14" x2="114" y2="114" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#2563EB" stop-opacity="0.16"/>
        <stop offset="100%" stop-color="#7C3AED" stop-opacity="0.18"/>
      </linearGradient>
      <linearGradient id="ach-border" x1="14" y1="14" x2="114" y2="114" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#2563EB"/>
        <stop offset="100%" stop-color="#7C3AED"/>
      </linearGradient>
      <linearGradient id="ach-spark" x1="32" y1="45" x2="64" y2="83" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#3B82F6"/>
        <stop offset="100%" stop-color="#2563EB"/>
      </linearGradient>
      <linearGradient id="ach-code" x1="72" y1="46" x2="94" y2="82" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#8B5CF6"/>
        <stop offset="100%" stop-color="#6D28D9"/>
      </linearGradient>
    </defs>
    <rect x="14" y="14" width="100" height="100" rx="26" fill="url(#ach-bg)" stroke="url(#ach-border)" stroke-width="6"/>
    <path d="M48 44C50.2 55.2 54.4 59.8 64.5 64C54.4 68.2 50.2 72.8 48 84C45.8 72.8 41.6 68.2 31.5 64C41.6 59.8 45.8 55.2 48 44Z" fill="url(#ach-spark)"/>
    <path d="M73 47L91 64L73 81" stroke="url(#ach-code)" stroke-width="9.5" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="96" cy="34" r="9.5" fill="#10B981" stroke="#FFFFFF" stroke-width="3.2"/>
  </svg>`,
  shield: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 1.6 13 3.7v3.8c0 3.2-2.1 5.6-5 6.9-2.9-1.3-5-3.7-5-6.9V3.7L8 1.6Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
    <path d="m5.8 8.1 1.5 1.5 3-3.1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  spark: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 1.8 9.6 6.4 14.2 8 9.6 9.6 8 14.2 6.4 9.6 1.8 8l4.6-1.6L8 1.8Z" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/>
  </svg>`,
  file: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M4 2.2h5.2L12.5 5.5V13.8H4V2.2Z" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/>
    <path d="M9 2.4v3.3h3.3" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/>
  </svg>`,
  terminal: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="1.8" y="2.6" width="12.4" height="10.8" rx="2.4" stroke="currentColor" stroke-width="1.45"/>
    <path d="m4.8 6.4 2 1.7-2 1.7m3.3.1h3" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  search: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="7.2" cy="7.2" r="4.5" stroke="currentColor" stroke-width="1.45"/>
    <path d="m10.7 10.7 3 3" stroke="currentColor" stroke-width="1.45" stroke-linecap="round"/>
  </svg>`,
  message: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3 3.2h10a1.5 1.5 0 0 1 1.5 1.5v6A1.5 1.5 0 0 1 13 12.2H6.6L3.4 14v-1.8H3a1.5 1.5 0 0 1-1.5-1.5v-6A1.5 1.5 0 0 1 3 3.2Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
  </svg>`,
  check: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="m3.4 8.4 3 3 6.2-6.4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  refresh: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M13.2 8a5.2 5.2 0 1 1-1.3-3.4M13.2 2.4v2.8h-2.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  copy: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="5.4" y="5.4" width="8" height="8" rx="1.8" stroke="currentColor" stroke-width="1.45"/>
    <path d="M10.6 5.4V3.8A1.4 1.4 0 0 0 9.2 2.4H3.8a1.4 1.4 0 0 0-1.4 1.4v5.4a1.4 1.4 0 0 0 1.4 1.4h1.6" stroke="currentColor" stroke-width="1.45"/>
  </svg>`,
  bolt: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M9 1.8 3.6 8.8h4.2L7 14.2l5.4-7H8.2L9 1.8Z" stroke="currentColor" stroke-width="1.45" stroke-linejoin="round"/>
  </svg>`,
  chip: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1.6" stroke="currentColor" stroke-width="1.45"/>
    <path d="M6.4 1.8v2.2m3.2-2.2v2.2M6.4 12v2.2m3.2-2.2v2.2M1.8 6.4H4m-2.2 3.2H4m8-3.2h2.2M12 9.6h2.2" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/>
  </svg>`,
  clock: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="5.8" stroke="currentColor" stroke-width="1.45"/>
    <path d="M8 4.8V8l2.2 1.5" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  gauge: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M2.6 11.4a6 6 0 1 1 10.8 0" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
    <path d="m8 9.2 2.8-3.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
  </svg>`,
  chart: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3 13V8.2m3.3 4.8V5.2m3.4 7.8V7.2M13 13V3.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>
  </svg>`,
  globe: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="5.8" stroke="currentColor" stroke-width="1.4"/>
    <path d="M2.4 8h11.2M8 2.2c1.6 1.7 2.4 3.7 2.4 5.8S9.6 12.1 8 13.8C6.4 12.1 5.6 10.1 5.6 8S6.4 3.9 8 2.2Z" stroke="currentColor" stroke-width="1.3"/>
  </svg>`,
  trash: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3 4.4h10M6.2 4.4V3h3.6v1.4m-5.4 0 .6 8.4a1.2 1.2 0 0 0 1.2 1.1h3.6a1.2 1.2 0 0 0 1.2-1.1l.6-8.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  download: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 2.6v7.4m0 0-2.6-2.6M8 10l2.6-2.6M2.8 12.6h10.4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  overview: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="2.2" y="2.2" width="4.8" height="4.8" rx="1.2" stroke="currentColor" stroke-width="1.4"/>
    <rect x="9" y="2.2" width="4.8" height="4.8" rx="1.2" stroke="currentColor" stroke-width="1.4"/>
    <rect x="2.2" y="9" width="4.8" height="4.8" rx="1.2" stroke="currentColor" stroke-width="1.4"/>
    <rect x="9" y="9" width="4.8" height="4.8" rx="1.2" stroke="currentColor" stroke-width="1.4"/>
  </svg>`,
  history: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3.2 8a4.8 4.8 0 1 0 1.2-3.2M3.2 2.8v2.6h2.6M8 5.2V8l2 1.2" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  sliders: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M2.4 4.5h11.2M2.4 8h11.2M2.4 11.5h11.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
    <circle cx="5.5" cy="4.5" r="1.4" fill="var(--fg-surface)" stroke="currentColor" stroke-width="1.4"/>
    <circle cx="10.5" cy="8" r="1.4" fill="var(--fg-surface)" stroke="currentColor" stroke-width="1.4"/>
    <circle cx="6.5" cy="11.5" r="1.4" fill="var(--fg-surface)" stroke="currentColor" stroke-width="1.4"/>
  </svg>`,
  layers: `<svg class="icon-md" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 2.4 13.6 5.6 8 8.8 2.4 5.6 8 2.4Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
    <path d="M2.4 8.2 8 11.4l5.6-3.2M2.4 10.8 8 14l5.6-3.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  github: `<svg class="icon-xs" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path fill-rule="evenodd" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/>
  </svg>`,
  bell: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 2a4 4 0 0 0-4 4v2.6L2.6 10.6a.6.6 0 0 0 .5.9h9.8a.6.6 0 0 0 .5-.9L12 8.6V6a4 4 0 0 0-4-4Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
    <path d="M6.4 13.1a1.7 1.7 0 0 0 3.2 0" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
  </svg>`,
  externalLink: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M9.5 2.5h4v4M13.5 2.5 7.5 8.5M12 9v3.5a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1H7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  tiboSays: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M2.5 3.6A1.8 1.8 0 0 1 4.3 1.8h7.4a1.8 1.8 0 0 1 1.8 1.8v5.2a1.8 1.8 0 0 1-1.8 1.8H7.2L4.1 13.4v-2.8H4.3a1.8 1.8 0 0 1-1.8-1.8V3.6Z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/>
    <path d="M8.5 3.8 6.4 6.6h1.7l-.5 2.2 2.2-2.9H8.1l.4-2.1Z" fill="currentColor"/>
  </svg>`,
  list: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M6 4h7.5M6 8h7.5M6 12h7.5" stroke="currentColor" stroke-width="1.45" stroke-linecap="round"/>
    <circle cx="3" cy="4" r="1" fill="currentColor"/>
    <circle cx="3" cy="8" r="1" fill="currentColor"/>
    <circle cx="3" cy="12" r="1" fill="currentColor"/>
  </svg>`,
  edit: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M11.3 2.4a1.6 1.6 0 0 1 2.3 2.3l-7.2 7.2-3 .7.7-3 7.2-7.2Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>
  </svg>`,
  plug: `<svg class="icon-sm" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M6 2.2v3.2M10 2.2v3.2M4.4 5.4h7.2v2.4a3.6 3.6 0 0 1-7.2 0V5.4ZM8 11.4v2.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
  xCircle: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="5.8" stroke="currentColor" stroke-width="1.45"/>
    <path d="m5.8 5.8 4.4 4.4m0-4.4-4.4 4.4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
  </svg>`,
  star: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="m8 2.2 1.8 3.6 4 .6-2.9 2.8.7 4L8 11.3 4.4 13.2l.7-4L2.2 6.4l4-.6L8 2.2Z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/>
  </svg>`,
  starFill: `<svg class="icon-xs" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d="m8 2.2 1.8 3.6 4 .6-2.9 2.8.7 4L8 11.3 4.4 13.2l.7-4L2.2 6.4l4-.6L8 2.2Z"/>
  </svg>`,
  eye: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M1.8 8s2.3-4.2 6.2-4.2S14.2 8 14.2 8s-2.3 4.2-6.2 4.2S1.8 8 1.8 8Z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/>
    <circle cx="8" cy="8" r="1.8" stroke="currentColor" stroke-width="1.35"/>
  </svg>`,
  eyeOff: `<svg class="icon-xs" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M2.2 2.2 13.8 13.8M6.5 4.1A6.5 6.5 0 0 1 8 3.8c3.9 0 6.2 4.2 6.2 4.2a10.6 10.6 0 0 1-2.2 2.7M9.6 11.8A6.3 6.3 0 0 1 8 12.2C4.1 12.2 1.8 8 1.8 8a11 11 0 0 1 2.4-2.9" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`,
} as const;

export function stepKindIcon(kind?: string, action?: string): string {
  switch (action) {
    case "read_file":
    case "list_files":
    case "view_image":
      return ICONS.file;
    case "search_code":
    case "web_search":
      return ICONS.search;
    case "edit_file":
    case "create_file":
    case "delete_file":
      return ICONS.edit;
    case "run_tests":
    case "run_build":
    case "git_op":
    case "run_command":
      return ICONS.terminal;
    case "mcp_tool":
    case "dynamic_tool":
    case "subagent":
      return ICONS.plug;
    case "plan":
      return ICONS.list;
    case "commentary":
    case "final_answer":
      return ICONS.message;
    case "reasoning":
    case "review_mode":
    case "compact":
      return ICONS.spark;
    default:
      break;
  }
  switch (kind) {
    case "fileChange":
      return ICONS.edit;
    case "commandExecution":
      return ICONS.terminal;
    case "webSearch":
      return ICONS.search;
    case "mcpToolCall":
    case "dynamicToolCall":
    case "collabAgentToolCall":
      return ICONS.plug;
    case "agentMessage":
      return ICONS.message;
    case "plan":
      return ICONS.list;
    case "reasoning":
    default:
      return ICONS.spark;
  }
}
