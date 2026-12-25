// A single static mesh. Only its two groups move while the task is live.
const strands = Array.from(
  { length: 12 },
  (_, i) =>
    `<path d="M0 ${18 + i} C42 ${54 - i * 4} 62 ${-30 + i * 5} 102 ${20 + i} S160 ${40 - i * 5} 208 ${-6 + i * 3}"/>`,
).join("");

export const sessionWave = `<svg class="session-wave" aria-hidden="true" viewBox="0 0 184 44" preserveAspectRatio="none" fill="none" stroke="currentColor">
  <g stroke-width=".8" opacity=".48">${strands}</g>
  <g stroke-width="1.5" stroke-linecap="round" stroke-dasharray=".2 4">
    <path d="M0 35 Q40 32 62 16 T122 20 T204 8"/>
    <path opacity=".55" d="M0 12 C62 50 70 -9 122 14 S174 40 206 15"/>
  </g>
</svg>`;
