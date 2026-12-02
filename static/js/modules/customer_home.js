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
  let activeFilter = 'all';
  let activeCuisine = '';
  let activeProvince = '';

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
        loadStores();
      },
      () => {
        window.UI.toast('Não foi possível obter o GPS. A usar localização padrão.', 'warning');
      },
      { enableHighAccuracy: true, timeout: 7000 }
    );
  }

  async function loadStores() {
    const q = (document.getElementById('store-search-input')?.value || '').trim();
    const params = new URLSearchParams({
      lat: String(coords.lat),
      lng: String(coords.lng),
      show_closed: activeFilter === 'open' ? 'false' : 'true',
      page_size: '40',
    });
    if (q) params.set('q', q);
    if (activeCuisine) params.set('tipo_cozinha', activeCuisine);
    if (activeProvince) params.set('provincia', activeProvince);
    if (activeFilter === 'free') params.set('entrega_gratis', 'true');
    if (activeFilter === 'top') params.set('avaliacao_min', '4.5');

    try {
      const res = await window.API.get(`/api/v1/catalog/stores/?${params.toString()}`, { skipAuth: true });
      const stores = Array.isArray(res) ? res : (res?.results || []);
      renderStores(stores);
    } catch (err) {
      grid.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar lojas', err.message);
    }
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
      const imgUrl = window.UI.resolveMediaUrl(s.imagem_url) || 'https://images.unsplash.com/photo-1504674900247-0877df9cc836?w=800';

      return `
        <article class="card store-card" onclick="window.location.href='/loja/${window.UI.escapeHtml(s.id)}/'">
          <div class="store-card-cover">
            <img src="${window.UI.escapeHtml(imgUrl)}" alt="${window.UI.escapeHtml(s.nome)}" loading="lazy" />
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
  document.getElementById('store-search-input')?.addEventListener('input', window.UI.debounce(loadStores, 350));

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
    loadStores();
  });

  document.querySelectorAll('#filter-chips-row .chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('#filter-chips-row .chip').forEach((c) => c.classList.remove('active'));
      chip.classList.add('active');
      activeFilter = chip.dataset.filter || 'all';
      activeCuisine = chip.dataset.cuisine || '';
      loadStores();
    });
  });

  loadProvinces();
  loadStores();
});
