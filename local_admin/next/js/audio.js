// Відтворення в панелі: одночасно грає лише один запис — новий зупиняє попередній.
export function installAudio() {
  document.addEventListener("play", event => {
    const media = event.target;
    if (!(media instanceof HTMLMediaElement)) return;
    for (const other of document.querySelectorAll("audio, video")) if (other !== media && !other.paused) other.pause();
  }, true);
}
