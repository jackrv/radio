// Емблема Radio 345 (та сама, що у вкладці браузера й Mini App).
import { html } from "./lib.js";

export const Emblem = () => html`<svg class="emblem" viewBox="0 0 160 160" aria-hidden="true">
  <defs>
    <linearGradient id="emblem-bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#17222e"/><stop offset="1" stop-color="#0b1118"/></linearGradient>
    <linearGradient id="emblem-wave" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#88bd65"/><stop offset="1" stop-color="#8cc4ff"/></linearGradient>
  </defs>
  <rect x="4" y="4" width="152" height="152" rx="36" fill="url(#emblem-bg)"/>
  <rect x="4.5" y="4.5" width="151" height="151" rx="35.5" fill="none" stroke="#b8ef86" stroke-opacity=".25"/>
  <g fill="none" stroke="#b8ef86" stroke-linecap="round" stroke-width="6">
    <path d="M44 52 a40 40 0 0 0 0 56" stroke-opacity=".9"/><path d="M30 40 a58 58 0 0 0 0 80" stroke-opacity=".45"/>
    <path d="M116 52 a40 40 0 0 1 0 56" stroke-opacity=".9"/><path d="M130 40 a58 58 0 0 1 0 80" stroke-opacity=".45"/>
  </g>
  <g fill="url(#emblem-wave)">
    <rect x="54" y="70" width="8" height="20" rx="4"/><rect x="66" y="56" width="8" height="48" rx="4"/>
    <rect x="78" y="42" width="8" height="76" rx="4"/><rect x="90" y="58" width="8" height="44" rx="4"/>
    <rect x="102" y="70" width="8" height="20" rx="4"/>
  </g>
</svg>`;
