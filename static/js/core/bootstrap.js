/**
 * Bootstrap Server-Driven UI (/api/v1/system/bootstrap/ com ETag 304)
 */
window.Bootstrap = (() => {
  const ETAG_KEY = 'ango_bootstrap_etag';
  const DATA_KEY = 'ango_bootstrap_data';
  let currentData = null;

  async function load() {
    try {
      const headers = {};
      const cachedEtag = localStorage.getItem(ETAG_KEY);
      if (cachedEtag) headers['If-None-Match'] = cachedEtag;

      const res = await fetch('/api/v1/system/bootstrap/', { headers });
      if (res.status === 304) {
        const raw = localStorage.getItem(DATA_KEY);
        if (raw) currentData = JSON.parse(raw);
      } else if (res.ok) {
        currentData = await res.json();
        const etag = res.headers.get('ETag');
        if (etag) localStorage.setItem(ETAG_KEY, etag);
        localStorage.setItem(DATA_KEY, JSON.stringify(currentData));
      }
    } catch {
      const raw = localStorage.getItem(DATA_KEY);
      if (raw) currentData = JSON.parse(raw);
    }

    if (currentData) apply(currentData);
    return currentData;
  }

  function apply(data) {
    // Aplica nome da marca se existir
    const appName = data?.branding?.app_name;
    if (appName) {
      document.querySelectorAll('[data-brand-name]').forEach((el) => {
        el.textContent = appName;
      });
    }

    // Aplica banners dinâmicos na Home
    const bannersSlot = document.getElementById('dynamic-banners-slot');
    if (bannersSlot && Array.isArray(data.banners) && data.banners.length > 0) {
      bannersSlot.innerHTML = `
        <div class="banners-carousel mb-3">
          ${data.banners.map((b) => `
            <div class="dynamic-banner" style="background:${window.UI.escapeHtml(b.cor_fundo || '#EA1D2C')};color:${window.UI.escapeHtml(b.cor_texto || '#FFFFFF')};">
              <div>
                <div style="font-weight:900;font-size:0.98rem;">${window.UI.escapeHtml(b.titulo)}</div>
                <div style="font-size:0.8rem;opacity:0.92;margin-top:3px;">${window.UI.escapeHtml(b.subtitulo || '')}</div>
              </div>
              ${b.imagem_url ? `<img src="${window.UI.escapeHtml(window.UI.resolveMediaUrl(b.imagem_url))}" alt="${window.UI.escapeHtml(b.titulo)}" width="68" height="68" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" />` : ''}
            </div>
          `).join('')}
        </div>
      `;
    }
  }

  function getData() {
    return currentData;
  }

  document.addEventListener('DOMContentLoaded', load);
  return { load, getData };
})();
