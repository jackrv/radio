// Формат чисел і часу (місцевий час, українською).
export const num = v => (typeof v === "number" ? v.toLocaleString("uk-UA") : "—");
export const fix = (v, d = 2) => (typeof v === "number" ? v.toFixed(d) : "—");
export const pct = v => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "—");
export const now = () => Date.now() / 1000;

export function ago(seconds) {
  if (typeof seconds !== "number" || !isFinite(seconds)) return "—";
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} с`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} хв`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} год ${Math.round((seconds % 3600) / 60)} хв`;
  return `${Math.floor(seconds / 86400)} д ${Math.floor((seconds % 86400) / 3600)} год`;
}

export const stamp = unix => new Date(unix * 1000).toLocaleString("uk-UA",
  { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
export const clock = unix => new Date(unix * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
// Рядок часу з бази (UTC без зони) → unix.
export const utcTs = text => (text ? Date.parse(text.replace(" ", "T") + "Z") / 1000 : null);

// Розміри: файли копій — КБ/МБ; диск і архів — МіБ/ГіБ.
export const size = bytes => (typeof bytes !== "number" ? "—" : bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} МБ` : `${Math.round(bytes / 1024)} КБ`);
export const storageSize = value => (typeof value !== "number" ? "—"
  : value >= 1073741824 ? `${(value / 1073741824).toFixed(2)} ГіБ` : `${(value / 1048576).toFixed(1)} МіБ`);
export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
