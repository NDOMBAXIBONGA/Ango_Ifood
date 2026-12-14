/**
 * Portal do Cliente — Descoberta de Lojas (/)
 */
document.addEventListener('DOMContentLoaded', () => {
  const grid = document.getElementById('stores-grid');
  if (!grid) return;

  let coords = {
    lat: parseFloat(localStorage.getItem('ango_lat') || '-8.8368'),
    lng: parseFloat(localStorage.getItem('ango_lng') || '13.2343'),
  };
  let activeMode = 'stores';
  let activeProvince = '';

  // Saudação personalizada e localização inicial na pílula do topo
  const greetingEl = document.getElementById('home-hero-greeting');
  if (greetingEl) {
    const user = window.Auth?.getUser?.();
    const firstName = (user?.nome || '').trim().split(/\s+/)[0];
    greetingEl.textContent = firstName ? `Olá, ${firstName}!` : 'Olá!';
  }
  const geoStatusEl = document.getElementById('geo-hub-status');
  const savedLabel = localStorage.getItem('ango_active_address_label');
  if (geoStatusEl && savedLabel) {
    geoStatusEl.textContent = savedLabel;
  }

  // Toggle do menu de filtros
  const filterMenu = document.getElementById('home-filter-menu');
  const filterToggleBtn = document.getElementById('btn-toggle-filters');
  const filterCloseBtn = document.getElementById('btn-close-filters');
  if (filterToggleBtn && filterMenu) {
    filterToggleBtn.addEventListener('click', () => {
      const isHidden = filterMenu.classList.toggle('hidden');
      filterToggleBtn.setAttribute('aria-expanded', String(!isHidden));
    });
  }
  if (filterCloseBtn && filterMenu) {
    filterCloseBtn.addEventListener('click', () => {
      filterMenu.classList.add('hidden');
      filterToggleBtn?.setAttribute('aria-expanded', 'false');
    });
  }

  async function loadProvinces() {
    const sel = document.getElementById('province-quick-select');
    if (!sel) return;
    try {
      const data = await window.API.get('/api/v1/geo/provincias/', { skipAuth: true });
      const list = data.provincias || [];
      sel.innerHTML = '<option value="">Todas as Províncias de Angola</option>' +
        list.map((p) => `<option value="${window.UI.escapeHtml(p.nome)}" data-lat="${p.latitude}" data-lng="${p.longitude}">${window.UI.escapeHtml(p.nome)} (${p.lojas_ativas_count || 0})</option>`).join('');
    } catch {}
  }

  async function detectGps() {
    if (!navigator.geolocation) {
      window.UI.toast('Geolocalização não suportada neste navegador.', 'warning');
      return;
    }
    window.UI.toast('A detetar localização GPS...', 'info');
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        localStorage.setItem('ango_lat', String(coords.lat));
        localStorage.setItem('ango_lng', String(coords.lng));
        try {
          const geo = await window.API.get(`/api/v1/geo/detectar/?lat=${coords.lat}&lng=${coords.lng}`, { skipAuth: true });
          const provName = geo?.provincia_detectada?.nome || 'Angola';
          const hubName = geo?.hub_mais_proximo?.nome || provName;
          const label = `${hubName}, ${provName}`;
          localStorage.setItem('ango_active_address_label', label);
          const lbl = document.getElementById('header-address-label');
          if (lbl) lbl.textContent = label;
          document.getElementById('geo-hub-status').textContent = `Localização GPS ativa: ${label}`;
        } catch {}
        loadActiveView();
      },
      () => {
        window.UI.toast('Não foi possível obter o GPS. A usar localização padrão.', 'warning');
      },
      { enableHighAccuracy: true, timeout: 7000 }
    );
  }

  async function loadActiveView() {
    if (activeMode === 'products') {
      await loadProducts();
    } else {
      await loadStores();
    }
  }

  async function loadStores() {
    const q = (document.getElementById('store-search-input')?.value || '').trim();
    const params = new URLSearchParams({
      lat: String(coords.lat),
      lng: String(coords.lng),
      show_closed: 'true',
      page_size: '40',
    });
    if (q) params.set('q', q);
    params.set('provincia', activeProvince || 'TODAS');
    grid.innerHTML = window.UI.skeletonCards(3, 240, '');

    try {
      const res = await window.API.get(`/api/v1/catalog/stores/?${params.toString()}`, { skipAuth: true });
      const stores = Array.isArray(res) ? res : (res?.results || []);
      renderStores(stores);
    } catch (err) {
      grid.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar lojas', err.message);
    }
  }

  async function loadProducts() {
    const q = (document.getElementById('store-search-input')?.value || '').trim();
    const params = new URLSearchParams({
      provincia: activeProvince || 'TODAS',
      limit: '60',
    });
    if (q) params.set('q', q);
    grid.innerHTML = window.UI.skeletonCards(3, 240, '');

    try {
      const res = await window.API.get(`/api/v1/catalog/products/?${params.toString()}`, { skipAuth: true });
      const products = Array.isArray(res) ? res : (res?.results || []);
      renderProducts(products);
    } catch (err) {
      grid.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar produtos', err.message);
    }
  }

  function renderProducts(products) {
    if (!products || products.length === 0) {
      grid.innerHTML = window.UI.renderEmptyState(
        '🛍️',
        'Nenhum produto encontrado',
        'Experimente pesquisar outro prato ou selecionar outra província de Angola.'
      );
      return;
    }
    grid.innerHTML = products.map((p) => {
      const imgUrl = window.UI.resolveMediaUrl(p.imagem_url) || 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?w=600&auto=format&fm=webp&q=75';
      const statusBadge = p.loja_aberta !== false
        ? '<span class="badge badge-success" style="position:absolute;top:10px;right:10px;">Disponível</span>'
        : '<span class="badge badge-danger" style="position:absolute;top:10px;right:10px;">Loja Fechada</span>';
      return `
        <article class="card store-card" onclick="window.location.href='/loja/${window.UI.escapeHtml(p.loja_id)}/'">
          <div class="store-card-cover">
            <img src="${window.UI.escapeHtml(imgUrl)}" alt="${window.UI.escapeHtml(p.nome)}" width="400" height="165" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" />
            ${statusBadge}
          </div>
          <div class="store-card-body">
            <div class="flex items-center justify-between gap-2">
              <h3 style="margin:0;font-size:1.02rem;font-weight:800;">${window.UI.escapeHtml(p.nome)}</h3>
              <strong style="color:var(--brand-primary);white-space:nowrap;">${window.UI.formatKwanza(p.preco_base || 0)}</strong>
            </div>
            ${p.descricao ? `<div class="text-xs text-muted mt-1" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">${window.UI.escapeHtml(p.descricao)}</div>` : ''}
            <div class="flex items-center justify-between flex-wrap gap-1 mt-2">
              <span class="text-xs font-bold">🏪 ${window.UI.escapeHtml(p.loja_nome || 'Restaurante')}</span>
              <span class="badge badge-neutral">${window.UI.escapeHtml(p.categoria_nome || 'Cardápio')}</span>
            </div>
          </div>
        </article>
      `;
    }).join('');
  }

  function renderStores(stores) {
    if (!stores || stores.length === 0) {
      grid.innerHTML = window.UI.renderEmptyState(
        '🍽️',
        'Nenhuma loja encontrada',
        'Experimente limpar os filtros ou selecionar outra província de Angola.'
      );
      return;
    }
    grid.innerHTML = stores.map((s) => {
      const aberta = s.is_aberta !== false;
      const taxa = s.is_entrega_gratis || s.taxa_entrega === 0
        ? '<span class="badge badge-success">Entrega Grátis</span>'
        : `<span class="badge badge-neutral">Entrega ${window.UI.formatKwanza(s.taxa_entrega || 50000)}</span>`;
      const sponsored = s.is_patrocinado ? '<span class="badge badge-warning" style="position:absolute;top:10px;left:10px;">⭐ Patrocinado</span>' : '';
      const statusBadge = aberta
        ? '<span class="badge badge-success" style="position:absolute;top:10px;right:10px;">Aberta</span>'
        : `<span class="badge badge-danger" style="position:absolute;top:10px;right:10px;">Fechada ${s.proximo_horario_abertura ? '• ' + window.UI.escapeHtml(s.proximo_horario_abertura) : ''}</span>`;
      const imgUrl = window.UI.resolveMediaUrl(s.imagem_url) || 'https://images.unsplash.com/photo-1504674900247-0877df9cc836?w=600&auto=format&fm=webp&q=75';

      return `
        <article class="card store-card" onclick="window.location.href='/loja/${window.UI.escapeHtml(s.id)}/'">
          <div class="store-card-cover">
            <img src="${window.UI.escapeHtml(imgUrl)}" alt="${window.UI.escapeHtml(s.nome)}" width="400" height="165" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" />
            ${sponsored}
            ${statusBadge}
          </div>
          <div class="store-card-body">
            <div class="flex items-center justify-between gap-2">
              <h3 style="margin:0;font-size:1.03rem;font-weight:800;">${window.UI.escapeHtml(s.nome)}</h3>
              <span class="badge badge-warning">★ ${window.UI.escapeHtml(s.score_reputacao || '5.0')}</span>
            </div>
            <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(s.tipo_cozinha || 'Restaurante')} • ${window.UI.escapeHtml(s.morada_texto || 'Angola')}</div>
            <div class="flex items-center justify-between flex-wrap gap-1 mt-2">
              <span class="text-xs font-bold">⏱ ${s.eta_minutos_estimado || 25} min • ${s.distancia_km ?? 1.2} km</span>
              ${taxa}
            </div>
          </div>
        </article>
      `;
    }).join('');
  }

  document.getElementById('btn-detect-gps')?.addEventListener('click', detectGps);
  document.getElementById('store-search-input')?.addEventListener('input', window.UI.debounce(loadActiveView, 350));

  document.getElementById('province-quick-select')?.addEventListener('change', (e) => {
    const opt = e.target.selectedOptions[0];
    activeProvince = e.target.value;
    if (opt && opt.dataset.lat && opt.dataset.lng) {
      coords = { lat: parseFloat(opt.dataset.lat), lng: parseFloat(opt.dataset.lng) };
      localStorage.setItem('ango_lat', String(coords.lat));
      localStorage.setItem('ango_lng', String(coords.lng));
      localStorage.setItem('ango_active_address_label', activeProvince || 'Luanda, Angola');
      const lbl = document.getElementById('header-address-label');
      if (lbl) lbl.textContent = activeProvince || 'Luanda, Angola';
    }
    loadActiveView();
  });

  document.querySelectorAll('#home-mode-tabs .home-mode-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('#home-mode-tabs .home-mode-tab').forEach((t) => {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');
      activeMode = tab.dataset.mode || 'stores';
      loadActiveView();
    });
  });

  async function loadSpotlight() {
    try {
      const prov = activeProvince || 'TODAS';
      const [storesRes, prodsRes] = await Promise.all([
        window.API.get(`/api/v1/catalog/stores/?lat=${coords.lat}&lng=${coords.lng}&provincia=${encodeURIComponent(prov)}&show_closed=true&page_size=5`, { skipAuth: true }),
        window.API.get(`/api/v1/catalog/products/?provincia=${encodeURIComponent(prov)}&limit=12`, { skipAuth: true }),
      ]);
      const stores = Array.isArray(storesRes) ? storesRes : (storesRes?.results || []);
      const prods = Array.isArray(prodsRes) ? prodsRes : (prodsRes?.results || []);

      const banner = document.getElementById('home-promo-banner');
      if (banner && stores.length > 0) {
        const featured = stores.find((s) => s.is_aberta !== false) || stores[0];
        banner.href = `/loja/${featured.id}/`;
        document.getElementById('home-promo-kicker').textContent = featured.is_entrega_gratis
          ? '🚚 Entrega Grátis • Destaque'
          : `⭐ ${featured.score_reputacao || '5.0'} • Restaurante em Destaque`;
        document.getElementById('home-promo-title').textContent = featured.nome || 'Restaurante em Destaque';
        document.getElementById('home-promo-sub').textContent = `${featured.tipo_cozinha || 'Cozinha'} • ${featured.morada_texto || 'Angola'}`;
        const imgEl = document.getElementById('home-promo-img');
        if (imgEl) {
          imgEl.src = window.UI.resolveMediaUrl(featured.imagem_url) || 'https://images.unsplash.com/photo-1504674900247-0877df9cc836?w=480&auto=format&fm=webp&q=75';
        }
        banner.classList.remove('hidden');
      } else if (banner) {
        banner.classList.add('hidden');
      }

      const dealsBox = document.getElementById('home-deals-box');
      const dealsStrip = document.getElementById('home-deals-strip');
      if (dealsBox && dealsStrip && prods.length > 0) {
        dealsStrip.innerHTML = prods.slice(0, 10).map((p) => {
          const img = window.UI.resolveMediaUrl(p.imagem_url) || 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?w=480&auto=format&fm=webp&q=75';
          return `
            <div class="home-deal-card" onclick="window.location.href='/loja/${window.UI.escapeHtml(p.loja_id)}/'">
              <img src="${window.UI.escapeHtml(img)}" alt="${window.UI.escapeHtml(p.nome)}" width="150" height="92" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" />
              <div class="home-deal-body">
                <div class="home-deal-name">${window.UI.escapeHtml(p.nome)}</div>
                <div class="home-deal-price">${window.UI.formatKwanza(p.preco_base || 0)}</div>
                <div class="home-deal-meta">🏪 ${window.UI.escapeHtml(p.loja_nome || 'Restaurante')}</div>
              </div>
            </div>
          `;
        }).join('');
        dealsBox.classList.remove('hidden');
      } else if (dealsBox) {
        dealsBox.classList.add('hidden');
      }
    } catch {}
  }

  document.querySelectorAll('#home-cat-circles .home-cat-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#home-cat-circles .home-cat-item').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      const searchInput = document.getElementById('store-search-input');
      if (searchInput) searchInput.value = btn.dataset.cat || '';
      loadActiveView();
    });
  });

  loadProvinces();
  loadSpotlight();
  loadActiveView();
});
