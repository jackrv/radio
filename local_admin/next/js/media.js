// Ширина екрана як сигнал: телефон (до 900 px) отримує нижнє меню замість бічного.
import { signal } from "./lib.js";

const query = matchMedia("(max-width: 900px)");
export const narrow = signal(query.matches);
query.addEventListener("change", event => { narrow.value = event.matches; });
