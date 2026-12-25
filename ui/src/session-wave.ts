// Brand-unified geometric signal pattern derived from assets/logo.svg:
// Royal Blue (#2563EB) -> Codex Violet (#7C3AED) flow strands + 4-point AI spark + code chevrons (>) + live emerald node.
const strands = Array.from(
  { length: 9 },
  (_, i) =>
    `<path d="M-8 ${28 + i * 2.1} C38 ${50 - i * 3.8} 76 ${-10 + i * 4.4} 128 ${24 + i * 1.4} S186 ${42 - i * 3.4} 236 ${10 + i * 2.4}"/>`,
).join("");

export const sessionWave = `<svg class="session-wave" aria-hidden="true" viewBox="0 0 220 56" preserveAspectRatio="xMaxYMid slice" fill="none">
  <defs>
    <linearGradient id="ach-wave-grad" x1="0" y1="8" x2="220" y2="48" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="var(--sb-wave-a, #2563eb)" stop-opacity="0.18"/>
      <stop offset="52%" stop-color="var(--sb-wave-a, #2563eb)" stop-opacity="0.78"/>
      <stop offset="100%" stop-color="var(--sb-wave-b, #7c3aed)" stop-opacity="0.88"/>
    </linearGradient>
    <linearGradient id="ach-chev-grad" x1="154" y1="8" x2="210" y2="48" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="var(--sb-wave-a, #2563eb)" stop-opacity="0.55"/>
      <stop offset="100%" stop-color="var(--sb-wave-b, #7c3aed)" stop-opacity="0.85"/>
    </linearGradient>
    <linearGradient id="ach-spark-grad" x1="126" y1="14" x2="154" y2="42" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="var(--sb-wave-a, #3b82f6)" stop-opacity="0.82"/>
      <stop offset="100%" stop-color="var(--sb-wave-b, #7c3aed)" stop-opacity="0.62"/>
    </linearGradient>
  </defs>
  <g class="wave-strands" stroke="url(#ach-wave-grad)" stroke-width="0.85" opacity="0.46">${strands}</g>
  <g class="wave-dots" stroke="url(#ach-wave-grad)" stroke-width="1.35" stroke-linecap="round" stroke-dasharray="0.2 5" opacity="0.72">
    <path d="M-4 44 Q52 40 84 22 T154 26 T228 12"/>
    <path opacity="0.6" d="M8 14 C72 52 94 -4 148 18 S192 44 228 20"/>
  </g>
  <g class="wave-motif">
    <path class="wave-spark" d="M140 16 C141.4 23.2 144.2 26 150.5 28.5 C144.2 31 141.4 33.8 140 41 C138.6 33.8 135.8 31 129.5 28.5 C135.8 26 138.6 23.2 140 16 Z" fill="url(#ach-spark-grad)" opacity="0.34"/>
    <path class="wave-spark-sm" d="M116 11 C116.7 14.4 118 15.8 121 17 C118 18.2 116.7 19.6 116 23 C115.3 19.6 114 18.2 111 17 C114 15.8 115.3 14.4 116 11 Z" fill="url(#ach-spark-grad)" opacity="0.26"/>
    <path class="wave-chevron" d="M161 13 L177 28.5 L161 44" stroke="url(#ach-chev-grad)" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round" opacity="0.24"/>
    <path class="wave-chevron-outer" d="M180 9 L199 28.5 L180 48" stroke="url(#ach-chev-grad)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" opacity="0.16"/>
    <circle class="wave-node-halo" cx="201" cy="14" r="6.5" fill="var(--sb-wave-node, #10b981)" opacity="0.18"/>
    <circle class="wave-node" cx="201" cy="14" r="3" fill="var(--sb-wave-node, #10b981)" opacity="0.88"/>
  </g>
</svg>`;
