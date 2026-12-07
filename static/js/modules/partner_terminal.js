/**
 * Terminal de Pedidos KDS do Parceiro (Som Web Audio RN-120 + SLA + Aceitar/Pronto/Rejeitar)
 */
(() => {
  let activeTab = 'novos';
  let activeOrders = [];
  let historyOrders = [];
  let previousProntosMap = new Map();
  let hasInitialLoad = false;
  let pollTimer = null;
  let slaTimer = null;

  async function refreshKds() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [ordersRes, finRes, histRes] = await Promise.allSettled([
        window.API.get('/api/v1/partner/store/orders/'),
        window.API.get('/api/v1/partner/store/finances/'),
        window.API.get('/api/v1/partner/store/orders/?historico=true'),
      ]);

      if (ordersRes.status === 'fulfilled') {
        activeOrders = Array.isArray(ordersRes.value) ? ordersRes.value : (ordersRes.value?.results || []);
      }
      if (histRes.status === 'fulfilled') {
        historyOrders = Array.isArray(histRes.value) ? histRes.value : (histRes.value?.results || []);
      }
      if (finRes.status === 'fulfilled' && finRes.value) {
        const rev = finRes.value.faturacao_bruta_hoje_centimos || 0;
        const revEl = document.getElementById('kds-kpi-revenue');
        if (revEl) revEl.textContent = window.UI.formatKwanza(rev);
      }

      const { prontos } = splitBuckets();
      if (hasInitialLoad && previousProntosMap.size > 0) {
        const activeIds = new Set(activeOrders.map((o) => String(o.pedido_id || o.id)));
        const historyById = new Map(historyOrders.map((o) => [String(o.pedido_id || o.id), o]));
        previousProntosMap.forEach((prevNum, prevId) => {
          if (!activeIds.has(prevId)) {
            const histOrder = historyById.get(prevId);
            if (
              histOrder
              && (histOrder.is_entregue || histOrder.estado === 'ENTREGUE' || histOrder.estado === 'CONCLUIDO')
            ) {
              window.UI.toast(
                `✅ Pedido #${prevNum} entregue ao cliente! Movido para o Histórico.`,
                'success'
              );
            }
          }
        });
      }

      previousProntosMap = new Map(
        prontos.map((o) => [
          String(o.pedido_id || o.id),
          o.numero_pedido_exibicao || String(o.pedido_id || o.id).slice(0, 8).toUpperCase(),
        ])
      );
      hasInitialLoad = true;

      updateCountsAndAudio();
      renderOrders();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function splitBuckets() {
    const novos = [];
    const preparo = [];
    const prontos = [];
    activeOrders.forEach((o) => {
      const st = (o.estado || '').toUpperCase();
      if (o.is_aguardando || st === 'AGUARDA_PARCEIRO' || st === 'AGUARDANDO_ACEITE_PARCEIRO' || st === 'PAGAMENTO' || st === 'PENDENTE') {
        novos.push(o);
      } else if (o.is_em_preparacao || st === 'EM_PREPARACAO' || st === 'ACEITE' || st === 'ACEITO') {
        preparo.push(o);
      } else {
        prontos.push(o);
      }
    });
    return { novos, preparo, prontos };
  }

  function updateCountsAndAudio() {
    const { novos, preparo, prontos } = splitBuckets();
    document.getElementById('kds-kpi-pending').textContent = novos.length;
    document.getElementById('kds-kpi-prep').textContent = preparo.length;
    document.getElementById('kds-kpi-ready').textContent = prontos.length;
    document.getElementById('count-novos').textContent = novos.length;
    document.getElementById('count-preparo').textContent = preparo.length;
    document.getElementById('count-prontos').textContent = prontos.length;
    const histEl = document.getElementById('count-historico');
    if (histEl) histEl.textContent = historyOrders.length;

    if (novos.length > 0 && !window.AudioAlert.isMuted()) {
      window.AudioAlert.startKdsLoop();
    } else {
      window.AudioAlert.stopKdsLoop();
    }
  }

  function computeSlaRemaining(order) {
    const totalSecs = Number(order.sla_total_segundos || 180);
    if (!order.expira_em) return { pct: 100, secs: totalSecs };
    const end = new Date(order.expira_em).getTime();
    const secs = Math.max(0, Math.round((end - Date.now()) / 1000));
    const pct = Math.min(100, Math.max(0, Math.round((secs / totalSecs) * 100)));
    return { pct, secs };
  }

  function updateSlaCountdownsInPlace() {
    if (activeTab !== 'novos') return;
    const { novos } = splitBuckets();
    novos.forEach((o) => {
      const id = o.pedido_id || o.id;
      const sla = computeSlaRemaining(o);
      const secEl = document.querySelector(`[data-sla-secs="${id}"]`);
      if (secEl) {
        secEl.textContent = `${Math.floor(sla.secs / 60)}m ${String(sla.secs % 60).padStart(2, '0')}s`;
      }
      const barEl = document.querySelector(`[data-sla-bar="${id}"]`);
      if (barEl) {
        barEl.style.width = `${sla.pct}%`;
      }
      const cardEl = document.querySelector(`.kds-order-card[data-order-id="${id}"]`);
      if (cardEl) {
        cardEl.classList.toggle('urgent', sla.secs < 120);
      }
    });
  }

  function renderStatusBanner(o) {
    const st = (o.estado || '').toUpperCase();
    const entrega = o.entrega || {};
    const estafetaNome = window.UI.escapeHtml(entrega.estafeta_nome || 'Estafeta');

    if (activeTab === 'prontos') {
      if (st === 'EM_TRANSITO' || st === 'RECOLHIDO' || o.is_em_transito) {
        if (entrega.chegada_cliente_em) {
          return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(16,185,129,.12);border:1px solid rgba(16,185,129,.35);font-size:.82rem;font-weight:700;color:#065f46;">📍 Estafeta ${estafetaNome} chegou ao cliente — aguardando confirmação do PIN</div>`;
        }
        const horaRecolha = entrega.recolhido_em
          ? ` (recolhido às ${window.UI.escapeHtml(window.UI.formatDateTime(entrega.recolhido_em))})`
          : '';
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(37,99,235,.1);border:1px solid rgba(37,99,235,.3);font-size:.82rem;font-weight:700;color:#1e40af;">🚀 Em trânsito para o cliente • Estafeta: ${estafetaNome}${horaRecolha}</div>`;
      }
      if (entrega.estafeta_atribuido && entrega.chegada_loja_em) {
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(16,185,129,.12);border:1px solid rgba(16,185,129,.35);font-size:.82rem;font-weight:700;color:#065f46;">🏪 Estafeta ${estafetaNome} chegou à loja para recolha</div>`;
      }
      if (entrega.estafeta_atribuido) {
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.35);font-size:.82rem;font-weight:700;color:#92400e;">🛵 Estafeta ${estafetaNome} a caminho da loja</div>`;
      }
      return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(100,116,139,.1);border:1px solid rgba(100,116,139,.25);font-size:.82rem;font-weight:700;">📦 Pronto na loja — aguardando estafeta aceitar a corrida</div>`;
    }

    if (activeTab === 'historico') {
      if (o.is_entregue || st === 'ENTREGUE' || st === 'CONCLUIDO') {
        const horaEntrega = entrega.entregue_em
          ? ` • ${window.UI.escapeHtml(window.UI.formatDateTime(entrega.entregue_em))}`
          : '';
        const estafetaInfo = entrega.estafeta_nome ? ` • Estafeta: ${estafetaNome}` : '';
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(16,185,129,.14);border:1px solid rgba(16,185,129,.38);font-size:.82rem;font-weight:700;color:#065f46;">✅ Entregue ao Cliente${horaEntrega}${estafetaInfo}</div>`;
      }
      if (st === 'FALHA_ENTREGA') {
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.35);font-size:.82rem;font-weight:700;color:#92400e;">⚠️ Falha na Entrega</div>`;
      }
      if (st === 'REEMBOLSADO') {
        return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.35);font-size:.82rem;font-weight:700;color:#92400e;">💸 Pedido Reembolsado</div>`;
      }
      const labelCanc = st === 'REJEITADO' ? 'Recusado pela Loja' : 'Cancelado';
      return `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(239,68,68,.12);border:1px solid rgba(239,68,68,.35);font-size:.82rem;font-weight:700;color:#991b1b;">❌ ${labelCanc}</div>`;
    }

    return '';
  }

  function renderOrders() {
    const host = document.getElementById('kds-orders-list');
    if (!host) return;

    const { novos, preparo, prontos } = splitBuckets();
    let list = novos;
    if (activeTab === 'preparo') list = preparo;
    else if (activeTab === 'prontos') list = prontos;
    else if (activeTab === 'historico') list = historyOrders;

    if (!list.length) {
      host.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">
        <div class="empty-state-icon">🔔</div>
        <div class="font-bold">Sem pedidos nesta aba</div>
        <div class="text-sm text-muted">O terminal actualiza automaticamente a cada 4 segundos.</div>
      </div>`;
      return;
    }

    host.innerHTML = list.map((o) => {
      const id = o.pedido_id || o.id;
      const num = o.numero_pedido_exibicao || String(id).slice(0, 8).toUpperCase();
      const sla = computeSlaRemaining(o);
      const isPending = activeTab === 'novos';
      const isPrep = activeTab === 'preparo';
      const itens = Array.isArray(o.itens) ? o.itens : [];
      const bannerHtml = renderStatusBanner(o);

      return `
        <article class="card kds-order-card ${isPending && sla.secs < 120 ? 'urgent' : ''}" data-order-id="${window.UI.escapeHtml(id)}">
          <div class="flex justify-between items-center mb-2">
            <div>
              <span class="badge badge-primary">#${window.UI.escapeHtml(num)}</span>
              <span class="font-extrabold ml-1">${window.UI.escapeHtml(o.nome_cliente || 'Cliente')}</span>
            </div>
            <span class="font-extrabold text-primary">${window.UI.formatKwanza(o.total_cobrado_centimos || o.subtotal_centimos || 0)}</span>
          </div>

          <div class="text-xs text-muted mb-2">
            Estado: <strong>${window.UI.escapeHtml(o.estado_display || o.estado)}</strong> • Recebido: ${window.UI.formatDateTime(o.recebido_em)}
          </div>

          ${bannerHtml}

          ${isPending ? `
            <div class="text-xs font-bold text-danger flex justify-between">
              <span>Tempo para aceitar (SLA):</span>
              <span data-sla-secs="${window.UI.escapeHtml(id)}">${Math.floor(sla.secs / 60)}m ${String(sla.secs % 60).padStart(2, '0')}s</span>
            </div>
            <div class="sla-countdown-bar"><div class="sla-countdown-fill" data-sla-bar="${window.UI.escapeHtml(id)}" style="width:${sla.pct}%;"></div></div>
          ` : ''}

          <div class="mt-2 mb-3" style="background:var(--surface-alt);border-radius:10px;padding:10px;">
            ${itens.map((it) => `
              <div class="flex justify-between text-sm mb-1">
                <span><strong>${it.quantidade || 1}x</strong> ${window.UI.escapeHtml(it.nome || it.nome_item)}</span>
                <span class="text-muted">${window.UI.formatKwanza((it.preco_unitario_centimos || 0) * (it.quantidade || 1))}</span>
              </div>
              ${Array.isArray(it.opcoes_personalizadas) && it.opcoes_personalizadas.length ? `<div class="text-xs text-muted ml-2">Opções: ${window.UI.escapeHtml(it.opcoes_personalizadas.join(', '))}</div>` : ''}
              ${it.notas ? `<div class="text-xs text-warning ml-2">Obs: ${window.UI.escapeHtml(it.notas)}</div>` : ''}
            `).join('') || '<div class="text-xs text-muted">Sem detalhe de itens</div>'}
          </div>

          ${isPending ? `
            <div class="flex gap-2">
              <button type="button" class="btn btn-success flex-1" data-act="accept" data-id="${window.UI.escapeHtml(id)}" data-prep="${o.tempo_preparacao_padrao_minutos || 25}">✓ Aceitar Pedido</button>
              <button type="button" class="btn btn-danger" data-act="reject" data-id="${window.UI.escapeHtml(id)}">Recusar</button>
            </div>
          ` : ''}

          ${isPrep ? `
            <div class="flex gap-2">
              <button type="button" class="btn btn-primary flex-1" data-act="ready" data-id="${window.UI.escapeHtml(id)}">📦 Marcar como Pronto</button>
              <button type="button" class="btn btn-secondary" data-act="cancel" data-id="${window.UI.escapeHtml(id)}">Cancelar</button>
            </div>
          ` : ''}
        </article>
      `;
    }).join('');

    host.querySelectorAll('[data-act]').forEach((btn) => {
      btn.onclick = () => handleOrderAction(
        btn.getAttribute('data-act'),
        btn.getAttribute('data-id'),
        Number(btn.getAttribute('data-prep') || 25)
      );
    });
  }

  function handleOrderAction(action, id, defaultPrep) {
    window.AudioAlert.ensureContext();
    if (action === 'accept') {
      window.UI.openModal({
        title: 'Aceitar Pedido — Tempo de Preparação',
        bodyHtml: `
          <div class="form-group">
            <label class="form-label">Minutos estimados na cozinha</label>
            <input id="modal-prep-mins" type="number" min="5" max="120" value="${defaultPrep}" class="form-control" />
          </div>
          <div class="chips-row mb-3">
            ${[15, 20, 30, 45].map((m) => `<button type="button" class="chip" data-quick-prep="${m}">${m} min</button>`).join('')}
          </div>
          <button type="button" id="btn-confirm-accept" class="btn btn-success btn-lg w-full">✓ Confirmar Aceite</button>
        `,
        onMount: (root) => {
          root.querySelectorAll('[data-quick-prep]').forEach((c) => {
            c.onclick = () => { document.getElementById('modal-prep-mins').value = c.getAttribute('data-quick-prep'); };
          });
          document.getElementById('btn-confirm-accept').onclick = async () => {
            const mins = Number(document.getElementById('modal-prep-mins').value || defaultPrep);
            try {
              await window.API.post(`/api/v1/partner/store/orders/${id}/accept/`, { tempo_preparacao_minutos: mins });
              window.UI.closeModal();
              window.UI.toast(`Pedido aceite (${mins} min)!`, 'success');
              refreshKds();
            } catch (err) {
              window.UI.toast(err.message, 'error');
            }
          };
        },
      });
      return;
    }

    if (action === 'ready') {
      (async () => {
        try {
          await window.API.post(`/api/v1/partner/store/orders/${id}/ready/`, {});
          window.UI.toast('Pedido marcado como PRONTO para recolha!', 'success');
          refreshKds();
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      })();
      return;
    }

    if (action === 'reject' || action === 'cancel') {
      window.UI.openModal({
        title: action === 'reject' ? 'Recusar Pedido' : 'Cancelar Pedido',
        bodyHtml: `
          <div class="form-group">
            <label class="form-label">Motivo obrigatório</label>
            <select id="modal-reason-preset" class="form-control mb-2">
              <option value="Ruptura de stock / ingrediente em falta">Ruptura de stock / ingrediente em falta</option>
              <option value="Cozinha sobrecarregada">Cozinha sobrecarregada</option>
              <option value="Encerramento antecipado">Encerramento antecipado</option>
            </select>
            <input id="modal-reason-text" type="text" class="form-control" placeholder="Ou escreva um motivo personalizado..." />
          </div>
          <button type="button" id="btn-confirm-reject" class="btn btn-danger w-full">Confirmar</button>
        `,
        onMount: () => {
          document.getElementById('btn-confirm-reject').onclick = async () => {
            const motivo = document.getElementById('modal-reason-text').value.trim()
              || document.getElementById('modal-reason-preset').value;
            try {
              await window.API.post(`/api/v1/partner/store/orders/${id}/${action}/`, { motivo });
              window.UI.closeModal();
              window.UI.toast('Pedido atualizado.', 'warning');
              refreshKds();
            } catch (err) {
              window.UI.toast(err.message, 'error');
            }
          };
        },
      });
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-kds-tab]').forEach((btn) => {
      btn.onclick = () => {
        activeTab = btn.getAttribute('data-kds-tab');
        document.querySelectorAll('[data-kds-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        refreshKds();
      };
    });

    const audioBtn = document.getElementById('btn-kds-audio-toggle');
    if (audioBtn) {
      audioBtn.onclick = () => {
        window.AudioAlert.ensureContext();
        const nextMuted = !window.AudioAlert.isMuted();
        window.AudioAlert.setMuted(nextMuted);
        audioBtn.textContent = nextMuted ? '🔇 Som Silenciado' : '🔊 Som Ativo';
        updateCountsAndAudio();
      };
    }

    document.getElementById('btn-kds-refresh').onclick = refreshKds;

    // Desbloqueia Web Audio ao primeiro toque do operador
    document.body.addEventListener('click', () => window.AudioAlert.ensureContext(), { once: true });

    refreshKds();
    pollTimer = setInterval(() => {
      if (!document.hidden) refreshKds();
    }, 4000);
    slaTimer = setInterval(() => {
      if (!document.hidden) updateSlaCountdownsInPlace();
    }, 1000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refreshKds();
    });

    window.addEventListener('beforeunload', () => {
      if (pollTimer) clearInterval(pollTimer);
      if (slaTimer) clearInterval(slaTimer);
      window.AudioAlert?.stopKdsLoop();
    });
  });
})();
