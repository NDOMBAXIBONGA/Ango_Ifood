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
        previewBtn.href = `/loja/${state.loja_id}/`;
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
      document.getElementById('cms-aviso').value = home.aviso_destaque || '';

      document.getElementById('cms-historia').value = sobre.historia_restaurante || sobre.historia || '';
      document.getElementById('cms-origem').value = sobre.origem_pratos || '';
      document.getElementById('cms-chef-nome').value = sobre.chef_nome || '';
      document.getElementById('cms-chef-bio').value = sobre.chef_biografia || '';
      document.getElementById('cms-anos').value = sobre.anos_experiencia || '';
      document.getElementById('cms-diferenciais').value = Array.isArray(sobre.diferenciais)
        ? sobre.diferenciais.join(', ')
        : (sobre.diferenciais || sobre.filosofia_equipa || '');

      document.getElementById('cms-reservas-ativas').checked = home.aceita_reservas !== false && resCfg.aceita_reservas !== false;
      document.getElementById('cms-reservas-capacidade').value = resCfg.capacidade_maxima_pessoas || resCfg.capacidade_maxima || 20;
      document.getElementById('cms-reservas-notas').value = resCfg.politica_reserva || resCfg.instrucoes || '';

      document.getElementById('cms-morada').value = loc.morada_completa || loc.morada || state.morada_texto || '';
      document.getElementById('cms-contacto').value = loc.telefone_principal || loc.telemovel || loc.contacto || state.contacto || '';
      document.getElementById('cms-whatsapp').value = loc.whatsapp || '';
      document.getElementById('cms-email').value = loc.email_contacto || '';
      if (loc.latitude && loc.longitude) {
        coords = { lat: Number(loc.latitude), lng: Number(loc.longitude) };
        updateCoordsText();
      }

      renderReservations();
      renderMessages();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function updateCoordsText() {
    const el = document.getElementById('cms-coords-display');
    if (el) el.textContent = `Lat: ${coords.lat.toFixed(5)} | Lng: ${coords.lng.toFixed(5)}`;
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

  async function saveAllCms() {
    const prev = state.vitrine || {};
    const bannerUrl = document.getElementById('cms-banner-url').value.trim();
    const aceitaRes = document.getElementById('cms-reservas-ativas').checked;
    const historiaVal = document.getElementById('cms-historia').value.trim();
    const diffsRaw = document.getElementById('cms-diferenciais').value;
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
        aviso_destaque: document.getElementById('cms-aviso').value.trim(),
        aceita_reservas: aceitaRes,
      },
      sobre_nos: {
        ...(prev.sobre_nos || {}),
        historia_restaurante: historiaVal,
        historia: historiaVal,
        origem_pratos: document.getElementById('cms-origem').value.trim(),
        chef_nome: document.getElementById('cms-chef-nome').value.trim(),
        chef_biografia: document.getElementById('cms-chef-bio').value.trim(),
        anos_experiencia: document.getElementById('cms-anos').value.trim(),
        filosofia_equipa: diffsRaw.trim(),
        diferenciais: diffsRaw.split(',').map((s) => s.trim()).filter(Boolean),
      },
      config_reservas: {
        ...(prev.config_reservas || {}),
        aceita_reservas: aceitaRes,
        capacidade_maxima_pessoas: Number(document.getElementById('cms-reservas-capacidade').value || 20),
        capacidade_maxima: Number(document.getElementById('cms-reservas-capacidade').value || 20),
        politica_reserva: document.getElementById('cms-reservas-notas').value.trim(),
        instrucoes: document.getElementById('cms-reservas-notas').value.trim(),
      },
      localizacao_contacto: {
        ...(prev.localizacao_contacto || {}),
        morada_completa: document.getElementById('cms-morada').value.trim(),
        morada: document.getElementById('cms-morada').value.trim(),
        telefone_principal: document.getElementById('cms-contacto').value.trim(),
        telemovel: document.getElementById('cms-contacto').value.trim(),
        whatsapp: document.getElementById('cms-whatsapp').value.trim(),
        email_contacto: document.getElementById('cms-email').value.trim(),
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

  async function handleFileUpload(fileInputId, urlInputId, destino = 'banner') {
    const f = document.getElementById(fileInputId)?.files?.[0];
    if (!f) return;
    try {
      const compressed = await window.API.compressImageFile(f);
      const fd = new FormData();
      fd.append('arquivo', compressed);
      fd.append('destino', destino);
      const res = await window.API.post('/api/v1/partner/store/upload/', fd, { isMultipart: true });
      document.getElementById(urlInputId).value = res.url || '';
      window.UI.toast('Imagem enviada!', 'success');
    } catch (err) {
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
    document.getElementById('btn-cms-save-all').onclick = saveAllCms;
  });
})();
