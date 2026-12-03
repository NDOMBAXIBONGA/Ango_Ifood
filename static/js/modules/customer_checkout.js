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
      selectedMoradaId = matchedMorada ? matchedMorada.id : (moradas[0]?.id || null);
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
      }
      refreshPreview();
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
        const res = await window.API.post('/api/v1/orders/checkout/confirm/', {
          id_cotacao: preview.id_cotacao,
          metodo_pagamento_id: metodoPagamento,
        });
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
