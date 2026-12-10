// «Служби → Схема»: що працює й куди зараз ідуть дані. Наживо, доки вкладка відкрита.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { useResource } from "../store.js";
import { small } from "../media.js";
import { Panel } from "../ui.js";
import { FLOW_PULSE_MS, flowChanges, flowLevel, flowModel, flowPhoneCards } from "./flow-model.js";

// Вузли: прямокутник, підпис, позиція на широкому екрані й зсув на телефоні (та сама схема стовпчиком).
const NODES = [
  { id: "radio", title: "Рація", x: 20, y: 205, w: 130, h: 75, phone: [0, -55] },
  { id: "node", title: "Ефір", x: 225, y: 205, w: 140, h: 75, phone: [60, -55] },
  { id: "asr", title: "Розпізнавання", x: 405, y: 205, w: 170, h: 75, phone: [-135, 80] },
  { id: "db", title: "База", x: 615, y: 205, w: 95, h: 75, phone: [-308, 215] },
  { id: "whisper", title: "Whisper", x: 385, y: 23, w: 210, h: 75, phone: [-375, 262] },
  { id: "telegram", title: "Telegram", x: 800, y: 110, w: 140, h: 75, phone: [-780, 290] },
  { id: "panel", title: "Панель", x: 800, y: 212, w: 140, h: 75, phone: [-780, 278] },
];
const WIDE = { box: "0 0 960 440", home: { x: 200, y: 150, width: 525, height: 165 }, title: { x: 225, y: 184 }, level: [0, 0],
  edges: { air: "M150 230H225", tx: "M225 255H150", segment: "M365 242H405", whisper: "M490 205V98", db: "M575 242H615",
    telegram: "M710 228L800 165", panel: "M710 248H800" },
  // Пристрої: рядок під «Ефіром», спільна шина від нього.
  devices: { x: 200, y: 372, width: 740, h: 58, gap: 10, max: 4, from: [295, 280], bus: 340 } };
const PHONE = { box: "0 0 465 575", home: { x: 255, y: 115, width: 200, height: 400 }, title: { x: 270, y: 138 }, level: [0, -41],
  edges: { air: "M150 175H285", tx: "M285 200H150", segment: "M355 225V285", whisper: "M270 322H220", db: "M355 360V420",
    telegram: "M307 445L160 437", panel: "M307 470L160 520" },
  devices: { x: 20, y: 4, width: 425, h: 50, gap: 10, max: 2, from: [355, 150], bus: 63, up: true } };

// Живий знімок: довге опитування /api/flow?after=seq — сервер відповідає, щойно є новий знімок.
function useFlow(active) {
  const [state, setState] = useState({ flow: null, until: {} });
  const memory = useRef({ seq: null, last: null, home: undefined, shown: null, shownAt: 0, until: {} });
  useEffect(() => {
    if (!active) return;
    let stopped = false, timer = 0;
    const m = memory.current;
    async function poll() {
      let flow = null, waited = false;
      try {
        flow = await request(`/api/flow${m.seq === null ? "" : `?after=${m.seq}`}`);
        waited = flow.seq !== m.seq;   // новий знімок: наступний питаємо одразу
        m.seq = flow.seq; m.shown = flow; m.shownAt = Date.now();
        if (flow.home !== m.home) { m.home = flow.home; m.last = null; }
        if (flow.data) {
          for (const key of flowChanges(m.last, flow.data)) m.until[key] = Date.now() + FLOW_PULSE_MS;
          m.last = flow.data;
        }
      } catch (_) {   // поодинокий збій не гасить схему: знімок старіє сам
        if (m.shown) flow = { ...m.shown, age_s: (m.shown.age_s ?? 0) + (Date.now() - m.shownAt) / 1000 };
      }
      if (stopped) return;
      setState({ flow, until: { ...m.until } });
      timer = setTimeout(poll, document.visibilityState === "visible" ? (waited ? 50 : 1000) : 5000);
    }
    poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [active]);
  return state;
}

function Node({ node, tone, text, shift }) {
  const { x, y, w, h, title } = node, cx = x + w / 2, top = h > 70 ? 35.5 : 30;
  return html`<g class=${`flow-node ${tone}`} transform=${shift ? `translate(${shift[0]} ${shift[1]})` : undefined}>
    <rect x=${x} y=${y} width=${w} height=${h} rx="12" /><circle cx=${x + 14} cy=${y + 14} r="4" />
    <text class="flow-title" x=${cx} y=${y + top}>${title}</text><text class="flow-sub" x=${cx} y=${y + top + 20}>${text}</text>
  </g>`;
}

function Level({ level, shift }) {
  return html`<g class=${`flow-level ${level.tone}`} transform=${shift[1] ? `translate(${shift[0]} ${shift[1]})` : undefined}>
    <title>Рівень входу за секунду; остання фраза; остання фраза, що пройшла поріг MIN_RMS (риска)</title>
    <text class="flow-level-now" x="85" y="130">${level.now}</text>
    <text class="flow-sub" x="85" y="148">${level.phrase}</text>
    <text class="flow-sub" x="85" y="166">${level.passed}</text>
    <rect class="flow-level-track" x="20" y="178" width="130" height="10" rx="5" />
    <rect class="flow-level-bar" x="20" y="178" width=${Math.round(130 * level.part)} height="10" rx="5" />
    <path class="flow-level-mark" d="M0 174V192" transform=${`translate(${20 + Math.round(130 * level.mark)} 0)`} />
  </g>`;
}

// Кожен телефон, що слухає ефір, — окремий вузол схеми, з'єднаний з «Ефіром».
// Коли телефонів більше, ніж уміщається, останній вузол каже «ще N».
const clip = (text, max) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
function Devices({ flow, layout, tone, edges }) {
  const L = layout.devices, phones = flowPhoneCards(flow);
  const known = Array.isArray(flow?.data?.listeners_now), raw = known ? flow.data.listeners_now : [];
  let items = phones.map((p, i) => ({ key: p.name, full: p.name, title: raw[i]?.user_name || raw[i]?.name || p.name, text: `${p.platform || "пристрій"} · ${p.status}`, tone: tone === "busy" ? "busy" : p.tone }));
  if (items.length > L.max) items = [...items.slice(0, L.max - 1),
    { key: "more", title: `ще ${items.length - L.max + 1}`, text: "пристроїв слухають", tone: items[0].tone }];
  if (!items.length) items = [{ key: "none", title: "Пристрої", text: known ? "ніхто не слухає" : "немає даних", tone: "", idle: true }];
  const n = items.length, w = Math.min(230, (L.width - L.gap * (n - 1)) / n);
  const chars = Math.floor((w - 24) / 8.6), [fx, fy] = L.from;
  const centers = items.map((_, i) => L.x + i * (w + L.gap) + w / 2);
  const edgeY = L.up ? L.y + L.h : L.y;
  const lit = (phones.length > 0 && edges.listen) || edges.talk;
  const bus = `M${fx} ${fy}V${L.bus}` + (n > 1 || centers[0] !== fx
    ? `M${Math.min(fx, ...centers)} ${L.bus}H${Math.max(fx, ...centers)}` : "") + centers.map(c => `M${c} ${L.bus}V${edgeY}`).join("");
  return html`<g class="flow-devices">
    <path class=${`flow-edge${lit ? " on" : ""}${edges.talk ? " talk" : ""}`} d=${bus} />
    ${items.map((d, i) => {
      const x = L.x + i * (w + L.gap), cx = x + w / 2;
      return html`<g key=${d.key} class=${`flow-node device ${d.tone}${d.idle ? " idle" : ""}`}>
        <title>${d.full || d.title} — ${d.text}</title>
        <rect x=${x} y=${L.y} width=${w} height=${L.h} rx="12" /><circle cx=${x + 13} cy=${L.y + 13} r="4" />
        <text class="flow-title device-title" x=${cx} y=${L.y + L.h / 2 - 3}>${clip(d.title, chars)}</text>
        <text class="flow-sub" x=${cx} y=${L.y + L.h / 2 + 16}>${clip(d.text, chars + 4)}</text>
      </g>`;
    })}
  </g>`;
}

export default function Flow({ active }) {
  const { flow, until } = useFlow(active);
  const devices = useResource("/api/devices", 10000).data.value;
  const layout = small.value ? PHONE : WIDE;
  const m = flowModel(flow, devices || null, until, Date.now());
  const level = flowLevel(m.live ? flow.data : null);
  const status = m.live ? "Наживо" : flow?.home === null ? "Дім на іншому пристрої: живих даних тут немає" : "Чекаю дані з дому…";
  const homeTitle = m.home ? `Дім: ${m.home === "pi" ? "Pi" : "Mac"}` : "Дім: невідомо";
  return html`<${Panel} title="Схема" actions=${html`<span class=${`small${m.live ? " ok-text" : " muted"}`} role="status">${status}</span>`}>
    <div class="flow-scroll">
      <svg class="flow" viewBox=${layout.box} role="group" aria-label="Схема роботи: рація — дім — Telegram, панель, мобільні пристрої; Whisper на Mac">
        <rect class="flow-home" ...${layout.home} rx="16" />
        <text class="flow-home-title" ...${layout.title}>${homeTitle}</text>
        ${Object.entries(layout.edges).map(([name, d]) => html`<path key=${name} class=${`flow-edge${m.edges[name] ? " on" : ""}`} d=${d} />`)}
        ${NODES.map(node => html`<${Node} key=${node.id} node=${node} tone=${m.nodes[node.id][0]} text=${m.nodes[node.id][1]}
          shift=${small.value ? node.phone : null} />`)}
        <${Devices} flow=${flow} layout=${layout} tone=${m.nodes.iphone[0]} edges=${m.edges} />
        <${Level} level=${level} shift=${layout.level} />
      </svg>
    </div>
    <p class="muted small flow-legend"><span class="ok">працює</span><span class="busy">ідуть дані</span><span class="warn">пауза</span><span class="bad">зупинено</span><span>немає даних / не підключено</span></p>
  <//>`;
}
