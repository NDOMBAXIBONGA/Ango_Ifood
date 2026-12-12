/**
 * Portal do Cliente — Histórico Rico de Pedidos (/pedidos/)
 */
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('orders-list-root');
  if (!root) return;
  let allOrders = [];
  let activeTab = 'active';
  let lastOrdersHash = '';
  let pollTimer = null;
  const activeWsSockets = new Map();
  const FINISHED_STATES = new Set(['ENTREGUE', 'CONCLUIDO', 'CANCELADO', 'REJEITADO', 'FALHA_ENTREGA', 'REEMBOLSADO']);

  function syncActiveOrderSockets(orders) {
    if (!window.WS || typeof window.WS.connectOrderTracking !== 'function') return;
    const activeIds = new Set(
      (orders || []).filter((o) => !FINISHED_STATES.has(o.estado)).map((o) => String(o.id))
    );
    for (const [oid, sock] of activeWsSockets.entries()) {
      if (!activeIds.has(oid)) {
        try { sock?.close?.(); } catch (_) {}
        activeWsSockets.delete(oid);
      }
    }
    for (const oid of activeIds) {
      if (!activeWsSockets.has(oid)) {
        try {
          const sock = window.WS.connectOrderTracking(oid, () => loadOrders(true));
          activeWsSockets.set(oid, sock);
        } catch (_) {}
      }
    }
  }

  async function loadOrders(silent = false) {
    if (!window.Auth.isAuthenticated()) {
      root.innerHTML = window.UI.renderEmptyState(
        '🔒',
        'Inicie sessão para ver os seus pedidos',
        'Acompanhe estados, código PIN de entrega e histórico completo.',
        '<a href="/entrar/?next=/pedidos/" class="btn btn-primary">Entrar na Conta</a>'
      );
      return;
    }

    try {
      const data = await window.API.get('/api/v1/orders/');
      const nextOrders = Array.isArray(data) ? data : (data?.results || []);
      const nextHash = JSON.stringify(nextOrders.map((o) => [o.id, o.estado, o.estafeta_detalhes?.etapa_display, o.ja_avaliado]));
      if (!silent || nextHash !== lastOrdersHash) {
        allOrders = nextOrders;
        lastOrdersHash = nextHash;
        renderOrders();
      }
      syncActiveOrderSockets(allOrders);
    } catch (err) {
      if (!silent) {
        root.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar pedidos', err.message);
      }
    }
  }

  function stepIndexForState(estado) {
    if (['CRIADO', 'PAGAMENTO', 'AGUARDA_PARCEIRO'].includes(estado)) return 1;
    if (['ACEITE', 'EM_PREPARACAO', 'PRONTO'].includes(estado)) return 2;
    if (['RECOLHIDO', 'EM_TRANSITO'].includes(estado)) return 3;
    if (['ENTREGUE', 'CONCLUIDO'].includes(estado)) return 4;
    return 0;
  }

  function renderOrders() {
    const filtered = allOrders.filter((o) =>
      activeTab === 'active' ? !FINISHED_STATES.has(o.estado) : FINISHED_STATES.has(o.estado)
    );

    if (filtered.length === 0) {
      root.innerHTML = window.UI.renderEmptyState(
        '📦',
        activeTab === 'active' ? 'Sem pedidos em curso' : 'Sem histórico anterior',
        'Os seus pedidos aparecerão aqui com todos os detalhes em tempo real.',
        '<a href="/" class="btn btn-primary">Fazer Novo Pedido</a>'
      );
      return;
    }

    root.innerHTML = `<div class="flex-col gap-3">${filtered.map((o) => {
      const code = String(o.id).replace(/-/g, '').slice(0, 8).toUpperCase();
      const loja = o.loja_detalhes || {};
      const est = o.estafeta_detalhes || {};
      const morada = o.morada_detalhes || {};
      const linhas = o.linhas || [];
      const step = stepIndexForState(o.estado);
      const isFinished = FINISHED_STATES.has(o.estado);
      const canCancel = ['CRIADO', 'PAGAMENTO', 'AGUARDA_PARCEIRO'].includes(o.estado);

      return `
        <article class="card">
          <div class="flex justify-between items-center flex-wrap gap-2 mb-2">
            <div>
              <span class="font-mono font-black">#${window.UI.escapeHtml(code)}</span>
              <span class="text-xs text-muted"> • ${window.UI.formatDateTime(o.data_criacao)}</span>
            </div>
            <span class="badge ${o.estado === 'CANCELADO' || o.estado === 'REJEITADO' ? 'badge-danger' : isFinished ? 'badge-success' : 'badge-info'}">
              ${window.UI.escapeHtml(o.estado_display || o.estado)}
            </span>
          </div>

          ${!isFinished ? `
            <div class="stepper">
              ${['Enviado', 'Cozinha', 'A Caminho', 'Entregue'].map((lbl, idx) => `
                <div class="step-item ${step > idx + 1 ? 'done' : step === idx + 1 ? 'current' : ''}">
                  <div class="step-dot">${step > idx + 1 ? '✓' : idx + 1}</div>
                  <div class="text-xs">${lbl}</div>
                </div>
              `).join('')}
            </div>
          ` : ''}

          <div class="grid-2 mt-2">
            <div class="card" style="background:var(--surface-alt);padding:12px;">
              <div class="text-xs font-bold text-muted">RESTAURANTE</div>
              <div class="font-bold">🏪 ${window.UI.escapeHtml(loja.nome || o.loja_nome)}</div>
              <div class="text-xs text-muted">${window.UI.escapeHtml(loja.morada || '')}</div>
              ${loja.contacto ? `<div class="text-xs mt-1">📞 ${window.UI.escapeHtml(loja.contacto)}</div>` : ''}
            </div>
            <div class="card" style="background:var(--surface-alt);padding:12px;">
              <div class="text-xs font-bold text-muted">ENTREGA & ESTAFETA</div>
              <div class="text-xs">📍 ${window.UI.escapeHtml(o.morada_entrega || morada.texto_endereco || '')}</div>
              ${est.atribuido ? `
                <div class="text-xs mt-1 font-bold" style="color:var(--success);">
                  🛵 ${window.UI.escapeHtml(est.nome)} (${window.UI.escapeHtml(est.marca_modelo_veiculo)} • ${window.UI.escapeHtml(est.matricula_veiculo)})
                </div>
              ` : `<div class="text-xs mt-1 text-muted">${window.UI.escapeHtml(est.etapa_display || 'A aguardar estafeta')}</div>`}
            </div>
          </div>

          <div class="mt-2 text-xs" style="border-top:1px solid var(--border);padding-top:10px;">
            ${linhas.map((l) => {
              const ops = (l.opcoes_selecionadas || []).map((x) => x.opcao_nome).filter(Boolean).join(', ');
              return `<div class="flex justify-between mb-1">
                <span><strong>${l.quantidade}x</strong> ${window.UI.escapeHtml(l.item_nome)}${ops ? ` (${window.UI.escapeHtml(ops)})` : ''}</span>
                <span>${window.UI.formatKwanza((l.preco_unitario_no_momento || 0) * (l.quantidade || 1))}</span>
              </div>`;
            }).join('')}
          </div>

          ${(!isFinished && o.pin_entrega) ? `
            <div class="pin-highlight-card mt-2">
              <div>
                <div class="font-bold text-sm">PIN de Validação da Entrega (RN-095)</div>
                <div class="text-xs">Partilhe apenas ao receber o pedido:</div>
              </div>
              <div class="pin-code-pill">${window.UI.escapeHtml(o.pin_entrega)}</div>
            </div>
          ` : ''}

          <div class="flex justify-between items-center flex-wrap gap-2 mt-3">
            <div>
              <span class="text-xs text-muted">${window.UI.escapeHtml(o.metodo_pagamento_display || o.metodo_pagamento)}</span>
              <div class="font-black" style="font-size:1.1rem;color:var(--brand-primary);">${window.UI.formatKwanza(o.total_cobrado)}</div>
            </div>
            <div class="flex gap-2 flex-wrap">
              ${!isFinished ? `<a href="/pedidos/${window.UI.escapeHtml(o.id)}/rastrear/" class="btn btn-primary btn-sm">🗺️ Acompanhar ao Vivo</a>` : ''}
              ${canCancel ? `<button type="button" class="btn btn-danger btn-sm" data-cancel-id="${window.UI.escapeHtml(o.id)}">Cancelar</button>` : ''}
              ${isFinished && ['ENTREGUE', 'CONCLUIDO'].includes(o.estado) ? (
                o.ja_avaliado
                  ? `<span class="badge badge-success">✓ Avaliado (${window.UI.escapeHtml(String(o.avaliacao_cliente?.estrelas || 5))} ★)</span>`
                  : `<button type="button" class="btn btn-outline btn-sm" data-rate-id="${window.UI.escapeHtml(o.id)}">⭐ Avaliar</button>`
              ) : ''}
              <a href="/ajuda/?pedido_id=${window.UI.escapeHtml(o.id)}" class="btn btn-secondary btn-sm">🎧 Ajuda</a>
              ${linhas.length > 0 ? `<button type="button" class="btn btn-secondary btn-sm" data-reorder-id="${window.UI.escapeHtml(o.id)}">🔁 Repetir Pedido</button>` : ''}
            </div>
          </div>
        </article>
      `;
    }).join('')}</div>`;

    root.querySelectorAll('[data-cancel-id]').forEach((btn) => {
      btn.onclick = async () => {
        const ok = await window.UI.confirmDialog({
          title: 'Cancelar Pedido?',
          message: 'Tem a certeza que pretende cancelar este pedido?',
          confirmLabel: 'Sim, Cancelar',
          danger: true,
        });
        if (!ok) return;
        try {
          await window.API.post(`/api/v1/orders/${btn.dataset.cancelId}/cancelar/`, { motivo: 'Cancelado pelo cliente via Web' });
          window.UI.toast('Pedido cancelado.', 'success');
          loadOrders();
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      };
    });

    root.querySelectorAll('[data-rate-id]').forEach((btn) => {
      btn.onclick = () => openRatingModal(btn.dataset.rateId);
    });

    root.querySelectorAll('[data-reorder-id]').forEach((btn) => {
      btn.onclick = async () => {
        const order = allOrders.find((x) => String(x.id) === String(btn.dataset.reorderId));
        if (!order) return;
        let addedCount = 0;
        let skippedCount = 0;
        for (let i = 0; i < order.linhas.length; i += 1) {
          const l = order.linhas[i];
          try {
            await window.API.post('/api/v1/cart/items/', {
              item_id: l.item,
              quantidade: l.quantidade,
              opcoes: (l.opcoes_selecionadas || []).map((op) => op.opcao).filter(Boolean),
              notas: l.notas || '',
              substituir_carrinho_existente: addedCount === 0,
            });
            addedCount += 1;
          } catch {
            skippedCount += 1;
          }
        }
        if (addedCount > 0) {
          const msg = skippedCount > 0
            ? `${addedCount} item(ns) adicionados e ${skippedCount} indisponível(eis).`
            : 'Itens adicionados ao carrinho!';
          window.UI.toast(msg, skippedCount > 0 ? 'warning' : 'success');
          window.location.href = '/carrinho/';
        } else {
          window.UI.toast('Nenhum item deste pedido está disponível neste momento.', 'error');
        }
      };
    });
  }

  function openRatingModal(orderId) {
    const order = allOrders.find((x) => String(x.id) === String(orderId));
    const hasCourier = Boolean(order?.estafeta_detalhes?.atribuido);
    let stars = 5;
    let courierStars = 5;
    window.UI.openModal({
      title: 'Avaliar Experiência (RN-019)',
      bodyHtml: `
        <div class="text-xs font-bold text-muted mb-1">Restaurante / Comida</div>
        <div class="flex justify-center gap-2 mb-3" id="rate-stars-row">
          ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="btn btn-secondary" data-star="${n}" style="font-size:1.3rem;">⭐</button>`).join('')}
        </div>
        ${hasCourier ? `
          <div class="text-xs font-bold text-muted mb-1">Entrega / Estafeta (${window.UI.escapeHtml(order.estafeta_detalhes.nome || '')})</div>
          <div class="flex justify-center gap-2 mb-3" id="rate-courier-stars-row">
            ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="btn btn-secondary" data-courier-star="${n}" style="font-size:1.3rem;">🛵</button>`).join('')}
          </div>
        ` : ''}
        <div class="field">
          <label>Comentário (Opcional)</label>
          <textarea id="rate-comment" class="textarea" rows="3" placeholder="Como foi a comida e a entrega?"></textarea>
        </div>
        <button type="button" id="rate-submit-btn" class="btn btn-primary w-full">Enviar Avaliação (5 ★)</button>
      `,
      onMount: (body) => {
        const updateBtns = () => {
          body.querySelectorAll('[data-star]').forEach((b) => {
            const n = parseInt(b.dataset.star, 10);
            b.style.opacity = n <= stars ? '1' : '0.35';
          });
          body.querySelectorAll('[data-courier-star]').forEach((b) => {
            const n = parseInt(b.dataset.courierStar, 10);
            b.style.opacity = n <= courierStars ? '1' : '0.35';
          });
          body.querySelector('#rate-submit-btn').textContent = `Enviar Avaliação (${stars} ★)`;
        };
        updateBtns();
        body.querySelectorAll('[data-star]').forEach((b) => {
          b.onclick = () => { stars = parseInt(b.dataset.star, 10); updateBtns(); };
        });
        body.querySelectorAll('[data-courier-star]').forEach((b) => {
          b.onclick = () => { courierStars = parseInt(b.dataset.courierStar, 10); updateBtns(); };
        });
        body.querySelector('#rate-submit-btn').onclick = async () => {
          try {
            const payload = {
              estrelas: stars,
              comentario: body.querySelector('#rate-comment').value.trim(),
            };
            if (hasCourier) payload.estrelas_estafeta = courierStars;
            await window.API.post(`/api/v1/orders/${orderId}/avaliar/`, payload);
            window.UI.closeModal();
            window.UI.toast('Obrigado pela sua avaliação!', 'success');
            loadOrders();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };
      },
    });
  }

  document.querySelectorAll('#orders-tabs .tab-btn').forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll('#orders-tabs .tab-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      activeTab = btn.dataset.tab;
      renderOrders();
    };
  });
  document.getElementById('btn-refresh-orders')?.addEventListener('click', () => loadOrders(false));

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      loadOrders(true);
    }
  });

  window.addEventListener('beforeunload', () => {
    clearInterval(pollTimer);
    for (const sock of activeWsSockets.values()) {
      try { sock?.close?.(); } catch (_) {}
    }
  });

  loadOrders(false);
  pollTimer = setInterval(() => {
    if (document.visibilityState === 'visible') {
      loadOrders(true);
    }
  }, 5000);
});
