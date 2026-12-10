/**
 * Execução de Entregas do Estafeta: Multi-Corridas + Mapa OSRM + Checklist RN-093 + PIN RN-095 + Ausência RN-097
 */
(() => {
  let activeData = null;
  let selectedEntregaId = window.UI.getQueryParam('entrega_id') || '';
  let map = null;
  let markersLayer = null;
  let routeLayer = null;
  let markerStore = null;
  let markerClient = null;
  let markerMe = null;
  let lastRouteKey = '';
  let waitSecsLeft = 420;
  let waitTimer = null;
  let pollTimer = null;

  async function loadActiveDeliveries() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const qs = selectedEntregaId ? `?entrega_id=${encodeURIComponent(selectedEntregaId)}` : '';
      const data = await window.API.get(`/api/v1/logistics/trips/active/${qs}`);
      activeData = data;
      renderWorkspace();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function renderWorkspace() {
    const emptyEl = document.getElementById('active-delivery-empty');
    const wsEl = document.getElementById('active-delivery-workspace');
    const switcher = document.getElementById('multi-trip-switcher');
    const sosBtn = document.getElementById('btn-sos-incident');

    if (!activeData || !activeData.has_active_trip) {
      emptyEl?.classList.remove('hidden');
      wsEl?.classList.add('hidden');
      sosBtn?.classList.add('hidden');
      if (switcher) switcher.innerHTML = '';
      window.CourierGPS.attachOrderIds([]);
      return;
    }

    emptyEl?.classList.add('hidden');
    wsEl?.classList.remove('hidden');
    sosBtn?.classList.remove('hidden');

    selectedEntregaId = activeData.entrega_id;
    const trips = Array.isArray(activeData.active_trips) ? activeData.active_trips : [];

    if (switcher && trips.length > 0) {
      switcher.innerHTML = trips.map((t) => {
        const isCurrent = String(t.entrega_id) === String(selectedEntregaId);
        const storeTitle = t.loja?.nome || t.loja_nome || 'Loja';
        return `<button type="button" class="chip ${isCurrent ? 'active' : ''}" data-switch-entrega="${window.UI.escapeHtml(t.entrega_id)}">
          #${window.UI.escapeHtml(t.numero_exibicao || String(t.pedido_id).slice(0, 6))} • ${window.UI.escapeHtml(storeTitle)}
        </button>`;
      }).join('');
      switcher.querySelectorAll('[data-switch-entrega]').forEach((b) => {
        b.onclick = () => {
          selectedEntregaId = b.getAttribute('data-switch-entrega');
          loadActiveDeliveries();
        };
      });
    }

    const stage = activeData.etapa_atual || 'aCaminhoLoja';
    const stageLabels = {
      aCaminhoLoja: '1/4 • A Caminho da Loja',
      naLoja: '2/4 • Na Loja (Conferência RN-093)',
      aCaminhoCliente: '3/4 • Em Trânsito para o Cliente',
      noCliente: '4/4 • No Cliente (Validar PIN RN-095)',
      concluido: 'Entrega Concluída',
    };
    document.getElementById('act-order-code').textContent = `#${activeData.numero_exibicao || String(activeData.pedido_id).slice(0, 8)}`;
    document.getElementById('act-stage-label').textContent = stageLabels[stage] || stage;

    const tempos = activeData.tempos || {};
    document.getElementById('act-eta-badge').textContent = `${tempos.distancia_km ?? '—'} km • ~${tempos.eta_minutos ?? '—'} min`;

    const loja = activeData.loja || {};
    const cli = activeData.cliente || {};

    document.getElementById('act-store-name').textContent = loja.nome || 'Restaurante Parceiro';
    document.getElementById('act-store-cuisine').textContent = loja.tipo_cozinha || '';
    document.getElementById('act-store-addr').textContent = loja.morada || 'Luanda, Angola';
    const storeTel = document.getElementById('act-store-tel-btn');
    if (storeTel) storeTel.href = loja.telemovel ? `tel:${loja.telemovel}` : '#';

    document.getElementById('act-client-name').textContent = cli.nome || 'Cliente';
    document.getElementById('act-client-addr').textContent = cli.morada || 'Luanda, Angola';
    const extras = [cli.andar_porta, cli.referencia, cli.instrucoes_estafeta || cli.instrucoes].filter(Boolean).join(' • ');
    document.getElementById('act-client-extra').textContent = extras || 'Sem notas adicionais.';
    const cliTel = document.getElementById('act-client-tel-btn');
    if (cliTel) cliTel.href = cli.telemovel ? `tel:${cli.telemovel}` : '#';

    // Navegação externa gratuita (Google Maps + Waze Universal Links)
    const isGoingToStore = (stage === 'aCaminhoLoja' || stage === 'naLoja');
    const rawLat = isGoingToStore ? loja.latitude : cli.latitude;
    const rawLng = isGoingToStore ? loja.longitude : cli.longitude;
    const hasCoords = rawLat !== null && rawLat !== undefined && rawLng !== null && rawLng !== undefined
      && Number.isFinite(Number(rawLat)) && Number.isFinite(Number(rawLng));

    const navWrap = document.getElementById('courier-gps-nav-buttons');
    const gmapsBtn = document.getElementById('btn-nav-gmaps');
    const wazeBtn = document.getElementById('btn-nav-waze');
    if (navWrap && gmapsBtn && wazeBtn) {
      if (hasCoords) {
        const destLat = Number(rawLat).toFixed(6);
        const destLng = Number(rawLng).toFixed(6);
        gmapsBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${destLat},${destLng}&travelmode=driving`;
        wazeBtn.href = `https://waze.com/ul?ll=${destLat},${destLng}&navigate=yes`;
        navWrap.classList.remove('hidden');
      } else {
        navWrap.classList.add('hidden');
      }
    }

    // Itens & Financeiro
    const itens = Array.isArray(activeData.itens) ? activeData.itens : [];
    document.getElementById('act-items-list').innerHTML = itens.map((it) => {
      const opcoes = Array.isArray(it.opcoes_personalizadas) && it.opcoes_personalizadas.length
        ? `<div class="text-xs text-muted">Opções: ${it.opcoes_personalizadas.map((op) => window.UI.escapeHtml(op)).join(', ')}</div>`
        : '';
      const nota = it.notas
        ? `<div class="text-xs text-warning">Nota: ${window.UI.escapeHtml(it.notas)}</div>`
        : '';
      return `
        <div class="pb-1" style="border-bottom:1px solid var(--border);">
          <div class="flex justify-between text-sm">
            <span><strong>${it.quantidade || 1}x</strong> ${window.UI.escapeHtml(it.nome || it.nome_item)}</span>
            <span class="text-muted">${window.UI.formatKwanza(it.subtotal_centimos || 0)}</span>
          </div>
          ${opcoes}
          ${nota}
        </div>
      `;
    }).join('') || '<span class="text-xs text-muted">Lista indisponível</span>';

    const fin = activeData.financeiro || {};
    const ganhoEstafeta = fin.ganho_total_centimos ?? fin.remuneracao_estafeta_centimos ?? 0;
    const bonusEspera = Number(fin.bonus_espera_centimos || 0);
    document.getElementById('act-finance-summary').innerHTML = `
      <div class="flex justify-between"><span>Método de Pagamento:</span><strong>${window.UI.escapeHtml(fin.metodo_pagamento_display || fin.metodo_pagamento || '—')}</strong></div>
      <div class="flex justify-between"><span>Total do Pedido:</span><strong>${window.UI.formatKwanza(fin.total_pedido_centimos || 0)}</strong></div>
      <div class="flex justify-between"><span>Sua Remuneração:</span><strong class="text-primary">${window.UI.formatKwanza(ganhoEstafeta)}</strong></div>
      <div class="flex justify-between"><span>Gorjeta (100% sua):</span><strong>${window.UI.formatKwanza(fin.gorjeta_centimos || 0)}</strong></div>
      ${bonusEspera > 0 ? `<div class="flex justify-between"><span>Bónus Espera (RN-089):</span><strong class="text-success">${window.UI.formatKwanza(bonusEspera)}</strong></div>` : ''}
    `;

    // Temporizador RN-096 no cliente
    const timerBox = document.getElementById('act-wait-timer-box');
    clearInterval(waitTimer);
    if (stage === 'noCliente') {
      timerBox?.classList.remove('hidden');
      waitSecsLeft = Number(tempos.segundos_restantes_tolerancia_cliente ?? 420);
      updateWaitCountdown();
      waitTimer = setInterval(() => {
        waitSecsLeft = Math.max(0, waitSecsLeft - 1);
        updateWaitCountdown();
      }, 1000);
    } else {
      timerBox?.classList.add('hidden');
    }

    renderStageButtons(stage);
    renderMap(loja, cli);

    // Conecta WebSocket de telemetria GPS em modo resiliente (nunca bloqueia a renderização)
    try {
      const orderIds = trips.length > 0
        ? trips.map((t) => t.pedido_id).filter(Boolean)
        : (activeData.pedido_id ? [activeData.pedido_id] : []);
      if (window.CourierGPS && typeof window.CourierGPS.attachOrderIds === 'function') {
        window.CourierGPS.attachOrderIds(orderIds);
      }
    } catch (_) {}
  }

  function updateWaitCountdown() {
    const el = document.getElementById('act-wait-countdown');
    if (!el) return;
    const m = Math.floor(waitSecsLeft / 60);
    const s = waitSecsLeft % 60;
    el.textContent = `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function renderStageButtons(stage) {
    const host = document.getElementById('act-stage-actions');
    if (!host) return;
    if (stage === 'aCaminhoLoja') {
      host.innerHTML = `<button type="button" id="btn-stage-arrive-store" class="btn btn-primary btn-lg flex-1">🏪 Cheguei à Loja</button>`;
      const btn = document.getElementById('btn-stage-arrive-store');
      btn.onclick = async () => {
        btn.disabled = true;
        btn.textContent = 'A registar chegada...';
        try {
          await callTripAction('arrive-store', 'Chegada à loja registada!');
        } finally {
          btn.disabled = false;
        }
      };
    } else if (stage === 'naLoja') {
      host.innerHTML = `<button type="button" id="btn-stage-pickup" class="btn btn-primary btn-lg flex-1">📦 Conferir Itens &amp; Recolher (RN-093)</button>`;
      document.getElementById('btn-stage-pickup').onclick = openPickupChecklistModal;
    } else if (stage === 'aCaminhoCliente') {
      host.innerHTML = `<button type="button" id="btn-stage-arrive-client" class="btn btn-primary btn-lg flex-1">📍 Cheguei ao Cliente (Iniciar 7 min)</button>`;
      const btn = document.getElementById('btn-stage-arrive-client');
      btn.onclick = async () => {
        btn.disabled = true;
        btn.textContent = 'A registar chegada...';
        try {
          await arriveAtClient();
        } finally {
          btn.disabled = false;
        }
      };
    } else if (stage === 'noCliente') {
      host.innerHTML = `
        <button type="button" id="btn-stage-verify-pin" class="btn btn-primary btn-lg flex-1">🔐 Introduzir PIN de Entrega (RN-095)</button>
        <button type="button" id="btn-stage-report-absence" class="btn btn-secondary btn-lg">🚫 Reportar Ausência (RN-097)</button>
      `;
      document.getElementById('btn-stage-verify-pin').onclick = openPinModal;
      document.getElementById('btn-stage-report-absence').onclick = openAbsenceModal;
    } else {
      host.innerHTML = `<a href="/estafeta/radar/" class="btn btn-success btn-lg flex-1">✓ Entrega Concluída — Voltar ao Radar</a>`;
    }
  }

  async function callTripAction(action, successMsg) {
    try {
      await window.API.post(`/api/v1/logistics/trips/${activeData.entrega_id}/${action}/`, {});
      window.UI.toast(successMsg, 'success');
      loadActiveDeliveries();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function openPickupChecklistModal() {
    window.UI.openModal({
      title: 'Conferência Física na Loja (RN-093)',
      bodyHtml: `
        <p class="text-sm text-muted" style="margin-top:0;">Confirme os requisitos obrigatórios antes de sair com o pedido:</p>
        <div class="flex-col gap-2 mb-4">
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" class="rn093-cb" style="width:18px;height:18px;" /> Conferi todos os artigos do pedido com o talão</label>
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" class="rn093-cb" style="width:18px;height:18px;" /> Embalagem selada / lacre de segurança intacto</label>
          <label class="flex items-center gap-2 text-sm"><input type="checkbox" class="rn093-cb" style="width:18px;height:18px;" /> Bebidas, molhos e talheres acondicionados</label>
        </div>
        <button type="button" id="btn-confirm-pickup" class="btn btn-primary btn-lg w-full">✓ Iniciar Rota para o Cliente</button>
      `,
      onMount: (root) => {
        document.getElementById('btn-confirm-pickup').onclick = async () => {
          const allChecked = Array.from(root.querySelectorAll('.rn093-cb')).every((c) => c.checked);
          if (!allChecked) {
            window.UI.toast('Marque todos os itens de conferência (RN-093).', 'warning');
            return;
          }
          window.UI.closeModal();
          await callTripAction('pickup', 'Recolha confirmada! Boa viagem.');
        };
      },
    });
  }

  async function arriveAtClient() {
    const pos = window.CourierGPS.getPosition();
    try {
      await window.API.post('/api/v1/logistics/delivery/arrive/', {
        pedido_id: activeData.pedido_id,
        latitude: pos.lat,
        longitude: pos.lng,
      });
      window.UI.toast('Chegada ao cliente registada. Tolerância de 7 min iniciada.', 'success');
      loadActiveDeliveries();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function openPinModal() {
    window.UI.openModal({
      title: 'Validar PIN de Entrega (RN-095)',
      bodyHtml: `
        <p class="text-sm text-muted" style="margin-top:0;">Peça ao cliente o código PIN de 4 dígitos exibido no ecrã de rastreamento:</p>
        <div id="pin-modal-box" class="form-group">
          <input id="pin-code-input" type="text" maxlength="4" inputmode="numeric" class="form-control text-center font-extrabold"
            style="font-size:2rem;letter-spacing:0.4em;" placeholder="0000" />
        </div>
        <div id="pin-error-msg" class="text-xs text-danger mb-2 hidden"></div>
        <button type="button" id="btn-submit-pin" class="btn btn-primary btn-lg w-full">✓ Concluir Entrega</button>
      `,
      onMount: () => {
        const inp = document.getElementById('pin-code-input');
        inp?.focus();
        document.getElementById('btn-submit-pin').onclick = async () => {
          const pin = (inp.value || '').trim();
          if (pin.length !== 4) {
            window.UI.toast('Introduza os 4 dígitos do PIN.', 'warning');
            return;
          }
          const pos = window.CourierGPS.getPosition();
          try {
            await window.API.post('/api/v1/logistics/delivery/verify-pin/', {
              pedido_id: activeData.pedido_id,
              pin_introduzido: pin,
              latitude: pos.lat,
              longitude: pos.lng,
            });
            window.UI.closeModal();
            window.UI.toast('PIN validado! Entrega concluída com sucesso!', 'success');
            loadActiveDeliveries();
          } catch (err) {
            const box = document.getElementById('pin-modal-box');
            const msg = document.getElementById('pin-error-msg');
            if (box) {
              box.classList.remove('shake');
              void box.offsetWidth;
              box.classList.add('shake');
            }
            if (msg) {
              msg.textContent = err.message;
              msg.classList.remove('hidden');
            }
          }
        };
      },
    });
  }

  function openAbsenceModal() {
    window.UI.openModal({
      title: 'Reportar Ausência do Cliente (RN-097)',
      bodyHtml: `
        <p class="text-xs text-muted" style="margin-top:0;">Registo permitido após o prazo de tolerância e tentativas de contacto.</p>
        <div class="form-group">
          <label class="form-label">Tentativas de Contacto Efetuadas</label>
          <input id="abs-attempts" type="number" min="1" max="10" value="3" class="form-control" />
        </div>
        <div class="form-group">
          <label class="form-label">Justificação Detalhada</label>
          <textarea id="abs-reason" rows="3" class="form-control" placeholder="Cliente não atendeu o telemóvel nem a campainha após 7 minutos."></textarea>
        </div>
        <button type="button" id="btn-submit-absence" class="btn btn-danger w-full">Registar Ausência</button>
      `,
      onMount: () => {
        document.getElementById('btn-submit-absence').onclick = async () => {
          const pos = window.CourierGPS.getPosition();
          try {
            await window.API.post('/api/v1/logistics/delivery/report-absence/', {
              pedido_id: activeData.pedido_id,
              latitude: pos.lat,
              longitude: pos.lng,
              tentativas_contacto: Number(document.getElementById('abs-attempts').value || 3),
              motivo: document.getElementById('abs-reason').value.trim() || 'Cliente ausente após tolerância.',
            });
            window.UI.closeModal();
            window.UI.toast('Ausência registada e auditada (RN-097).', 'warning');
            loadActiveDeliveries();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };
      },
    });
  }

  function openSosModal() {
    if (!activeData?.entrega_id) return;
    window.UI.openModal({
      title: '🚨 SOS / Reportar Incidente em Rota (RN-098)',
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Tipo de Incidente</label>
          <select id="sos-type" class="form-control">
            <option value="ACIDENTE">Acidente / Avaria do Veículo</option>
            <option value="EMBALAGEM_DANIFICADA">Derrame ou Embalagem Danificada</option>
            <option value="LOJA_FECHADA">Loja Fechada ou Tempo Excessivo</option>
            <option value="INSEGURANCA">Risco de Segurança na Zona</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Descrição para a Central</label>
          <textarea id="sos-desc" rows="3" class="form-control" placeholder="Explique brevemente o sucedido..."></textarea>
        </div>
        <button type="button" id="btn-submit-sos" class="btn btn-danger w-full">🚨 Enviar Alerta à Operação</button>
      `,
      onMount: () => {
        document.getElementById('btn-submit-sos').onclick = async () => {
          const tipo = document.getElementById('sos-type').value;
          const desc = document.getElementById('sos-desc').value.trim() || 'Incidente em rota';
          try {
            const resp = await window.API.post(`/api/v1/logistics/trips/${activeData.entrega_id}/incident/`, {
              tipo_incidente: tipo,
              descricao: desc,
              motivo: `${tipo} — ${desc}`,
              libertar_corrida: true,
            });
            window.UI.closeModal();
            window.UI.toast(resp?.mensagem || 'Alerta enviado à equipa de Operações!', 'warning');
            if (resp?.corrida_libertada) {
              selectedEntregaId = '';
            }
            await loadActiveDeliveries();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };
      },
    });
  }

  function haversineKm(lat1, lng1, lat2, lng2) {
    const toRad = (v) => (v * Math.PI) / 180;
    const R = 6371;
    const dLat = toRad(lat2 - lat1);
    const dLng = toRad(lng2 - lng1);
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  async function renderMap(loja, cli) {
    const sLat = Number(loja.latitude || -8.8368);
    const sLng = Number(loja.longitude || 13.2343);
    const cLat = Number(cli.latitude || -8.8147);
    const cLng = Number(cli.longitude || 13.2343);
    const me = window.CourierGPS.getPosition();

    if (!map) {
      map = window.MapHelper.createMap('courier-map', sLat, sLng, 14);
      if (!map) return;
      markersLayer = L.layerGroup().addTo(map);
      routeLayer = L.layerGroup().addTo(map);
      markerStore = L.marker([sLat, sLng], { icon: window.MapHelper.divIcon('🏪', '#F59E0B', 34) }).bindPopup('Recolha').addTo(markersLayer);
      markerClient = L.marker([cLat, cLng], { icon: window.MapHelper.divIcon('🏠', '#2563EB', 34) }).bindPopup('Entrega').addTo(markersLayer);
      markerMe = L.marker([me.lat, me.lng], { icon: window.MapHelper.divIcon('🛵', '#00E676', 36) }).bindPopup('Você').addTo(markersLayer);
      lastRouteKey = '';
    } else {
      markerStore?.setLatLng([sLat, sLng]);
      markerClient?.setLatLng([cLat, cLng]);
      markerMe?.setLatLng([me.lat, me.lng]);
    }

    const routeKey = `${activeData?.entrega_id || ''}:${activeData?.etapa_atual || ''}:${sLat.toFixed(4)},${sLng.toFixed(4)}->${cLat.toFixed(4)},${cLng.toFixed(4)}`;
    if (routeKey !== lastRouteKey) {
      lastRouteKey = routeKey;
      routeLayer.clearLayers();
      const routeResp = await window.MapHelper.fetchOsrmRoute(sLat, sLng, cLat, cLng);
      const pts = window.MapHelper.decodeRoutePoints(routeResp, [[sLat, sLng], [cLat, cLng]]);
      L.polyline(pts, { color: '#00E676', weight: 4, dashArray: '6 6' }).addTo(routeLayer);
      const boundsPts = [[sLat, sLng], [cLat, cLng]];
      // Só inclui o GPS do estafeta no enquadramento se estiver na mesma região (< 50 km), evitando zoom out para todo o país
      if (haversineKm(me.lat, me.lng, sLat, sLng) <= 50) {
        boundsPts.push([me.lat, me.lng]);
      }
      map.fitBounds(L.latLngBounds(boundsPts), { padding: [36, 36] });
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadActiveDeliveries();
    document.getElementById('btn-sos-incident').onclick = openSosModal;
    pollTimer = setInterval(() => {
      if (!document.hidden) loadActiveDeliveries();
    }, 6000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) loadActiveDeliveries();
    });
    window.addEventListener('courier:coords', () => {
      if (activeData && activeData.loja && activeData.cliente) {
        renderMap(activeData.loja, activeData.cliente);
      }
    });
  });

  window.addEventListener('beforeunload', () => {
    clearInterval(pollTimer);
    clearInterval(waitTimer);
  });
})();
