// Лічильники в меню, які наповнюють різні сторінки.
import { signal } from "./lib.js";

// Незбережені картки аудіоархіву (ставить сторінка «Записи»).
export const archiveDrafts = signal(0);
