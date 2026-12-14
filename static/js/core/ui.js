/**
 * UI Helpers (Formatação Kwanza RN-059, Datas, Escape Anti-XSS, Toasts, Modais)
 */
window.UI = (() => {
  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function formatKwanza(centimos, showZeroDecimals = false) {
    const n = Number(centimos || 0);
    const isNeg = n < 0;
    const abs = Math.abs(Math.round(n));
    const intPart = Math.floor(abs / 100);
    const decPart = abs % 100;
    const intStr = String(intPart).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    const prefix = isNeg ? '-' : '';
    if (decPart === 0 && !showZeroDecimals) {
      return `${prefix}${intStr} Kz`;
    }
    return `${prefix}${intStr},${String(decPart).padStart(2, '0')} Kz`;
  }

  function formatDateTime(iso) {
    if (!iso) return '—';
    try {
      const d = new Date(iso);
      return d.toLocaleString('pt-PT', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
      });
    } catch {
      return String(iso);
    }
  }

  function resolveMediaUrl(url) {
    if (!url) return '';
    const s = String(url).trim();
    if (!s) return '';
    if (s.startsWith('/media/') || s.startsWith('/static/')) {
      return s;
    }
    // Se apontar para host de produção mas estivermos em localhost/127.0.0.1, manter URL como está
    return s;
  }

  function toast(message, type = 'info', durationMs = 3800) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.innerHTML = `<span>${escapeHtml(message)}</span><button type="button" style="background:none;border:none;color:inherit;cursor:pointer;font-weight:900;">✕</button>`;
    el.querySelector('button').onclick = () => el.remove();
    container.appendChild(el);
    setTimeout(() => {
      if (el.parentNode) el.remove();
    }, durationMs);
  }

  function openModal({ title = '', bodyHtml = '', large = false, onMount = null }) {
    const root = document.getElementById('global-modal');
    if (!root) return;
    root.innerHTML = `
      <div class="modal-backdrop" data-modal-backdrop>
        <div class="modal-panel ${large ? 'modal-lg' : ''}" role="dialog" aria-modal="true">
          <div class="modal-header">
            <h3 style="margin:0;font-size:1.05rem;font-weight:900;">${escapeHtml(title)}</h3>
            <button type="button" class="modal-close" data-modal-close>✕</button>
          </div>
          <div id="global-modal-body">${bodyHtml}</div>
        </div>
      </div>
    `;
    root.classList.remove('hidden');
    root.querySelector('[data-modal-close]').onclick = closeModal;
    root.querySelector('[data-modal-backdrop]').onclick = (e) => {
      if (e.target && e.target.hasAttribute('data-modal-backdrop')) closeModal();
    };
    if (typeof onMount === 'function') {
      onMount(document.getElementById('global-modal-body'));
    }
  }

  function closeModal() {
    const root = document.getElementById('global-modal');
    if (!root) return;
    root.classList.add('hidden');
    root.innerHTML = '';
  }

  function confirmDialog({ title, message, confirmLabel = 'Confirmar', danger = false }) {
    return new Promise((resolve) => {
      openModal({
        title,
        bodyHtml: `
          <p class="text-sm text-muted" style="margin-top:0;">${escapeHtml(message)}</p>
          <div class="flex justify-between gap-2 mt-3">
            <button type="button" class="btn btn-secondary w-full" id="confirm-cancel-btn">Cancelar</button>
            <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'} w-full" id="confirm-ok-btn">${escapeHtml(confirmLabel)}</button>
          </div>
        `,
        onMount: (body) => {
          body.querySelector('#confirm-cancel-btn').onclick = () => {
            closeModal();
            resolve(false);
          };
          body.querySelector('#confirm-ok-btn').onclick = () => {
            closeModal();
            resolve(true);
          };
        },
      });
    });
  }

  function debounce(fn, waitMs = 320) {
    let t = null;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...args), waitMs);
    };
  }

  function getQueryParam(name) {
    return new URLSearchParams(window.location.search).get(name);
  }

  const SVG_IMG_PLACEHOLDER =
    'data:image/svg+xml;charset=utf-8,' +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100"><rect width="160" height="100" fill="#F0F5FA"/><text x="50%" y="56%" text-anchor="middle" font-size="28">🍽️</text></svg>'
    );

  function onImgError(imgEl) {
    if (!imgEl || imgEl.dataset.fallbackApplied) return;
    imgEl.dataset.fallbackApplied = '1';
    imgEl.src = SVG_IMG_PLACEHOLDER;
  }

  function skeletonCards(count = 3, height = 220, gridClass = 'grid-3') {
    const cards = Array.from({ length: count })
      .map(() => `<div class="card skeleton" style="height:${Number(height)}px;"></div>`)
      .join('');
    return gridClass ? `<div class="${gridClass}">${cards}</div>` : cards;
  }

  function renderEmptyState(icon, title, subtitle, actionHtml = '') {
    return `
      <div class="empty-state">
        <div class="empty-state-icon">${icon}</div>
        <h3 style="margin:0 0 6px;font-weight:800;">${escapeHtml(title)}</h3>
        <p class="text-sm text-muted" style="margin:0 0 14px;">${escapeHtml(subtitle)}</p>
        ${actionHtml}
      </div>
    `;
  }

  return {
    escapeHtml,
    formatKwanza,
    formatDateTime,
    resolveMediaUrl,
    onImgError,
    skeletonCards,
    toast,
    openModal,
    closeModal,
    confirmDialog,
    debounce,
    getQueryParam,
    renderEmptyState,
  };
})();
