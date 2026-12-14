/**
 * Construtor da Vitrine (CMS) do Parceiro — 4 Abas + Mapa + Reservas + Mensagens
 */
(() => {
  let state = { vitrine: {}, reservas: [], mensagens: [] };
  let coords = { lat: -8.8368, lng: 13.2343 };
  let map = null;
  let marker = null;

  async function loadCms() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const data = await window.API.get('/api/v1/partner/store/storefront/');
      state = data || {};
      const previewBtn = document.getElementById('btn-cms-preview-store');
      if (previewBtn && state.loja_id) {
        previewBtn.href = `/loja/${state.loja_id}/?preview=parceiro`;
      }
      const v = state.vitrine || {};
      const home = v.identidade_home || {};
      const sobre = v.sobre_nos || {};
      const resCfg = v.config_reservas || {};
      const loc = v.localizacao_contacto || {};

      document.getElementById('cms-nome-loja').value = state.nome_loja || '';
      document.getElementById('cms-slogan').value = home.slogan || '';
      document.getElementById('cms-tagline').value = home.resumo_conceito || home.tagline || '';
      document.getElementById('cms-logo-url').value = home.logo_url || '';
      document.getElementById('cms-banner-url').value = home.hero_imagem_url || home.banner_url || '';
      const vidEl = document.getElementById('cms-video-url');
      if (vidEl) vidEl.value = home.hero_video_url || '';
      const corEl = document.getElementById('cms-cor-destaque');
      if (corEl) corEl.value = home.cor_destaque_hex || '#E11D48';
      document.getElementById('cms-aviso').value = home.aviso_destaque || '';

      const titHistEl = document.getElementById('cms-titulo-historia');
      if (titHistEl) titHistEl.value = sobre.titulo_historia || '';
      document.getElementById('cms-historia').value = sobre.historia_restaurante || sobre.historia || '';
      document.getElementById('cms-origem').value = sobre.origem_pratos || '';
      const filEl = document.getElementById('cms-filosofia');
      if (filEl) filEl.value = sobre.filosofia_equipa || '';
      document.getElementById('cms-chef-nome').value = sobre.chef_nome || '';
      document.getElementById('cms-chef-bio').value = sobre.chef_biografia || '';
      document.getElementById('cms-anos').value = sobre.anos_experiencia || '';
      document.getElementById('cms-diferenciais').value = Array.isArray(sobre.diferenciais)
        ? sobre.diferenciais.join(', ')
        : (sobre.diferenciais || sobre.filosofia_equipa || '');

      document.getElementById('cms-reservas-ativas').checked = home.aceita_reservas !== false && resCfg.aceita_reservas !== false;
      document.getElementById('cms-reservas-capacidade').value = resCfg.capacidade_maxima_pessoas || resCfg.capacidade_maxima || 20;
      document.getElementById('cms-reservas-notas').value = resCfg.politica_reserva || resCfg.instrucoes || '';
      const resHorEl = document.getElementById('cms-reservas-horarios');
      if (resHorEl) {
        resHorEl.value = Array.isArray(resCfg.horarios_disponiveis)
          ? resCfg.horarios_disponiveis.join(', ')
          : '12:30, 19:30, 20:30';
      }

      document.getElementById('cms-morada').value = loc.morada_completa || loc.morada || state.morada_texto || '';
      document.getElementById('cms-contacto').value = loc.telefone_principal || loc.telemovel || loc.contacto || state.contacto || '';
      document.getElementById('cms-whatsapp').value = loc.whatsapp || '';
      document.getElementById('cms-email').value = loc.email_contacto || '';
      const refEl = document.getElementById('cms-referencia');
      if (refEl) refEl.value = loc.ponto_referencia || '';
      const igEl = document.getElementById('cms-instagram');
      if (igEl) igEl.value = loc.instagram || '';
      const fbEl = document.getElementById('cms-facebook');
      if (fbEl) fbEl.value = loc.facebook || '';
      if (loc.latitude && loc.longitude) {
        coords = { lat: Number(loc.latitude), lng: Number(loc.longitude) };
        updateCoordsText();
      }
      initProvinceSelectors(loc.provincia || state.provincia || 'Luanda');

      renderLogoAndBanner();
      renderHomeVideo();
      renderGallery();
      renderReservations();
      renderMessages();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  const ANGOLA_PROVINCIAS = [
    { nome: 'Luanda', zonas: [{ nome: 'Ingombota / Centro', lat: -8.8147, lng: 13.2343 }, { nome: 'Talatona', lat: -8.9182, lng: 13.1848 }, { nome: 'Maianga', lat: -8.8368, lng: 13.2343 }, { nome: 'Viana', lat: -8.9031, lng: 13.3746 }, { nome: 'Kilamba', lat: -8.9994, lng: 13.2683 }, { nome: 'Cacuaco', lat: -8.7783, lng: 13.3719 }] },
    { nome: 'Bengo', zonas: [{ nome: 'Caxito (Dande)', lat: -8.5785, lng: 13.6642 }] },
    { nome: 'Benguela', zonas: [{ nome: 'Benguela Centro', lat: -12.5763, lng: 13.4055 }, { nome: 'Lobito', lat: -12.3644, lng: 13.5360 }] },
    { nome: 'Bié', zonas: [{ nome: 'Cuito', lat: -12.3833, lng: 16.9333 }] },
    { nome: 'Cabinda', zonas: [{ nome: 'Cabinda Cidade', lat: -5.5500, lng: 12.2000 }] },
    { nome: 'Cuando Cubango', zonas: [{ nome: 'Menongue', lat: -14.6585, lng: 17.6910 }] },
    { nome: 'Cuanza Norte', zonas: [{ nome: 'Ndalatando', lat: -9.2978, lng: 14.9116 }] },
    { nome: 'Cuanza Sul', zonas: [{ nome: 'Sumbe', lat: -11.2061, lng: 13.8437 }] },
    { nome: 'Cunene', zonas: [{ nome: 'Ondjiva', lat: -17.0667, lng: 15.7333 }] },
    { nome: 'Huambo', zonas: [{ nome: 'Huambo Centro (Cidade Alta)', lat: -12.7761, lng: 15.7392 }] },
    { nome: 'Huíla', zonas: [{ nome: 'Lubango Centro', lat: -14.9172, lng: 13.4925 }] },
    { nome: 'Lunda Norte', zonas: [{ nome: 'Dundo', lat: -7.3833, lng: 20.8333 }] },
    { nome: 'Lunda Sul', zonas: [{ nome: 'Saurimo', lat: -9.6608, lng: 20.3916 }] },
    { nome: 'Malanje', zonas: [{ nome: 'Malanje Cidade', lat: -9.5402, lng: 16.3410 }] },
    { nome: 'Moxico', zonas: [{ nome: 'Luena', lat: -11.7833, lng: 19.9167 }] },
    { nome: 'Namibe', zonas: [{ nome: 'Moçâmedes', lat: -15.1961, lng: 12.1522 }] },
    { nome: 'Uíge', zonas: [{ nome: 'Uíge Cidade', lat: -7.6087, lng: 15.0613 }] },
    { nome: 'Zaire', zonas: [{ nome: 'Mbanza Kongo', lat: -6.2670, lng: 14.2401 }] },
  ];

  function initProvinceSelectors(savedProvince) {
    const provSel = document.getElementById('cms-province');
    const zoneSel = document.getElementById('cms-zone');
    if (!provSel || !zoneSel) return;

    provSel.innerHTML = ANGOLA_PROVINCIAS.map((p) => `<option value="${p.nome}">${p.nome}</option>`).join('');
    if (savedProvince && ANGOLA_PROVINCIAS.some((p) => p.nome.toLowerCase() === savedProvince.toLowerCase())) {
      const matched = ANGOLA_PROVINCIAS.find((p) => p.nome.toLowerCase() === savedProvince.toLowerCase());
      provSel.value = matched.nome;
    } else {
      provSel.value = 'Luanda';
    }

    const populateZones = (moveMap) => {
      const prov = ANGOLA_PROVINCIAS.find((p) => p.nome === provSel.value) || ANGOLA_PROVINCIAS[0];
      zoneSel.innerHTML = prov.zonas.map((z, idx) => `<option value="${idx}">${z.nome}</option>`).join('');
      if (moveMap && prov.zonas[0]) {
        coords = { lat: prov.zonas[0].lat, lng: prov.zonas[0].lng };
        if (marker && map) {
          marker.setLatLng([coords.lat, coords.lng]);
          map.setView([coords.lat, coords.lng], 14, { animate: true });
        }
        updateCoordsText();
      }
    };

    populateZones(false);

    provSel.onchange = () => populateZones(true);
    zoneSel.onchange = () => {
      const prov = ANGOLA_PROVINCIAS.find((p) => p.nome === provSel.value) || ANGOLA_PROVINCIAS[0];
      const z = prov.zonas[Number(zoneSel.value) || 0];
      if (z) {
        coords = { lat: z.lat, lng: z.lng };
        if (marker && map) {
          marker.setLatLng([coords.lat, coords.lng]);
          map.setView([coords.lat, coords.lng], 15, { animate: true });
        }
        updateCoordsText();
      }
    };

    const gpsBtn = document.getElementById('cms-gps-btn');
    if (gpsBtn) {
      gpsBtn.onclick = () => {
        if (!navigator.geolocation) {
          window.UI.toast('O seu navegador não suporta geolocalização GPS.', 'warning');
          return;
        }
        gpsBtn.disabled = true;
        gpsBtn.textContent = '📡 A localizar...';
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            coords = { lat: Number(pos.coords.latitude.toFixed(6)), lng: Number(pos.coords.longitude.toFixed(6)) };
            if (marker && map) {
              marker.setLatLng([coords.lat, coords.lng]);
              map.setView([coords.lat, coords.lng], 16, { animate: true });
            }
            updateCoordsText();
            gpsBtn.disabled = false;
            gpsBtn.textContent = '🎯 A minha localização';
            window.UI.toast('Localização GPS da loja atualizada!', 'success');
          },
          () => {
            gpsBtn.disabled = false;
            gpsBtn.textContent = '🎯 A minha localização';
            window.UI.toast('Não foi possível obter o GPS. Arraste o pino manualmente no mapa.', 'warning');
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
      };
    }
  }

  function updateCoordsText() {
    const el = document.getElementById('cms-coords-display');
    if (el) el.textContent = `Coordenadas selecionadas: ${coords.lat.toFixed(5)}, ${coords.lng.toFixed(5)}`;
  }

  function ensureMap() {
    if (map) {
      setTimeout(() => map.invalidateSize(), 120);
      return;
    }
    map = window.MapHelper.createMap('cms-map', coords.lat, coords.lng, 15);
    if (!map) return;
    marker = L.marker([coords.lat, coords.lng], {
      draggable: true,
      icon: window.MapHelper.divIcon('🏪', '#EA1D2C', 36),
    }).addTo(map);
    marker.on('dragend', () => {
      const p = marker.getLatLng();
      coords = { lat: p.lat, lng: p.lng };
      updateCoordsText();
    });
    map.on('click', (e) => {
      coords = { lat: e.latlng.lat, lng: e.latlng.lng };
      marker.setLatLng([coords.lat, coords.lng]);
      updateCoordsText();
    });
  }

  function renderReservations() {
    const host = document.getElementById('cms-reservations-list');
    if (!host) return;
    const list = Array.isArray(state.reservas) ? state.reservas : [];
    if (!list.length) {
      host.innerHTML = '<p class="text-xs text-muted">Nenhuma reserva recebida até ao momento.</p>';
      return;
    }
    host.innerHTML = list.map((r) => {
      const estado = String(r.estado || 'PENDENTE').toUpperCase();
      const badgeCls = estado === 'CONFIRMADA' ? 'badge-success' : (estado === 'RECUSADA' ? 'badge-danger' : 'badge-neutral');
      const clienteNome = r.nome_cliente || r.cliente_nome || 'Cliente';
      const dataFmt = r.data_reserva ? `${r.data_reserva} ${r.horario || ''}`.trim() : (r.data_hora || '');
      const pessoas = r.numero_pessoas || r.pessoas || 2;
      return `
        <div class="card" style="padding:12px;">
          <div class="flex justify-between items-center gap-2">
            <strong class="text-sm">${window.UI.escapeHtml(clienteNome)}</strong>
            <span class="badge ${badgeCls}">${window.UI.escapeHtml(estado)}</span>
          </div>
          <div class="text-xs text-muted mt-1">
            ${window.UI.escapeHtml(dataFmt)} • ${pessoas} pessoas${r.zona_preferida ? ' • ' + window.UI.escapeHtml(r.zona_preferida) : ''}
          </div>
          ${r.telefone_cliente ? `<div class="text-xs text-muted">📞 ${window.UI.escapeHtml(r.telefone_cliente)}</div>` : ''}
          ${r.notas_especiais ? `<div class="text-xs text-warning mt-1">Obs: ${window.UI.escapeHtml(r.notas_especiais)}</div>` : ''}
          <div class="flex gap-2 mt-2">
            <button type="button" class="btn btn-success btn-sm" data-res-id="${window.UI.escapeHtml(r.id)}" data-res-st="CONFIRMADA">Confirmar</button>
            <button type="button" class="btn btn-danger btn-sm" data-res-id="${window.UI.escapeHtml(r.id)}" data-res-st="RECUSADA">Recusar</button>
          </div>
        </div>
      `;
    }).join('');

    host.querySelectorAll('[data-res-id]').forEach((b) => {
      b.onclick = async () => {
        try {
          await window.API.patch('/api/v1/partner/store/storefront/', {
            acao: 'atualizar_reserva',
            reserva_id: b.getAttribute('data-res-id'),
            estado: b.getAttribute('data-res-st'),
          });
          window.UI.toast('Reserva atualizada!', 'success');
          loadCms();
        } catch (err) { window.UI.toast(err.message, 'error'); }
      };
    });
  }

  function renderMessages() {
    const host = document.getElementById('cms-messages-list');
    if (!host) return;
    const list = Array.isArray(state.mensagens) ? state.mensagens : [];
    if (!list.length) {
      host.innerHTML = '<p class="text-xs text-muted">Sem mensagens de clientes.</p>';
      return;
    }
    host.innerHTML = list.map((m) => {
      const sender = m.nome || m.cliente_nome || 'Cliente';
      return `
        <div class="card" style="padding:12px;">
          <div class="flex justify-between items-center gap-2">
            <div class="font-bold text-sm">${window.UI.escapeHtml(sender)}</div>
            <span class="badge ${m.lida ? 'badge-success' : 'badge-warning'}">${m.lida ? 'Lida' : 'Nova'}</span>
          </div>
          ${m.assunto ? `<div class="text-xs font-bold mt-1">${window.UI.escapeHtml(m.assunto)}</div>` : ''}
          ${m.contacto ? `<div class="text-xs text-muted">Contacto: ${window.UI.escapeHtml(m.contacto)}</div>` : ''}
          <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(m.mensagem || '')}</div>
          ${m.resposta_parceiro
            ? `<div class="text-xs text-success mt-2"><strong>Sua resposta:</strong> ${window.UI.escapeHtml(m.resposta_parceiro)}</div>`
            : `<div class="flex gap-2 mt-2">
                 <input type="text" class="form-control" data-reply-input="${window.UI.escapeHtml(m.id)}" placeholder="Responder..." />
                 <button type="button" class="btn btn-primary btn-sm" data-reply-btn="${window.UI.escapeHtml(m.id)}">Enviar</button>
               </div>`}
        </div>
      `;
    }).join('');

    host.querySelectorAll('[data-reply-btn]').forEach((b) => {
      b.onclick = async () => {
        const id = b.getAttribute('data-reply-btn');
        const txt = host.querySelector(`[data-reply-input="${id}"]`)?.value.trim();
        if (!txt) return;
        try {
          await window.API.patch('/api/v1/partner/store/storefront/', {
            acao: 'responder_mensagem',
            mensagem_id: id,
            resposta_parceiro: txt,
          });
          window.UI.toast('Resposta enviada!', 'success');
          loadCms();
        } catch (err) { window.UI.toast(err.message, 'error'); }
      };
    });
  }

  function renderImagePreviewCard(hostId, urlInputId, stateField, label, fileInputId) {
    const host = document.getElementById(hostId);
    const urlInp = document.getElementById(urlInputId);
    if (!host) return;
    const imgUrl = (urlInp?.value || state.vitrine?.identidade_home?.[stateField] || '').trim();
    if (!imgUrl) {
      host.innerHTML = `<div class="text-xs text-muted">Nenhum ${label.toLowerCase()} carregado.</div>`;
      return;
    }
    const resolved = window.UI.resolveMediaUrl(imgUrl);
    host.innerHTML = `
      <div class="card" style="padding:8px;">
        <img src="${window.UI.escapeHtml(resolved)}" alt="${window.UI.escapeHtml(label)}" width="240" height="120" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:100%;height:120px;object-fit:cover;border-radius:8px;background:#f8fafc;" />
        <div class="flex justify-between items-center mt-2 gap-1">
          <span class="text-xs text-muted">${window.UI.escapeHtml(label)} ativo</span>
          <button type="button" class="btn btn-danger btn-sm" data-del-img="${hostId}">✕ Remover</button>
        </div>
      </div>
    `;
    host.querySelector(`[data-del-img="${hostId}"]`)?.addEventListener('click', async () => {
      if (urlInp) urlInp.value = '';
      if (state.vitrine?.identidade_home) {
        state.vitrine.identidade_home[stateField] = '';
        if (stateField === 'hero_imagem_url') state.vitrine.identidade_home.banner_url = '';
      }
      const fInp = document.getElementById(fileInputId);
      if (fInp) fInp.value = '';
      await saveAllCms();
      renderLogoAndBanner();
    });
  }

  function renderLogoAndBanner() {
    renderImagePreviewCard('cms-logo-preview', 'cms-logo-url', 'logo_url', 'Logótipo', 'cms-logo-file');
    renderImagePreviewCard('cms-banner-preview', 'cms-banner-url', 'hero_imagem_url', 'Banner de Capa', 'cms-banner-file');
  }

  function renderHomeVideo() {
    const host = document.getElementById('cms-home-video-preview');
    const urlInp = document.getElementById('cms-video-url');
    if (!host) return;
    const videoUrl = (urlInp?.value || state.vitrine?.identidade_home?.hero_video_url || '').trim();
    if (!videoUrl) {
      host.innerHTML = '<div class="text-xs text-muted">Nenhum vídeo de destaque carregado.</div>';
      return;
    }
    const resolved = window.UI.resolveMediaUrl(videoUrl);
    host.innerHTML = `
      <div class="card" style="padding:8px;">
        <video controls style="width:100%;max-height:180px;border-radius:8px;background:#000;">
          <source src="${window.UI.escapeHtml(resolved)}" />
        </video>
        <div class="flex justify-between items-center mt-2 gap-1">
          <span class="text-xs text-muted">Vídeo de destaque ativo</span>
          <button type="button" id="btn-del-home-video" class="btn btn-danger btn-sm">✕ Remover Vídeo</button>
        </div>
      </div>
    `;
    document.getElementById('btn-del-home-video')?.addEventListener('click', async () => {
      if (urlInp) urlInp.value = '';
      if (state.vitrine?.identidade_home) state.vitrine.identidade_home.hero_video_url = '';
      const statusEl = document.getElementById('cms-video-status');
      if (statusEl) statusEl.textContent = '⏳ A remover vídeo do servidor e Cloudflare...';
      await saveAllCms();
      if (statusEl) statusEl.textContent = '✓ Vídeo removido definitivamente.';
      renderHomeVideo();
    });
  }

  function renderGallery() {
    const host = document.getElementById('cms-galeria-list');
    if (!host) return;
    const galeria = state.vitrine?.sobre_nos?.galeria_midia || [];
    if (!galeria.length) {
      host.innerHTML = '<div class="text-xs text-muted">Sem itens na galeria ainda.</div>';
      return;
    }
    host.innerHTML = galeria.map((g, idx) => `
      <div class="card" style="padding:8px;">
        ${g.tipo === 'video'
          ? `<video controls style="width:100%;height:120px;border-radius:8px;background:#000;"><source src="${window.UI.escapeHtml(window.UI.resolveMediaUrl(g.url))}" /></video>`
          : `<img src="${window.UI.escapeHtml(window.UI.resolveMediaUrl(g.url))}" alt="${window.UI.escapeHtml(g.legenda || 'Mídia da galeria')}" width="240" height="120" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:100%;height:120px;object-fit:cover;border-radius:8px;" />`}
        <div class="flex justify-between items-center mt-2 gap-1">
          <span class="text-xs text-muted" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${window.UI.escapeHtml(g.legenda || 'Mídia')}</span>
          <button type="button" class="btn btn-danger btn-sm" data-del-gal="${idx}">✕</button>
        </div>
      </div>
    `).join('');
    host.querySelectorAll('[data-del-gal]').forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.getAttribute('data-del-gal'));
        const nextGal = galeria.filter((_, i) => i !== idx);
        state.vitrine = state.vitrine || {};
        state.vitrine.sobre_nos = state.vitrine.sobre_nos || {};
        state.vitrine.sobre_nos.galeria_midia = nextGal;
        renderLogoAndBanner();
      renderHomeVideo();
      renderGallery();
        await saveAllCms();
      };
    });
  }

  async function saveAllCms() {
    const prev = state.vitrine || {};
    const bannerUrl = document.getElementById('cms-banner-url').value.trim();
    const videoUrl = document.getElementById('cms-video-url')?.value.trim() || '';
    const corHex = document.getElementById('cms-cor-destaque')?.value || '#E11D48';
    const aceitaRes = document.getElementById('cms-reservas-ativas').checked;
    const historiaVal = document.getElementById('cms-historia').value.trim();
    const diffsRaw = document.getElementById('cms-diferenciais').value;
    const horariosRaw = document.getElementById('cms-reservas-horarios')?.value || '12:30, 19:30, 20:30';
    const horariosLista = horariosRaw.split(',').map((h) => h.trim()).filter(Boolean);

    const vitrine = {
      ...prev,
      identidade_home: {
        ...(prev.identidade_home || {}),
        slogan: document.getElementById('cms-slogan').value.trim(),
        resumo_conceito: document.getElementById('cms-tagline').value.trim(),
        tagline: document.getElementById('cms-tagline').value.trim(),
        logo_url: document.getElementById('cms-logo-url').value.trim(),
        hero_imagem_url: bannerUrl,
        banner_url: bannerUrl,
        hero_video_url: videoUrl,
        cor_destaque_hex: corHex,
        aviso_destaque: document.getElementById('cms-aviso').value.trim(),
        aceita_reservas: aceitaRes,
      },
      sobre_nos: {
        ...(prev.sobre_nos || {}),
        titulo_historia: document.getElementById('cms-titulo-historia')?.value.trim() || '',
        historia_restaurante: historiaVal,
        historia: historiaVal,
        origem_pratos: document.getElementById('cms-origem').value.trim(),
        filosofia_equipa: document.getElementById('cms-filosofia')?.value.trim() || diffsRaw.trim(),
        chef_nome: document.getElementById('cms-chef-nome').value.trim(),
        chef_biografia: document.getElementById('cms-chef-bio').value.trim(),
        anos_experiencia: document.getElementById('cms-anos').value.trim(),
        diferenciais: diffsRaw.split(',').map((s) => s.trim()).filter(Boolean),
      },
      config_reservas: {
        ...(prev.config_reservas || {}),
        aceita_reservas: aceitaRes,
        capacidade_maxima_pessoas: Number(document.getElementById('cms-reservas-capacidade').value || 20),
        capacidade_maxima: Number(document.getElementById('cms-reservas-capacidade').value || 20),
        politica_reserva: document.getElementById('cms-reservas-notas').value.trim(),
        instrucoes: document.getElementById('cms-reservas-notas').value.trim(),
        horarios_disponiveis: horariosLista.length ? horariosLista : ['12:30', '19:30', '20:30'],
      },
      localizacao_contacto: {
        ...(prev.localizacao_contacto || {}),
        provincia: document.getElementById('cms-province')?.value || 'Luanda',
        municipio: document.getElementById('cms-zone')?.selectedOptions?.[0]?.textContent || '',
        morada_completa: document.getElementById('cms-morada').value.trim(),
        morada: document.getElementById('cms-morada').value.trim(),
        telefone_principal: document.getElementById('cms-contacto').value.trim(),
        telemovel: document.getElementById('cms-contacto').value.trim(),
        whatsapp: document.getElementById('cms-whatsapp').value.trim(),
        email_contacto: document.getElementById('cms-email').value.trim(),
        ponto_referencia: document.getElementById('cms-referencia')?.value.trim() || '',
        instagram: document.getElementById('cms-instagram')?.value.trim() || '',
        facebook: document.getElementById('cms-facebook')?.value.trim() || '',
        latitude: coords.lat,
        longitude: coords.lng,
      },
    };
    try {
      const updated = await window.API.put('/api/v1/partner/store/storefront/', {
        nome_loja: document.getElementById('cms-nome-loja').value.trim(),
        vitrine,
      });
      if (updated) state = updated;
      window.UI.toast('Vitrine CMS guardada com sucesso!', 'success');
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  async function handleFileUpload(fileInputId, urlInputId, destino = 'banner', statusId = null) {
    const f = document.getElementById(fileInputId)?.files?.[0];
    if (!f) return;
    const statusEl = statusId ? document.getElementById(statusId) : null;
    if (statusEl) statusEl.textContent = '⏳ A enviar ficheiro...';
    try {
      let uploadedUrl = '';
      const isVideo = f.type.startsWith('video/') || /\.(mp4|webm|mov)$/i.test(f.name || '');

      // Para vídeos, tenta primeiro upload direto via Presigned URL (Cloudflare R2)
      if (isVideo) {
        try {
          const pre = await window.API.post('/api/v1/storage/presigned-url/', {
            filename: f.name || 'video.mp4',
            content_type: f.type || 'video/mp4',
            size_bytes: f.size,
            pasta: destino === 'galeria' ? 'restaurantes/galeria' : 'restaurantes/videos',
          });
          if (pre?.presigned_url && pre?.public_url) {
            const putRes = await fetch(pre.presigned_url, {
              method: 'PUT',
              headers: { 'Content-Type': pre.content_type || f.type || 'video/mp4' },
              body: f,
            });
            if (putRes.ok) {
              uploadedUrl = pre.public_url;
            }
          }
        } catch {
          // R2 não configurado ou CORS indisponível -> fallback para upload padrão Django
        }
      }

      if (!uploadedUrl) {
        const processed = f.type.startsWith('image/') ? await window.API.compressImageFile(f) : f;
        const fd = new FormData();
        fd.append('arquivo', processed);
        fd.append('destino', destino);
        const res = await window.API.post('/api/v1/partner/store/upload/', fd, {
          isMultipart: true,
          timeoutMs: 120000,
        });
        uploadedUrl = res.url || '';
      }

      if (urlInputId) {
        const inp = document.getElementById(urlInputId);
        if (inp) inp.value = uploadedUrl;
      }
      if (statusEl) statusEl.innerHTML = `<span class="text-success font-bold">✓ Vídeo carregado com sucesso!</span>`;
      window.UI.toast(destino === 'galeria' ? 'Item adicionado à galeria!' : 'Mídia enviada e guardada!', 'success');
      if (destino === 'galeria') {
        await loadCms();
      } else {
        await saveAllCms();
        if (urlInputId === 'cms-video-url') {
          const fInp = document.getElementById('cms-video-file');
          if (fInp) fInp.value = '';
          renderHomeVideo();
        } else if (urlInputId === 'cms-logo-url' || urlInputId === 'cms-banner-url') {
          const fInp = document.getElementById(fileInputId);
          if (fInp) fInp.value = '';
          renderLogoAndBanner();
        }
      }
    } catch (err) {
      if (statusEl) statusEl.textContent = `Erro: ${err.message}`;
      window.UI.toast(err.message, 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadCms();
    document.querySelectorAll('[data-cms-tab]').forEach((btn) => {
      btn.onclick = () => {
        const tab = btn.getAttribute('data-cms-tab');
        document.querySelectorAll('[data-cms-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        ['identidade', 'sobre', 'reservas', 'localizacao'].forEach((name) => {
          document.getElementById(`cms-pane-${name}`)?.classList.toggle('hidden', name !== tab);
        });
        if (tab === 'localizacao') ensureMap();
      };
    });
    document.getElementById('cms-logo-file').onchange = () => handleFileUpload('cms-logo-file', 'cms-logo-url', 'logo');
    document.getElementById('cms-banner-file').onchange = () => handleFileUpload('cms-banner-file', 'cms-banner-url', 'banner');
    document.getElementById('cms-video-file')?.addEventListener('change', () => handleFileUpload('cms-video-file', 'cms-video-url', 'banner', 'cms-video-status'));
    document.getElementById('cms-galeria-file')?.addEventListener('change', () => handleFileUpload('cms-galeria-file', null, 'galeria'));
    document.getElementById('btn-cms-save-all').onclick = saveAllCms;
  });
})();
