// Значки розділів: однакова лінійна графіка 24×24 замість символів і емодзі.
import { html } from "./lib.js";

const PATHS = {
  overview: "M3 12a9 9 0 1 0 18 0a9 9 0 1 0 -18 0M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0 -6 0",
  archive: "M4 5h16v14H4zM9.5 9.2v5.6L14.5 12z",
  recognition: "M4 6h16M4 10h10M4 14h16M4 18h8",
  quality: "M4 19h16M6 16l4-5 3 3 5-7",
  people: "M12 11a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7zM5 20c.8-3.6 3.6-6 7-6s6.2 2.4 7 6",
  services: "M4 5h16v6H4zM4 13h16v6H4zM8 8h.01M8 16h.01",
  data: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zM5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
  settings: "M4 7h10M18 7h2M4 17h4M12 17h8M14 5v4M8 15v4",
  more: "M6 12h.01M12 12h.01M18 12h.01",
};

export const Icon = ({ name }) => html`<svg class="icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor"
  stroke-width=${name === "more" ? 3 : 1.7} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${PATHS[name] || PATHS.more} /></svg>`;
