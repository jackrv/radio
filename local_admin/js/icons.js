// Значки розділів: однакова лінійна графіка 24×24 замість символів і емодзі.
import { html } from "./lib.js";

const PATHS = {
  overview: "M3 10 12 3l9 7v11h-6v-7H9v7H3Z",
  archive: "M4 5h16v14H4zM9.5 9.2v5.6L14.5 12z",
  recognition: "M4 6h16M4 10h10M4 14h16M4 18h8",
  quality: "M4 19h16M6 16l4-5 3 3 5-7",
  codes: "M5 5h14v15H5zM5 9h14M9 3v4M15 3v4M8.5 14h2M13.5 14h2M8.5 17h2",
  lab: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6A2 2 0 0 0 19 18l-5-9V3M7.5 15h9",
  people: "M12 11a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7zM5 20c.8-3.6 3.6-6 7-6s6.2 2.4 7 6",
  services: "M4 5h16v6H4zM4 13h16v6H4zM8 8h.01M8 16h.01",
  data: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zM5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
  settings: "M4 7h10M18 7h2M4 17h4M12 17h8M14 5v4M8 15v4",
  more: "M6 12h.01M12 12h.01M18 12h.01",
  // Служби й рядки.
  node: "M12 12h.01M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8",
  asr: "M4 7h4M4 12h7M4 17h5M14 6l2 12M19 6l-2 12M13.5 10h6.5M13 14h6.5",
  panel: "M4 5h16v14H4zM4 9h16M9 9v10",
  api: "M9 7V3M15 7V3M7 7h10v4a5 5 0 0 1-10 0zM12 16v5",
  tunnel: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  worker: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  code: "M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14",
  system: "M4 8l8-4 8 4-8 4zM4 8v8l8 4 8-4V8M12 12v8",
  network: "M12 4a2 2 0 1 0 0 .01M5 18a2 2 0 1 0 0 .01M19 18a2 2 0 1 0 0 .01M12 6v5M12 11l-6 6M12 11l6 6",
  power: "M12 3v8M6.4 6.6a8 8 0 1 0 11.2 0",
  telegram: "M21 4L3 11l6 2 2 6 3-4 5 4z M9 13l8-6",
  wave: "M3 12h2M7 8v8M11 5v14M15 8v8M19 10v4M21 12h0",
  backup: "M4 7h16v4H4zM6 11v8h12v-8M10 15h4",
  disk: "M4 6h16v12H4zM8 14h.01M12 14h4",
  temp: "M10 14V5a2 2 0 1 1 4 0v9a4 4 0 1 1-4 0z",
  clock: "M12 21a9 9 0 1 0 0-18a9 9 0 0 0 0 18zM12 7v5l3 2",
  check: "M5 12l4 4 10-10",
};

export const Icon = ({ name, size = 20 }) => html`<svg class="icon" viewBox="0 0 24 24" width=${size} height=${size} fill="none" stroke="currentColor"
  stroke-width=${name === "more" ? 3 : 1.7} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${PATHS[name] || PATHS.more} /></svg>`;
