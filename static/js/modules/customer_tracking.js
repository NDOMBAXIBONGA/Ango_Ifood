/**
 * Portal do Cliente — Rastreamento em Tempo Real (/pedidos/<uuid>/rastrear/)
 */
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('tracking-root');
  if (!root) return;
  if (!window.Auth.requireAuth({ reason: 'Inicie sessão para acompanhar o seu pedido em tempo real.' })) return;
  const orderId = root.dataset.orderId;
  const detailsPanel = document.getElementById('tracking-details-panel');
  const wsBadge = document.getElementById('ws-status-badge');
  const TERMINAL_STATES = new Set(['ENTREGUE', 'CONCLUIDO', 'CANCELADO', 'REJEITADO', 'FALHA_ENTREGA', 'REEMBOLSADO']);

  let map = null;
  let markers = {};
  let routeLine = null;
  let latestTelemetry = null;
  let socket = null;

  async function fetchTelemetry() {
    try {
      const data = await window.API.get(`/api/v1/logistics/orders/${orderId}/tracking/`);
      latestTelemetry = data;
      updateMapAndPanel(data);
    } catch (err) {
      detailsPanel.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro no rastreamento', err.message);
    }
  }

  async function updateMapAndPanel(data) {
    const lojaLat = Number(data.loja?.latitude ?? -8.8368);
    const lojaLng = Number(data.loja?.longitude ?? 13.2343);
    const cliLat = Number(data.cliente?.latitude ?? -8.8147);
    const cliLng = Number(data.cliente?.longitude ?? 13.2343);
    const estLat = Number(data.estafeta?.latitude ?? lojaLat);
    const estLng = Number(data.estafeta?.longitude ?? lojaLng);

    // Atualiza botões Google Maps e Waze para o ponto de entrega do cliente
    const gmapsBtn = document.getElementById('btn-tracking-gmaps');
    const wazeBtn = document.getElementById('btn-tracking-waze');
    if (gmapsBtn && wazeBtn && Number.isFinite(cliLat) && Number.isFinite(cliLng)) {
      const destLat = cliLat.toFixed(6);
      const destLng = cliLng.toFixed(6);
      gmapsBtn.href = `https://www.google.com/maps/dir/?api=1&destination=${destLat},${destLng}&travelmode=driving`;
      wazeBtn.href = `https://waze.com/ul?ll=${destLat},${destLng}&navigate=yes`;
      gmapsBtn.classList.remove('hidden');
      wazeBtn.classList.remove('hidden');
    }

    if (!map && window.MapHelper.isAvailable()) {
      map = window.MapHelper.createMap('tracking-map', estLat, estLng, 14);
      if (map) {
        markers.loja = window.L.marker([lojaLat, lojaLng], { icon: window.MapHelper.divIcon('🏪', '#1E88E5') })
          .addTo(map).bindPopup(`<strong>Loja:</strong> ${window.UI.escapeHtml(data.loja?.nome || '')}`);
        markers.cliente = window.L.marker([cliLat, cliLng], { icon: window.MapHelper.divIcon('🏠', '#EA1D2C') })
          .addTo(map).bindPopup('<strong>Entrega:</strong> ' + window.UI.escapeHtml(data.cliente?.morada || ''));
        markers.estafeta = window.L.marker([estLat, estLng], { icon: window.MapHelper.divIcon('🛵', '#16A34A', 40) })
          .addTo(map).bindPopup('<strong>Estafeta:</strong> ' + window.UI.escapeHtml(data.estafeta?.nome || 'A aguardar'));

        const osrm = await window.MapHelper.fetchOsrmRoute(lojaLat, lojaLng, cliLat, cliLng);
        const pts = window.MapHelper.decodeRoutePoints(osrm, [[lojaLat, lojaLng], [estLat, estLng], [cliLat, cliLng]]);
        routeLine = window.L.polyline(pts, { color: '#EA1D2C', weight: 4, dashArray: '8, 6' }).addTo(map);
        map.fitBounds(routeLine.getBounds(), { padding: [40, 40] });
      }
    } else if (map && markers.estafeta) {
      markers.estafeta.setLatLng([estLat, estLng]);
      markers.estafeta.setPopupContent('<strong>Estafeta:</strong> ' + window.UI.escapeHtml(data.estafeta?.nome || 'A aguardar'));
    }

    if (TERMINAL_STATES.has(data.estado) && socket) {
      socket.stop();
      if (wsBadge) {
        wsBadge.className = 'badge badge-neutral';
        wsBadge.textContent = '● Pedido Finalizado';
      }
    }

    document.getElementById('tracking-route-summary').textContent =
      `Distância: ${data.distancia_km || 2.5} km • ETA estimado: ${data.eta_minutos || 14} min`;

    const est = data.estafeta || {};
    const resumo = data.pedido_resumo || {};
    const loja = data.loja || {};

    detailsPanel.innerHTML = `
      <div class="card">
        <div class="flex justify-between items-center flex-wrap gap-2 mb-2">
          <span class="badge badge-info">${window.UI.escapeHtml(data.estado_display || data.estado)}</span>
          <span class="font-mono font-bold">#${window.UI.escapeHtml(data.numero_exibicao || '')}</span>
        </div>
        <h2 style="margin:0;font-size:1.15rem;font-weight:900;">${window.UI.escapeHtml(data.etapa_logistica_display || 'Em acompanhamento')}</h2>
        <div class="text-sm text-muted mt-1">Chegada estimada em <strong>${data.eta_minutos || 14} min</strong> (${data.distancia_km || 2.5} km)</div>
      </div>

      ${data.pin_entrega ? `
        <div class="pin-highlight-card">
          <div>
            <div class="font-black text-sm">PIN de Segurança (RN-095)</div>
            <div class="text-xs">Apresente este código ao estafeta na entrega:</div>
          </div>
          <div class="pin-code-pill">${window.UI.escapeHtml(data.pin_entrega)}</div>
        </div>
      ` : ''}

      <div class="card">
        <div class="text-xs font-bold text-muted mb-2">ESTAFETA ATRIBUÍDO</div>
        ${est.atribuido ? `
          <div class="flex justify-between items-center flex-wrap gap-2">
            <div>
              <div class="font-black" style="font-size:1.05rem;">🛵 ${window.UI.escapeHtml(est.nome)}</div>
              <div class="text-xs text-muted">
                ${window.UI.escapeHtml(est.tipo_veiculo_display || est.tipo_veiculo)} • ${window.UI.escapeHtml(est.marca_modelo_veiculo)} (${window.UI.escapeHtml(est.matricula_veiculo)})
              </div>
              <div class="text-xs mt-1">⭐ ${window.UI.escapeHtml(est.score_reputacao || '5.00')} • ${est.total_entregas_concluidas || 0} entregas concluídas</div>
            </div>
            <div class="flex gap-1">
              ${est.telemovel ? `<a href="tel:${window.UI.escapeHtml(est.telemovel)}" class="btn btn-primary btn-sm">📞 Ligar</a>` : ''}
              ${est.telemovel ? `<a href="https://wa.me/${window.UI.escapeHtml(est.telemovel.replace(/\D/g, ''))}" target="_blank" class="btn btn-success btn-sm">WhatsApp</a>` : ''}
            </div>
          </div>
        ` : `<div class="text-sm text-muted">A aguardar atribuição de estafeta próximo da loja...</div>`}
      </div>

      <div class="card">
        <div class="text-xs font-bold text-muted mb-1">LOJA & ITENS DO PEDIDO</div>
        <div class="font-bold text-sm mb-1">🏪 ${window.UI.escapeHtml(loja.nome || '')} — ${window.UI.escapeHtml(loja.morada || '')}</div>
        <div class="text-xs text-muted mb-2">${(resumo.itens_resumo || []).map((i) => window.UI.escapeHtml(i)).join(', ')}</div>
        <div class="flex justify-between items-center text-sm">
          <span>${window.UI.escapeHtml(resumo.metodo_pagamento_display || '')}</span>
          <strong style="color:var(--brand-primary);">${window.UI.formatKwanza(resumo.total_cobrado_centimos || 0)}</strong>
        </div>
      </div>
    `;
  }

  document.getElementById('btn-recenter-tracking')?.addEventListener('click', () => {
    if (map && latestTelemetry?.estafeta) {
      map.setView([latestTelemetry.estafeta.latitude, latestTelemetry.estafeta.longitude], 15);
    }
  });

  fetchTelemetry();
  socket = new window.RealtimeSocket(`/ws/v1/orders/tracking/${orderId}/`, {
    onStatusChange: (connected) => {
      if (!wsBadge) return;
      wsBadge.className = `badge ${connected ? 'badge-success' : 'badge-warning'}`;
      wsBadge.textContent = connected ? '● Ao Vivo (WebSocket)' : '● Atualização Contínua (HTTP)';
    },
    onMessage: (msg) => {
      if (!msg) return;
      if ((msg.latitude !== undefined || msg.lat !== undefined) && markers.estafeta) {
        const lat = Number(msg.latitude ?? msg.lat);
        const lng = Number(msg.longitude ?? msg.lng);
        if (!Number.isNaN(lat) && !Number.isNaN(lng)) {
          markers.estafeta.setLatLng([lat, lng]);
          if (latestTelemetry?.estafeta) {
            latestTelemetry.estafeta.latitude = lat;
            latestTelemetry.estafeta.longitude = lng;
          }
        }
      }
      // Atualização instantânea em tempo real (0 ms lag) quando estado do pedido/entrega muda
      const evt = String(msg.event || msg.tipo || '');
      if (
        evt.startsWith('order.')
        || evt.startsWith('delivery.') && evt !== 'delivery.location_updated'
        || evt === 'estado_atualizado'
        || msg.estado !== undefined
        || msg.estado_logistico !== undefined
      ) {
        fetchTelemetry();
      }
    },
    pollFn: fetchTelemetry,
    pollIntervalMs: 5000,
  });
  socket.start();
  window.addEventListener('beforeunload', () => {
    if (socket) socket.stop();
  });
});
