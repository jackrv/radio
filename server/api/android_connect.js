const token = location.hash.slice(1);
const notice = document.getElementById('notice');

if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
  notice.textContent = 'Відкрийте посилання з Telegram. Щоб отримати нове, надішліть боту /start.';
} else {
  const fallback = encodeURIComponent(location.origin + '/android/connect?install=1#' + token);
  const open = document.getElementById('open-app');
  open.href = 'intent://' + location.hostname + '/android/connect#Intent;scheme=https;'
    + 'package=ua.radio345;S.radio345_activation=' + token + ';S.browser_fallback_url=' + fallback + ';end';
  open.hidden = false;
  document.getElementById('actions').hidden = false;

  const field = document.getElementById('code');
  field.value = token;
  document.getElementById('manual').hidden = false;
  field.addEventListener('focus', () => field.select());

  const downloadFailed = () => {
    notice.textContent = 'Для завантаження APK відкрийте цю сторінку в Chrome.';
  };
  if (globalThis.crypto?.subtle) {
    crypto.subtle.digest('SHA-256', new TextEncoder().encode(token)).then(bytes => {
      const code = Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
      const download = document.getElementById('download');
      download.href = '/android/apk?code=' + code;
      download.hidden = false;
      document.getElementById('install-help').hidden = false;
    }).catch(downloadFailed);
  } else {
    downloadFailed();
  }
}
