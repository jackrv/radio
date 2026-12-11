// Єдина точка входу до бібліотек: сторінки імпортують усе звідси, а не з vendor/.
import { h, render, Fragment, createContext, Component } from "../vendor/preact.js";
import { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "../vendor/hooks.js";
import { batch, computed, effect, signal, untracked, useComputed, useSignal, useSignalEffect } from "../vendor/signals.js";
import htm from "../vendor/htm.js";

export const html = htm.bind(h);
export { h, render, Fragment, createContext };
export { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState };
export { batch, computed, effect, signal, untracked, useComputed, useSignal, useSignalEffect };

// Компонент, що перемальовується лише тоді, коли змінились його властивості (порівняння за посиланням).
export function memo(fn) {
  class Memo extends Component {
    shouldComponentUpdate(next) {
      for (const key in next) if (next[key] !== this.props[key]) return true;
      for (const key in this.props) if (!(key in next)) return true;
      return false;
    }
    render(props) { return h(fn, props); }
  }
  Memo.displayName = `memo(${fn.name || "component"})`;
  return Memo;
}
