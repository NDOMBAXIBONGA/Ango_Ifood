/**
 * Portal do Cliente — Checkout Completo (/checkout/)
 * RN-043 (15min TTL), RN-050 (decomposição), RN-052 (surge), RN-055/056 (cupão), RN-058 (gorjeta), RN-065 (pagamentos)
 */
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('checkout-root');
  if (!root) return;

  let cart = null;
  let moradas = [];
  let preview = null;
  let selectedMoradaId = null;
  let gorjetaCentimos = 0;
  let cupaoCodigo = '';
  let metodoPagamento = 'CARTEIRA_DIGITAL';
  let ttlTimer = null;
  let deliveryLat = null;
  let deliveryLng = null;
  let enderecoReferencia = '';
  let pinMapController = null;

  function resolveInitialCoords(moradaObj) {
    if (moradaObj && moradaObj.latitude != null && moradaObj.longitude != null) {
      return { lat: Number(moradaObj.latitude), lng: Number(moradaObj.longitude) };
    }
    const storedLat = parseFloat(localStorage.getItem('ango_user_lat') || '');
    const storedLng = parseFloat(localStorage.getItem('ango_user_lng') || '');
    if (Number.isFinite(storedLat) && Number.isFinite(storedLng)) {
      return { lat: storedLat, lng: storedLng };
    }
    return { lat: -8.8368, lng: 13.2343 };
  }

  async function initCheckout() {
    if (!window.Auth.requireAuth({ reason: 'Inicie sessão para finalizar a sua encomenda.' })) return;

    try {
      const [cData, mData] = await Promise.all([
        window.API.get('/api/v1/cart/'),
        window.API.get('/api/v1/auth/moradas/'),
      ]);
      cart = cData;
      moradas = Array.isArray(mData) ? mData : (mData?.results || []);
      if (!cart || !cart.itens || cart.itens.length === 0) {
        root.innerHTML = window.UI.renderEmptyState(
          '🛒',
          'Carrinho vazio',
          'Adicione itens antes de aceder ao checkout.',
          '<a href="/" class="btn btn-primary">Explorar Restaurantes</a>'
        );
        return;
      }
      const savedAddrId = localStorage.getItem('ango_active_address_id');
      const matchedMorada = savedAddrId ? moradas.find((m) => String(m.id) === String(savedAddrId)) : null;
      const activeMorada = matchedMorada || moradas[0] || null;
      selectedMoradaId = activeMorada ? activeMorada.id : null;
      const initCoords = resolveInitialCoords(activeMorada);
      deliveryLat = initCoords.lat;
      deliveryLng = initCoords.lng;
      window.addEventListener('beforeunload', () => clearInterval(ttlTimer));
      await refreshPreview();
    } catch (err) {
      root.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao preparar checkout', err.message);
    }
  }

  async function refreshPreview() {
    const payload = {
      loja_id: cart.loja_id,
      itens: cart.itens.map((it) => ({
        item_id: it.item_id,
        quantidade: it.quantidade,
        opcoes: (it.opcoes || []).map((o) => o.opcao_id),
        notas: it.notas || '',
      })),
      morada_id: selectedMoradaId,
      gorjeta_estafeta: gorjetaCentimos,
      cupao_codigo: cupaoCodigo || null,
    };

    try {
      preview = await window.API.post('/api/v1/orders/checkout/preview/', payload);
      startTtlClock(preview.ttl_segundos || 900);
      renderCheckout();
    } catch (err) {
      if (cupaoCodigo) {
        window.UI.toast(`Cupão '${cupaoCodigo}': ${err.message}`, 'warning');
        cupaoCodigo = '';
        await refreshPreview();
      } else {
        root.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro na cotação', err.message, '<a href="/carrinho/" class="btn btn-secondary">Voltar ao Carrinho</a>');
      }
    }
  }

  function startTtlClock(seconds) {
    let sec = Number(seconds || 900);
    clearInterval(ttlTimer);
    const badge = document.getElementById('quote-ttl-badge');
    const tick = () => {
      if (!badge) return;
      const m = Math.floor(sec / 60);
      const s = sec % 60;
      badge.textContent = `⏱ Validade: ${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
      if (sec <= 0) {
        clearInterval(ttlTimer);
        refreshPreview();
      }
      sec -= 1;
    };
    tick();
    ttlTimer = setInterval(tick, 1000);
  }

  function renderCheckout() {
    const r = preview.resumo_precos || preview;
    const isSurge = Boolean(preview.detalhes_entrega?.is_preco_dinamico_ativo) || (Number(preview.detalhes_entrega?.fator_preco_dinamico || preview.detalhes_entrega?.fator_dinamico || 1) > 1);

    root.innerHTML = `
      <div class="grid-2" style="align-items:start;">
        <div class="flex-col gap-3">
          <!-- Morada -->
          <div class="card">
            <div class="flex justify-between items-center mb-2">
              <h3 style="margin:0;font-weight:800;">📍 Endereço de Entrega</h3>
              <a href="/moradas/" class="btn btn-secondary btn-sm">Gerir Moradas</a>
            </div>
            ${moradas.length === 0 ? `
              <div class="card mb-2" style="background:var(--warning-bg);padding:10px;border:1px solid var(--warning);">
                <div class="text-xs font-bold mb-1">Nenhuma morada guardada na conta.</div>
                <a href="/moradas/" class="btn btn-primary btn-sm">+ Adicionar Morada</a>
              </div>
            ` : `
              <select id="chk-morada" class="select">
                ${moradas.map((m) => `<option value="${window.UI.escapeHtml(m.id)}" ${String(m.id) === String(selectedMoradaId) ? 'selected' : ''}>${window.UI.escapeHtml(m.texto_endereco)}</option>`).join('')}
              </select>
            `}
            <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(preview.morada_texto || '')}</div>

            <!-- Mapa Interativo com Pino Arrastável (Custo Zero - CARTO Voyager) -->
            <div class="mt-3" style="border-top:1px solid var(--border);padding-top:12px;">
              <div class="flex justify-between items-center gap-2 mb-2" style="flex-wrap:wrap;">
                <span class="text-xs font-bold">📌 Ajuste o pino exato da entrega no mapa</span>
                <button type="button" id="chk-use-my-gps" class="btn btn-secondary btn-sm">📍 Usar minha localização atual</button>
              </div>
              <div id="checkout-pin-map" style="height:300px;width:100%;border-radius:8px;overflow:hidden;border:1px solid var(--border);"></div>
              <input type="hidden" name="latitude" id="checkout-latitude" value="${deliveryLat != null ? Number(deliveryLat).toFixed(6) : ''}" />
              <input type="hidden" name="longitude" id="checkout-longitude" value="${deliveryLng != null ? Number(deliveryLng).toFixed(6) : ''}" />
              <div class="flex justify-between items-center text-xs text-muted mt-1" style="flex-wrap:wrap;gap:6px;">
                <span>Arraste o pino ou toque no mapa para definir o ponto exato.</span>
                <span id="checkout-coords-label" class="font-bold">GPS: ${deliveryLat != null ? Number(deliveryLat).toFixed(6) : '—'}, ${deliveryLng != null ? Number(deliveryLng).toFixed(6) : '—'}</span>
              </div>
              <div class="mt-2">
                <input type="text" id="chk-endereco-ref" class="input" value="${window.UI.escapeHtml(enderecoReferencia)}" placeholder="Ponto de referência (ex.: Portão azul, prédio 3, 2º andar)" maxlength="255" />
              </div>
            </div>
          </div>

          <!-- Cupão & Gorjeta -->
          <div class="card">
            <h3 style="margin:0 0 10px;font-weight:800;">🎟️ Cupão Promocional & Gorjeta</h3>
            <div class="flex gap-2 mb-3">
              <input id="chk-coupon-input" type="text" class="input" value="${window.UI.escapeHtml(cupaoCodigo)}" placeholder="Código promocional (ex.: BEMVINDO)" />
              <button type="button" id="chk-apply-coupon" class="btn btn-secondary">Aplicar</button>
              ${cupaoCodigo ? '<button type="button" id="chk-clear-coupon" class="btn btn-danger btn-sm" title="Remover cupão">✕</button>' : ''}
            </div>

            <div class="text-xs font-bold text-muted mb-1">Gorjeta ao Estafeta (100% repassada - RN-058)</div>
            <div class="chips-row">
              ${[0, 20000, 50000, 100000].map((val) => `
                <button type="button" class="chip ${gorjetaCentimos === val ? 'active' : ''}" data-tip="${val}">
                  ${val === 0 ? 'Sem gorjeta' : window.UI.formatKwanza(val)}
                </button>
              `).join('')}
            </div>
          </div>

          <!-- Método de Pagamento RN-065 -->
          <div class="card">
            <h3 style="margin:0 0 10px;font-weight:800;">💳 Método de Pagamento (RN-065)</h3>
            <div class="flex-col gap-2">
              ${[
                { id: 'CARTEIRA_DIGITAL', label: 'Multicaixa Express / Mobile Money', desc: 'Aprovação instantânea segura' },
                { id: 'CARTAO', label: 'Cartão Bancário (Débito / Crédito)', desc: 'Tokenizado PCI DSS' },
                { id: 'NUMERARIO', label: 'Numerário na Entrega', desc: 'Pague diretamente ao estafeta' },
                { id: 'CARTEIRA_INTERNA', label: 'Saldo da Carteira Ango_Ifood', desc: 'Débito imediato na conta' },
              ].map((m) => `
                <label class="card flex items-center gap-2" style="padding:11px;cursor:pointer;background:${metodoPagamento === m.id ? 'var(--brand-primary-soft)' : 'var(--surface-alt)'};border-color:${metodoPagamento === m.id ? 'var(--brand-primary)' : 'var(--border)'};">
                  <input type="radio" name="chk-pay" value="${m.id}" ${metodoPagamento === m.id ? 'checked' : ''} />
                  <div>
                    <div class="font-bold text-sm">${m.label}</div>
                    <div class="text-xs text-muted">${m.desc}</div>
                  </div>
                </label>
              `).join('')}
            </div>
          </div>
        </div>

        <!-- Resumo Financeiro RN-050 -->
        <div class="card card-lg">
          <div class="flex items-center justify-between mb-2">
            <h3 style="margin:0;font-weight:900;">Resumo de Valores (RN-050)</h3>
            ${isSurge ? '<span class="badge badge-warning">⚡ Procura Elevada (RN-052)</span>' : ''}
          </div>
          <div class="text-xs text-muted mb-3">🏪 ${window.UI.escapeHtml(preview.loja_nome || cart.loja_nome)} • ${preview.quantidade_total_itens || cart.itens.length} itens</div>

          <div class="flex-col gap-2 text-sm" style="border-top:1px solid var(--border);border-bottom:1px solid var(--border);padding:12px 0;">
            <div class="flex justify-between"><span>Subtotal dos artigos</span><strong>${window.UI.formatKwanza(r.subtotal)}</strong></div>
            <div class="flex justify-between"><span>Taxa de entrega</span><strong>${window.UI.formatKwanza(r.taxa_entrega)}</strong></div>
            <div class="flex justify-between"><span>Taxa de serviço</span><strong>${window.UI.formatKwanza(r.taxa_servico)}</strong></div>
            ${r.taxa_pequeno_pedido > 0 ? `<div class="flex justify-between"><span>Suplemento pedido mínimo</span><strong>${window.UI.formatKwanza(r.taxa_pequeno_pedido)}</strong></div>` : ''}
            ${r.gorjeta_estafeta > 0 ? `<div class="flex justify-between"><span>Gorjeta 100% Estafeta</span><strong>${window.UI.formatKwanza(r.gorjeta_estafeta)}</strong></div>` : ''}
            ${r.descontos > 0 ? `<div class="flex justify-between" style="color:var(--success);"><span>Desconto cupão</span><strong>−${window.UI.formatKwanza(r.descontos)}</strong></div>` : ''}
          </div>

          <div class="flex justify-between items-center mt-3 mb-3">
            <span class="font-black" style="font-size:1.1rem;">Total a Pagar</span>
            <span class="font-black" style="font-size:1.5rem;color:var(--brand-primary);">${window.UI.formatKwanza(r.total_cobrado)}</span>
          </div>

          <button type="button" id="chk-confirm-btn" class="btn btn-primary btn-lg w-full">✓ Confirmar e Enviar Pedido</button>
        </div>
      </div>
    `;

    document.getElementById('chk-morada')?.addEventListener('change', (e) => {
      selectedMoradaId = e.target.value;
      const m = moradas.find((x) => String(x.id) === String(selectedMoradaId));
      if (m) {
        localStorage.setItem('ango_active_address_id', String(m.id));
        if (m.texto_endereco) localStorage.setItem('ango_active_address_label', m.texto_endereco);
        const c = resolveInitialCoords(m);
        deliveryLat = c.lat;
        deliveryLng = c.lng;
      }
      refreshPreview();
    });

    // Inicializa mapa interativo com pino arrastável
    if (pinMapController && pinMapController.map) {
      try { pinMapController.map.remove(); } catch (_) {}
      pinMapController = null;
    }
    if (window.MapHelper && typeof window.MapHelper.createDraggablePinMap === 'function') {
      pinMapController = window.MapHelper.createDraggablePinMap('checkout-pin-map', {
        lat: deliveryLat ?? -8.8368,
        lng: deliveryLng ?? 13.2343,
        zoom: 15,
        onMove: (lat, lng) => {
          deliveryLat = lat;
          deliveryLng = lng;
          const latEl = document.getElementById('checkout-latitude');
          const lngEl = document.getElementById('checkout-longitude');
          const lblEl = document.getElementById('checkout-coords-label');
          if (latEl) latEl.value = lat.toFixed(6);
          if (lngEl) lngEl.value = lng.toFixed(6);
          if (lblEl) lblEl.textContent = `GPS: ${lat.toFixed(6)}, ${lng.toFixed(6)}`;
        },
      });
    }

    document.getElementById('chk-use-my-gps')?.addEventListener('click', () => {
      const gpsBtn = document.getElementById('chk-use-my-gps');
      if (!navigator.geolocation) {
        window.UI.toast('O seu navegador não suporta geolocalização GPS.', 'warning');
        return;
      }
      gpsBtn.disabled = true;
      gpsBtn.textContent = '📡 A localizar...';
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = Number(pos.coords.latitude.toFixed(6));
          const lng = Number(pos.coords.longitude.toFixed(6));
          deliveryLat = lat;
          deliveryLng = lng;
          localStorage.setItem('ango_user_lat', String(lat));
          localStorage.setItem('ango_user_lng', String(lng));
          if (pinMapController) {
            pinMapController.setPosition(lat, lng, 17);
          }
          gpsBtn.disabled = false;
          gpsBtn.textContent = '📍 Usar minha localização atual';
          window.UI.toast('Localização GPS atualizada no mapa!', 'success');
        },
        (err) => {
          gpsBtn.disabled = false;
          gpsBtn.textContent = '📍 Usar minha localização atual';
          let msg = 'Não foi possível obter a sua localização atual.';
          if (err.code === 1) msg = 'Permissão de localização negada. Ative o GPS no navegador ou arraste o pino manualmente.';
          else if (err.code === 2) msg = 'Sinal GPS indisponível no momento. Arraste o pino manualmente no mapa.';
          else if (err.code === 3) msg = 'Tempo limite excedido ao obter o GPS. Tente novamente ou arraste o pino.';
          window.UI.toast(msg, 'warning');
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
      );
    });

    document.getElementById('chk-endereco-ref')?.addEventListener('input', (e) => {
      enderecoReferencia = e.target.value;
    });
    document.getElementById('chk-apply-coupon')?.addEventListener('click', () => {
      cupaoCodigo = document.getElementById('chk-coupon-input').value.trim().toUpperCase();
      refreshPreview();
    });
    document.getElementById('chk-clear-coupon')?.addEventListener('click', () => {
      cupaoCodigo = '';
      refreshPreview();
    });
    root.querySelectorAll('[data-tip]').forEach((b) => {
      b.onclick = () => {
        gorjetaCentimos = parseInt(b.dataset.tip, 10);
        refreshPreview();
      };
    });
    root.querySelectorAll('input[name="chk-pay"]').forEach((rad) => {
      rad.onchange = () => {
        metodoPagamento = rad.value;
        renderCheckout();
      };
    });

    document.getElementById('chk-confirm-btn')?.addEventListener('click', async () => {
      const btn = document.getElementById('chk-confirm-btn');
      btn.disabled = true;
      btn.textContent = 'A processar pedido...';
      try {
        const latInput = document.getElementById('checkout-latitude')?.value;
        const lngInput = document.getElementById('checkout-longitude')?.value;
        const refInput = document.getElementById('chk-endereco-ref')?.value || enderecoReferencia || '';
        const confirmPayload = {
          id_cotacao: preview.id_cotacao,
          metodo_pagamento_id: metodoPagamento,
          endereco_referencia: refInput.trim(),
        };
        if (latInput && lngInput) {
          confirmPayload.latitude = Number(latInput).toFixed(6);
          confirmPayload.longitude = Number(lngInput).toFixed(6);
        }
        const res = await window.API.post('/api/v1/orders/checkout/confirm/', confirmPayload);
        window.UI.toast('Pedido enviado com sucesso!', 'success');
        window.refreshCustomerCartBadge();
        const pedId = res?.pedido?.id;
        window.location.href = pedId ? `/pedidos/${pedId}/rastrear/` : '/pedidos/';
      } catch (err) {
        btn.disabled = false;
        btn.textContent = '✓ Confirmar e Enviar Pedido';
        window.UI.toast(err.message, 'error');
      }
    });
  }

  initCheckout();
});
