/**
 * Portal do Cliente — Carrinho (/carrinho/)
 */
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('cart-root');
  if (!root) return;

  let currentCart = null;

  async function loadCart() {
    if (!window.Auth.isAuthenticated()) {
      root.innerHTML = window.UI.renderEmptyState(
        '🔒',
        'Inicie sessão para ver o seu carrinho',
        'Os seus itens selecionados ficam guardados na sua conta com segurança.',
        '<a href="/entrar/?next=/carrinho/" class="btn btn-primary">Entrar na Conta</a>'
      );
      return;
    }

    try {
      const cart = await window.API.get('/api/v1/cart/');
      currentCart = cart;
      renderCart(cart);
      window.refreshCustomerCartBadge(cart);
    } catch (err) {
      root.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar carrinho', err.message);
    }
  }

  function renderCart(cart) {
    const itens = cart?.itens || [];
    const clearBtn = document.getElementById('btn-clear-cart');
    if (itens.length === 0) {
      clearBtn?.classList.add('hidden');
      root.innerHTML = window.UI.renderEmptyState(
        '🛒',
        'O seu carrinho está vazio',
        'Escolha um restaurante e adicione os seus pratos favoritos.',
        '<a href="/" class="btn btn-primary">Explorar Restaurantes</a>'
      );
      return;
    }
    clearBtn?.classList.remove('hidden');

    root.innerHTML = `
      <div class="card mb-3 flex items-center justify-between flex-wrap gap-2">
        <div>
          <span class="text-xs text-muted">Loja selecionada (RN-040)</span>
          <div class="font-black" style="font-size:1.05rem;">🏪 ${window.UI.escapeHtml(cart.loja_nome || 'Restaurante')}</div>
        </div>
        <a href="/loja/${window.UI.escapeHtml(cart.loja_id)}/" class="btn btn-outline btn-sm">+ Adicionar Mais Itens</a>
      </div>

      <div class="flex-col gap-2 mb-3">
        ${itens.map((it) => {
          const ops = (it.opcoes || []).map((o) => `${o.nome}${o.preco_adicional > 0 ? ' (+' + window.UI.formatKwanza(o.preco_adicional) + ')' : ''}`).join(', ');
          return `
            <div class="card flex items-center justify-between gap-2 flex-wrap">
              <div style="flex:1;min-width:200px;">
                <div class="font-bold">${window.UI.escapeHtml(it.nome)}</div>
                ${ops ? `<div class="text-xs text-muted">${window.UI.escapeHtml(ops)}</div>` : ''}
                ${it.notas ? `<div class="text-xs text-muted">📝 ${window.UI.escapeHtml(it.notas)}</div>` : ''}
                <div class="font-black mt-1" style="color:var(--brand-primary);">${window.UI.formatKwanza(it.subtotal_item || (it.preco_unitario * it.quantidade))}</div>
              </div>
              <div class="flex items-center gap-2">
                <button type="button" class="btn btn-secondary btn-sm" data-qty-id="${window.UI.escapeHtml(it.item_id)}" data-new-qty="${it.quantidade - 1}">−</button>
                <strong style="min-width:22px;text-align:center;">${it.quantidade}</strong>
                <button type="button" class="btn btn-secondary btn-sm" data-qty-id="${window.UI.escapeHtml(it.item_id)}" data-new-qty="${it.quantidade + 1}" ${it.quantidade >= 20 ? 'disabled title="Limite máximo de 20 unidades (RN-042)"' : ''}>+</button>
                <button type="button" class="btn btn-danger btn-sm" data-del-id="${window.UI.escapeHtml(it.item_id)}">✕</button>
              </div>
            </div>
          `;
        }).join('')}
      </div>

      <div class="card mb-3">
        <div class="field" style="margin-bottom:0;">
          <label>Se algum artigo esgotar após o pedido (RN-063)</label>
          <select id="cart-sub-pref" class="select">
            <option value="SUBSTITUIR_EQUIVALENTE" ${cart.preferencia_substituicao_padrao === 'SUBSTITUIR_EQUIVALENTE' ? 'selected' : ''}>Substituir por artigo equivalente</option>
            <option value="REMOVER" ${cart.preferencia_substituicao_padrao === 'REMOVER' ? 'selected' : ''}>Remover artigo e recalcular total</option>
            <option value="CANCELAR_ITEM" ${cart.preferencia_substituicao_padrao === 'CANCELAR_ITEM' ? 'selected' : ''}>Contactar-me / Cancelar linha</option>
          </select>
        </div>
      </div>

      <div class="card card-lg">
        <div class="flex justify-between items-center mb-3">
          <span class="font-bold text-muted">Subtotal (${cart.total_itens || itens.length} itens)</span>
          <span class="font-black" style="font-size:1.35rem;color:var(--brand-primary);">${window.UI.formatKwanza(cart.subtotal || 0)}</span>
        </div>
        <a href="/checkout/" class="btn btn-primary btn-lg w-full">Avançar para o Checkout →</a>
      </div>
    `;

    root.querySelectorAll('[data-qty-id]').forEach((btn) => {
      btn.onclick = async () => {
        const itemId = btn.dataset.qtyId;
        const newQ = parseInt(btn.dataset.newQty, 10);
        const snapshot = currentCart ? JSON.parse(JSON.stringify(currentCart)) : null;

        // Optimistic UI imediato sem aguardar rede
        if (currentCart && Array.isArray(currentCart.itens)) {
          const nextItens = currentCart.itens
            .map((it) => {
              if (String(it.item_id) !== String(itemId)) return it;
              if (newQ <= 0) return null;
              const unit = Number(it.preco_unitario || 0);
              return { ...it, quantidade: newQ, subtotal_item: unit * newQ };
            })
            .filter(Boolean);
          const optCart = {
            ...currentCart,
            itens: nextItens,
            total_itens: nextItens.reduce((acc, i) => acc + Number(i.quantidade || 0), 0),
            subtotal: nextItens.reduce((acc, i) => acc + Number(i.subtotal_item || 0), 0),
          };
          currentCart = optCart;
          renderCart(optCart);
          window.refreshCustomerCartBadge(optCart);
        }

        try {
          const updated = newQ <= 0
            ? await window.API.delete(`/api/v1/cart/items/${itemId}/remove/`)
            : await window.API.patch(`/api/v1/cart/items/${itemId}/`, { quantidade: newQ });
          currentCart = updated;
          renderCart(updated);
          window.refreshCustomerCartBadge(updated);
        } catch (err) {
          if (snapshot) {
            currentCart = snapshot;
            renderCart(snapshot);
            window.refreshCustomerCartBadge(snapshot);
          }
          window.UI.toast(err.message, 'error');
        }
      };
    });

    root.querySelectorAll('[data-del-id]').forEach((btn) => {
      btn.onclick = async () => {
        const itemId = btn.dataset.delId;
        const snapshot = currentCart ? JSON.parse(JSON.stringify(currentCart)) : null;

        if (currentCart && Array.isArray(currentCart.itens)) {
          const nextItens = currentCart.itens.filter((it) => String(it.item_id) !== String(itemId));
          const optCart = {
            ...currentCart,
            itens: nextItens,
            total_itens: nextItens.reduce((acc, i) => acc + Number(i.quantidade || 0), 0),
            subtotal: nextItens.reduce((acc, i) => acc + Number(i.subtotal_item || 0), 0),
          };
          currentCart = optCart;
          renderCart(optCart);
          window.refreshCustomerCartBadge(optCart);
        }

        try {
          const updated = await window.API.delete(`/api/v1/cart/items/${itemId}/remove/`);
          currentCart = updated;
          renderCart(updated);
          window.refreshCustomerCartBadge(updated);
        } catch (err) {
          if (snapshot) {
            currentCart = snapshot;
            renderCart(snapshot);
            window.refreshCustomerCartBadge(snapshot);
          }
          window.UI.toast(err.message, 'error');
        }
      };
    });

    document.getElementById('cart-sub-pref')?.addEventListener('change', async (e) => {
      try {
        await window.API.post('/api/v1/cart/items/substitute-preference/', { preferencia: e.target.value });
        window.UI.toast('Preferência de substituição guardada.', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    });
  }

  document.getElementById('btn-clear-cart')?.addEventListener('click', async () => {
    const ok = await window.UI.confirmDialog({
      title: 'Limpar Carrinho?',
      message: 'Todos os artigos no carrinho serão removidos.',
      confirmLabel: 'Limpar',
      danger: true,
    });
    if (ok) {
      try {
        const cleared = await window.API.post('/api/v1/cart/clear/', {});
        currentCart = cleared;
        renderCart(cleared);
        window.refreshCustomerCartBadge(cleared);
        window.UI.toast('Carrinho esvaziado.', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    }
  });

  loadCart();
});
