/**
 * Painel Administrativo Personalizado (Vanilla JS ES6+)
 * Pesquisa na sidebar, seleção em massa, edição inline rápida, inlines dinâmicos,
 * rollback 1-clique, Estúdio de Temas em tempo real e contador de sessão Staff (5 min).
 */
(() => {
  'use strict';

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function showToast(msg, tone = 'info') {
    let container = document.getElementById('ca-toast-container');
    if (!container) {
      container = document.createElement('div');
      container.id = 'ca-toast-container';
      container.className = 'ca-toast-container';
      document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = 'ca-toast';
    if (tone === 'success') toast.style.background = '#15803D';
    if (tone === 'error') toast.style.background = '#B91C1C';
    toast.textContent = String(msg || '');
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3600);
  }

  // 1. Sidebar Mobile + Pesquisa Rápida
  function initSidebar() {
    const sidebar = document.getElementById('ca-sidebar');
    const backdrop = document.getElementById('ca-backdrop');
    const toggleBtn = document.getElementById('ca-menu-toggle');
    if (toggleBtn && sidebar && backdrop) {
      const close = () => {
        sidebar.classList.remove('open');
        backdrop.classList.remove('open');
      };
      toggleBtn.addEventListener('click', () => {
        sidebar.classList.toggle('open');
        backdrop.classList.toggle('open');
      });
      backdrop.addEventListener('click', close);
    }

    const searchInput = document.getElementById('ca-sidebar-search');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        const term = searchInput.value.trim().toLowerCase();
        document.querySelectorAll('.ca-nav-section').forEach((sec) => {
          let visibleCount = 0;
          sec.querySelectorAll('.ca-nav-link').forEach((lnk) => {
            const label = (lnk.textContent || '').toLowerCase();
            const match = !term || label.includes(term);
            lnk.style.display = match ? 'flex' : 'none';
            if (match) visibleCount += 1;
          });
          sec.style.display = visibleCount > 0 ? 'block' : 'none';
        });
      });
    }
  }

  // 2. Seleção Múltipla e Ações em Massa + Export CSV Selecionado
  function initBulkTable() {
    const selectAll = document.getElementById('ca-select-all');
    const rowChecks = () => Array.from(document.querySelectorAll('.ca-row-check'));
    const countEl = document.getElementById('ca-selected-count');

    function updateCounter() {
      if (!countEl) return;
      const n = rowChecks().filter((c) => c.checked).length;
      countEl.textContent = n > 0 ? `${n} selecionado(s)` : '';
    }

    if (selectAll) {
      selectAll.addEventListener('change', () => {
        rowChecks().forEach((c) => { c.checked = selectAll.checked; });
        updateCounter();
      });
    }
    rowChecks().forEach((c) => c.addEventListener('change', updateCounter));

    const bulkForm = document.getElementById('ca-bulk-form');
    if (bulkForm) {
      bulkForm.addEventListener('submit', (e) => {
        const sel = bulkForm.querySelector('select[name="action"]');
        const actionVal = sel ? sel.value : '';
        if (!actionVal) {
          e.preventDefault();
          showToast('Escolha uma ação para executar.', 'error');
          return;
        }
        const opt = sel.options[sel.selectedIndex];
        const confirmMsg = opt ? opt.getAttribute('data-confirm') : '';
        if (actionVal !== 'export_to_csv' && rowChecks().filter((c) => c.checked).length === 0) {
          e.preventDefault();
          showToast('Selecione pelo menos um registo na tabela.', 'error');
          return;
        }
        if (confirmMsg && !window.confirm(confirmMsg)) {
          e.preventDefault();
        }
      });
    }
  }

  // 3. Edição Rápida Inline na Tabela (ex: AppBannerDinamico)
  function initQuickInlineEdit() {
    document.querySelectorAll('[data-inline-save]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const url = btn.getAttribute('data-inline-save');
        const tr = btn.closest('tr');
        if (!url || !tr) return;
        const payload = {};
        tr.querySelectorAll('[data-inline-field]').forEach((inp) => {
          const fname = inp.getAttribute('data-inline-field');
          if (!fname) return;
          payload[fname] = inp.type === 'checkbox' ? inp.checked : inp.value;
        });

        btn.disabled = true;
        try {
          const res = await fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify(payload),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.erro || 'Falha ao guardar.');
          showToast('Linha atualizada em tempo real.', 'success');
        } catch (err) {
          showToast(err.message || 'Erro na gravação rápida.', 'error');
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  // 4. Gestão Dinâmica de Linhas Inline (Adicionar / Remover Nova Linha)
  function initInlineBuilders() {
    document.querySelectorAll('[data-add-inline]').forEach((btn) => {
      let nextIndex = 0;
      const key = btn.getAttribute('data-add-inline');
      const tbody = document.getElementById(`tbody-inline-${key}`);
      if (tbody) {
        tbody.addEventListener('click', (e) => {
          const remBtn = e.target.closest('[data-remove-new-inline]');
          if (remBtn) {
            remBtn.closest('tr')?.remove();
          }
        });
      }
      btn.addEventListener('click', () => {
        const tpl = document.getElementById(`tpl-inline-${key}`);
        if (!tpl || !tbody) return;
        tbody.querySelectorAll('.ca-empty-row').forEach((r) => r.remove());
        const idx = nextIndex++;
        const html = tpl.innerHTML.replace(/__NEW_IDX__/g, String(idx));
        const temp = document.createElement('tbody');
        temp.innerHTML = html.trim();
        const tr = temp.firstElementChild;
        if (tr) tbody.appendChild(tr);
      });
    });
  }

  // 5. Rollback 1-Clique de ParametroHistorico
  function initRollbackButtons() {
    document.querySelectorAll('[data-rollback-url]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const url = btn.getAttribute('data-rollback-url');
        const ver = btn.getAttribute('data-rollback-ver') || '';
        if (!url) return;
        if (!window.confirm(`Reverter parâmetro para a versão v${ver}?`)) return;
        btn.disabled = true;
        try {
          const res = await fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': getCsrfToken() },
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.erro || 'Falha no rollback.');
          showToast(data.mensagem || 'Snapshot revertido com sucesso!', 'success');
          setTimeout(() => window.location.reload(), 700);
        } catch (err) {
          showToast(err.message || 'Erro ao executar rollback.', 'error');
          btn.disabled = false;
        }
      });
    });
  }

  // 6. Filtro instantâneo em caixas M2M (Grupos / Permissões)
  function initM2MFilters() {
    document.querySelectorAll('[data-m2m-filter]').forEach((inp) => {
      const targetId = inp.getAttribute('data-m2m-filter');
      const box = document.getElementById(targetId);
      if (!box) return;
      inp.addEventListener('input', () => {
        const q = inp.value.trim().toLowerCase();
        box.querySelectorAll('.ca-m2m-item').forEach((item) => {
          const txt = (item.textContent || '').toLowerCase();
          item.style.display = !q || txt.includes(q) ? 'flex' : 'none';
        });
      });
    });
  }

  // 7. Estúdio de Temas — Preview Ao Vivo
  function initThemeStudio() {
    const form = document.getElementById('ca-theme-form');
    const preview = document.getElementById('ca-theme-preview');
    if (!form || !preview) return;

    const pairs = [
      ['primary_hex_picker', 'primary_hex'],
      ['primary_contrast_picker', 'primary_contrast'],
      ['font_heading_picker', 'font_color_heading'],
      ['font_default_picker', 'font_color_default'],
      ['font_subtle_picker', 'font_color_subtle'],
      ['bg_body_picker', 'background_body'],
      ['bg_sidebar_picker', 'background_sidebar'],
      ['bg_cards_picker', 'background_cards'],
      ['bg_header_picker', 'background_header'],
      ['icons_picker', 'icons_color'],
    ];

    function applyPreview() {
      const getVal = (id) => (document.getElementById(id) || {}).value || '';
      preview.style.setProperty('--ca-primary', getVal('primary_hex') || '#EA1D2C');
      preview.style.setProperty('--ca-primary-contrast', getVal('primary_contrast') || '#FFFFFF');
      preview.style.setProperty('--ca-text-heading', getVal('font_color_heading') || '#111827');
      preview.style.setProperty('--ca-text-default', getVal('font_color_default') || '#1F2937');
      preview.style.setProperty('--ca-text-subtle', getVal('font_color_subtle') || '#6B7280');
      preview.style.setProperty('--ca-bg-body', getVal('background_body') || '#F8FAFC');
      preview.style.setProperty('--ca-bg-sidebar', getVal('background_sidebar') || '#FFFFFF');
      preview.style.setProperty('--ca-bg-cards', getVal('background_cards') || '#FFFFFF');
      preview.style.setProperty('--ca-bg-header', getVal('background_header') || '#FFFFFF');
      preview.style.setProperty('--ca-icons', getVal('icons_color') || '#EA1D2C');
      preview.style.setProperty('--ca-radius', getVal('border_radius') || '0.75rem');
    }

    pairs.forEach(([pickerId, textId]) => {
      const picker = document.getElementById(pickerId);
      const text = document.getElementById(textId);
      if (picker && text) {
        picker.addEventListener('input', () => { text.value = picker.value.toUpperCase(); applyPreview(); });
        text.addEventListener('input', () => {
          if (/^#[0-9a-fA-F]{6}$/.test(text.value.trim())) picker.value = text.value.trim();
          applyPreview();
        });
      }
    });
    const rad = document.getElementById('border_radius');
    if (rad) rad.addEventListener('change', applyPreview);
    applyPreview();
  }

  // 8. Monitor de Inatividade Staff (5 min sincronizado com backend)
  function initIdleMonitor() {
    const badge = document.getElementById('ca-idle-badge');
    const sec = Number(document.body.getAttribute('data-staff-timeout') || '300');
    const limitMs = Math.max(60, sec) * 1000;
    const KEY = 'ango_ifood_last_activity_ts';
    let lastBumpAt = 0;
    let loggingOut = false;

    function bump(force = false) {
      const now = Date.now();
      if (!force && (now - lastBumpAt) < 5000) return;
      lastBumpAt = now;
      try { localStorage.setItem(KEY, String(now)); } catch (_) {}
    }
    bump(true);
    ['click', 'keydown', 'mousemove', 'touchstart'].forEach((ev) => {
      window.addEventListener(ev, () => bump(false), { passive: true });
    });

    setInterval(async () => {
      if (loggingOut) return;
      let last = Date.now();
      try {
        const stored = Number(localStorage.getItem(KEY) || '0');
        if (stored > 0) last = stored;
      } catch (_) {}
      const remaining = Math.max(0, limitMs - (Date.now() - last));
      if (badge) {
        const mins = Math.floor(remaining / 60000);
        const secs = Math.floor((remaining % 60000) / 1000);
        badge.textContent = `Sessão segura: ${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
      }
      if (remaining <= 0) {
        loggingOut = true;
        try {
          await fetch('/api/v1/web-session/logout/', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify({}),
          });
        } catch (_) {}
        try {
          localStorage.removeItem(KEY);
          localStorage.removeItem('ango_access_token');
          localStorage.removeItem('ango_refresh_token');
          localStorage.removeItem('ango_user_profile');
        } catch (_) {}
        const nextPath = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.href = `/entrar/?reason=staff_timeout&next=${nextPath}`;
      }
    }, 1000);
  }

  // 9. Botão de Logout seguro
  function initLogout() {
    const btn = document.getElementById('ca-logout-btn');
    if (!btn) return;
    btn.addEventListener('click', async () => {
      try {
        await fetch('/api/v1/web-session/logout/', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify({}),
        });
      } catch (_) {}
      try {
        localStorage.removeItem('ango_access_token');
        localStorage.removeItem('ango_refresh_token');
        localStorage.removeItem('ango_user_profile');
      } catch (_) {}
      window.location.href = '/entrar/';
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initSidebar();
    initBulkTable();
    initQuickInlineEdit();
    initInlineBuilders();
    initRollbackButtons();
    initM2MFilters();
    initThemeStudio();
    initIdleMonitor();
    initLogout();
  });

  window.CustomAdmin = { showToast, getCsrfToken };
})();
