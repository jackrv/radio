// Ширина екрана як сигнал: телефон (до 900 px) отримує нижнє меню замість бічного.
import { signal } from "./lib.js";

const query = matchMedia("(max-width: 900px)");
export const narrow = signal(query.matches);
query.addEventListener("change", event => { narrow.value = event.matches; });

// Вузький телефон (до 700 px): схеми й таблиці перебудовуються стовпчиком.
const smallQuery = matchMedia("(max-width: 700px)");
export const small = signal(smallQuery.matches);
smallQuery.addEventListener("change", event => { small.value = event.matches; });
