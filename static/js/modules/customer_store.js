/**
 * Portal do Cliente — Vitrine Digital da Loja (5 Abas: Home/Vídeo, Cardápio, Sobre/Chef/Galeria, Reservas, Localização/Contacto)
 */
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('store-root');
  if (!root) return;
  const storeId = root.dataset.storeId;
  let storeData = null;
  let activeTab = 'home';

  async function loadStore() {
    try {
      storeData = await window.API.get(`/api/v1/catalog/stores/${storeId}/menu/`, { skipAuth: true });
      renderStore();
    } catch (err) {
      root.innerHTML = window.UI.renderEmptyState('⚠️', 'Não foi possível carregar a loja', err.message, '<a href="/" class="btn btn-primary">Voltar às Lojas</a>');
    }
  }

  function renderStore() {
    const v = storeData.vitrine || {};
    const home = v.identidade_home || {};
    const sobre = v.sobre_nos || {};
    const resCfg = v.config_reservas || {};
    const loc = v.localizacao_contacto || {};
    const heroImg = window.UI.resolveMediaUrl(home.hero_imagem_url) || 'https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?w=800&auto=format&fm=webp&q=75';
    const logoImg = window.UI.resolveMediaUrl(home.logo_url);
    const accentColor = /^#[0-9a-fA-F]{6}$/.test(home.cor_destaque_hex || '')
      ? home.cor_destaque_hex
      : '#FF7622';

    // Calcula contraste automático (texto escuro em cores claras como amarelo, branco em cores escuras)
    const rHex = parseInt(accentColor.slice(1, 3), 16);
    const gHex = parseInt(accentColor.slice(3, 5), 16);
    const bHex = parseInt(accentColor.slice(5, 7), 16);
    const luminance = (0.299 * rHex + 0.587 * gHex + 0.114 * bHex) / 255;
    const accentContrast = luminance > 0.62 ? '#181C2E' : '#FFFFFF';
    const accentSoft = `rgba(${rHex}, ${gHex}, ${bHex}, 0.16)`;

    ['--primary', '--primary-hover', '--brand-primary', '--brand-primary-hover', '--pwa-primary', '--pwa-primary-hover'].forEach((v) => {
      document.documentElement.style.setProperty(v, accentColor);
      document.body.style.setProperty(v, accentColor);
      root.style.setProperty(v, accentColor);
    });

    let dynStyle = document.getElementById('store-dynamic-accent-css');
    if (!dynStyle) {
      dynStyle = document.createElement('style');
      dynStyle.id = 'store-dynamic-accent-css';
      document.head.appendChild(dynStyle);
    }
    dynStyle.textContent = `
      #store-root .hero-banner-card {
        border-bottom: 6px solid ${accentColor} !important;
        box-shadow: 0 12px 30px rgba(${rHex}, ${gHex}, ${bHex}, 0.25) !important;
      }
      #store-root .btn-primary,
      #store-root .pwa-btn-primary {
        background: ${accentColor} !important;
        border-color: ${accentColor} !important;
        color: ${accentContrast} !important;
        box-shadow: 0 6px 16px rgba(${rHex}, ${gHex}, ${bHex}, 0.32) !important;
      }
      #store-root .tab-btn.active {
        border-bottom: 3px solid ${accentColor} !important;
        color: ${luminance > 0.7 ? '#181C2E' : accentColor} !important;
        background: ${accentSoft} !important;
        border-radius: 10px 10px 0 0;
        font-weight: 800;
      }
      #store-root .store-accent-price {
        color: ${luminance > 0.7 ? '#181C2E' : accentColor} !important;
        background: ${accentSoft};
        padding: 2px 8px;
        border-radius: 8px;
        display: inline-block;
      }
      #store-root .card-accent-top {
        border-top: 4px solid ${accentColor} !important;
      }
    `;
    const acceptsReservations = home.aceita_reservas !== false && resCfg.aceita_reservas !== false;
    const horarios = storeData.horarios || [];

    if (activeTab === 'reservas' && !acceptsReservations) {
      activeTab = 'home';
    }

    root.innerHTML = `
      <div class="hero-banner-card mb-3">
        <img src="${window.UI.escapeHtml(heroImg)}" alt="${window.UI.escapeHtml(storeData.nome_loja)}" width="800" height="240" decoding="async" fetchpriority="high" onerror="window.UI?.onImgError?.(this)" />
        <div class="hero-banner-overlay">
          <div class="flex items-center justify-between flex-wrap gap-2">
            <div class="flex items-center gap-3">
              ${logoImg ? `<img src="${window.UI.escapeHtml(logoImg)}" alt="Logo ${window.UI.escapeHtml(storeData.nome_loja)}" width="54" height="54" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:54px;height:54px;border-radius:12px;object-fit:cover;border:2px solid #fff;flex-shrink:0;" />` : ''}
              <div>
                <div class="flex items-center gap-2 mb-1">
                  <span class="badge ${storeData.is_aberta ? 'badge-success' : 'badge-danger'}">${storeData.is_aberta ? '🟢 Aberta Agora' : '🔴 Fechada'}</span>
                  <span class="badge badge-warning">★ ${window.UI.escapeHtml(storeData.score_reputacao || '5.00')}</span>
                </div>
                <h1 style="margin:0;font-size:1.65rem;font-weight:900;">${window.UI.escapeHtml(storeData.nome_loja)}</h1>
                <p style="margin:4px 0 0;opacity:0.9;font-size:0.9rem;">${window.UI.escapeHtml(home.slogan || storeData.morada_texto || '')}</p>
              </div>
            </div>
            <div class="flex gap-2">
              <button type="button" class="btn btn-primary" onclick="window.__switchStoreTab('menu')">🍽️ Ver Cardápio</button>
              ${acceptsReservations ? `<button type="button" class="btn btn-secondary" onclick="window.__switchStoreTab('reservas')">🪑 Reservar Mesa</button>` : ''}
            </div>
          </div>
        </div>
      </div>

      <div class="tabs-bar" id="store-tabs-bar">
        <button type="button" class="tab-btn ${activeTab === 'home' ? 'active' : ''}" data-tab="home">🏠 Início & Destaques</button>
        <button type="button" class="tab-btn ${activeTab === 'menu' ? 'active' : ''}" data-tab="menu">🍽️ Cardápio</button>
        <button type="button" class="tab-btn ${activeTab === 'sobre' ? 'active' : ''}" data-tab="sobre">👨‍🍳 Sobre Nós & Galeria</button>
        ${acceptsReservations ? `<button type="button" class="tab-btn ${activeTab === 'reservas' ? 'active' : ''}" data-tab="reservas">📅 Reservar Mesa</button>` : ''}
        <button type="button" class="tab-btn ${activeTab === 'contacto' ? 'active' : ''}" data-tab="contacto">📍 Localização & Contacto</button>
      </div>

      <div id="store-tab-content"></div>
    `;

    root.querySelectorAll('#store-tabs-bar .tab-btn').forEach((btn) => {
      btn.onclick = () => {
        activeTab = btn.dataset.tab;
        renderStore();
      };
    });
    window.__switchStoreTab = (t) => {
      activeTab = t;
      renderStore();
    };

    const content = document.getElementById('store-tab-content');
    if (activeTab === 'home') renderHomeTab(content, home);
    else if (activeTab === 'menu') renderMenuTab(content);
    else if (activeTab === 'sobre') renderSobreTab(content, sobre);
    else if (activeTab === 'reservas') renderReservasTab(content, resCfg);
    else if (activeTab === 'contacto') renderContactoTab(content, loc, horarios);
  }

  function renderHomeTab(container, home) {
    const destaques = home.pratos_destaque || [];
    const videoUrl = window.UI.resolveMediaUrl(home.hero_video_url);
    const acceptsRes = home.aceita_reservas !== false && (storeData.vitrine?.config_reservas?.aceita_reservas !== false);

    container.innerHTML = `
      ${home.aviso_destaque ? `<div class="card mb-3" style="background:var(--warning-bg);border-left:4px solid var(--warning);padding:12px 16px;"><strong>📢 Aviso:</strong> ${window.UI.escapeHtml(home.aviso_destaque)}</div>` : ''}
      <div class="grid-2">
        <div class="card">
          <h3 style="margin:0 0 8px;font-weight:800;">O Nosso Conceito</h3>
          <p class="text-sm text-muted" style="line-height:1.65;">${window.UI.escapeHtml(home.resumo_conceito || '')}</p>
          <div class="flex gap-2 mt-3 flex-wrap">
            <button type="button" class="btn btn-primary" onclick="window.__switchStoreTab('menu')">Fazer Pedido Online</button>
            ${acceptsRes ? `<button type="button" class="btn btn-secondary" onclick="window.__switchStoreTab('reservas')">Agendar Mesa</button>` : ''}
          </div>
        </div>
        ${videoUrl ? `
        <div class="card" style="padding:10px;">
          <video src="${window.UI.escapeHtml(videoUrl)}" controls playsinline preload="metadata" style="width:100%;max-height:240px;border-radius:12px;background:#000;"></video>
        </div>` : ''}
      </div>

      <h3 class="mt-4 mb-2" style="font-weight:900;">⭐ Pratos em Destaque</h3>
      ${destaques.length === 0
        ? window.UI.renderEmptyState('🍽️', 'Veja todos os pratos no Cardápio', 'Explore as categorias completas no separador Cardápio.', '<button type="button" class="btn btn-primary" onclick="window.__switchStoreTab(\'menu\')">Ir para o Cardápio</button>')
        : `<div class="grid-3">
            ${destaques.map((p) => `
              <div class="card" style="cursor:pointer;" onclick="window.__openItemFromId('${window.UI.escapeHtml(p.id)}')">
                ${p.midia_url ? `<img src="${window.UI.escapeHtml(window.UI.resolveMediaUrl(p.midia_url))}" alt="${window.UI.escapeHtml(p.titulo || 'Prato em destaque')}" width="400" height="150" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:100%;height:150px;object-fit:cover;border-radius:10px;margin-bottom:10px;" />` : ''}
                <div class="font-bold">${window.UI.escapeHtml(p.titulo)}</div>
                <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(p.subtitulo || '')}</div>
                <div class="font-black mt-2" style="color:var(--brand-primary);">${window.UI.formatKwanza(p.preco || 0)}</div>
              </div>
            `).join('')}
          </div>`
      }
    `;
  }

  function findItemById(id) {
    for (const cat of (storeData.categorias || [])) {
      for (const it of (cat.itens || [])) {
        if (String(it.id) === String(id)) return it;
      }
    }
    return null;
  }

  window.__openItemFromId = (id) => {
    const it = findItemById(id);
    if (it) openItemModal(it);
    else {
      activeTab = 'menu';
      renderStore();
    }
  };

  function renderMenuTab(container) {
    const cats = storeData.categorias || [];
    if (cats.length === 0) {
      container.innerHTML = window.UI.renderEmptyState('📋', 'Cardápio em atualização', 'Esta loja ainda está a adicionar artigos ao cardápio.');
      return;
    }

    container.innerHTML = `
      <div class="flex gap-2 items-center flex-wrap mb-3">
        <input type="search" id="menu-local-search" class="input" style="max-width:340px;" placeholder="Pesquisar no cardápio..." />
        <div class="chips-row">
          ${cats.map((c) => `<a href="#cat-${window.UI.escapeHtml(c.id)}" class="chip">${window.UI.escapeHtml(c.nome)} (${(c.itens || []).length})</a>`).join('')}
        </div>
      </div>
      <div id="menu-categories-list" class="flex-col gap-4"></div>
    `;

    const drawMenu = (filter = '') => {
      const q = filter.trim().toLowerCase();
      const target = document.getElementById('menu-categories-list');
      target.innerHTML = cats.map((cat) => {
        const items = (cat.itens || []).filter((it) =>
          !q || (it.nome || '').toLowerCase().includes(q) || (it.descricao || '').toLowerCase().includes(q)
        );
        if (items.length === 0) return '';
        return `
          <section id="cat-${window.UI.escapeHtml(cat.id)}">
            <h3 style="margin:0 0 10px;font-weight:900;">${window.UI.escapeHtml(cat.nome)}</h3>
            <div class="grid-2">
              ${items.map((it) => {
                const img = window.UI.resolveMediaUrl(it.imagem_url);
                const avail = it.is_disponivel !== false;
                const algs = (it.alergenos || []).map((a) => `<span class="badge badge-warning">${window.UI.escapeHtml(a)}</span>`).join(' ');
                return `
                  <div class="card menu-item-card" style="opacity:${avail ? '1' : '0.6'};" data-item-id="${window.UI.escapeHtml(it.id)}">
                    <div style="flex:1;">
                      <div class="flex items-center gap-1 flex-wrap">
                        <strong style="font-size:0.98rem;">${window.UI.escapeHtml(it.nome)}</strong>
                        ${!avail ? '<span class="badge badge-danger">ESGOTADO</span>' : ''}
                      </div>
                      <p class="text-xs text-muted" style="margin:4px 0 8px;">${window.UI.escapeHtml(it.descricao || '')}</p>
                      <div class="flex items-center gap-1 flex-wrap">${algs}</div>
                      <div class="font-black mt-2" style="color:var(--brand-primary);font-size:1.02rem;">${window.UI.formatKwanza(it.preco || 0)}</div>
                    </div>
                    ${img ? `<img src="${window.UI.escapeHtml(img)}" class="menu-item-thumb" alt="${window.UI.escapeHtml(it.nome)}" width="84" height="84" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" />` : '<div class="menu-item-thumb flex items-center justify-center">🍽️</div>'}
                  </div>
                `;
              }).join('')}
            </div>
          </section>
        `;
      }).join('') || window.UI.renderEmptyState('🔍', 'Sem resultados', 'Nenhum prato corresponde à pesquisa.');

      target.querySelectorAll('[data-item-id]').forEach((card) => {
        card.onclick = () => {
          const item = findItemById(card.dataset.itemId);
          if (item) openItemModal(item);
        };
      });
    };

    drawMenu();
    document.getElementById('menu-local-search')?.addEventListener('input', (e) => drawMenu(e.target.value));
  }

  function openItemModal(item) {
    if (item.is_disponivel === false) {
      window.UI.toast('RN-015: Este produto está temporariamente esgotado.', 'warning');
      return;
    }

    const grupos = item.grupos_opcoes || [];
    const img = window.UI.resolveMediaUrl(item.imagem_url);
    let qty = 1;

    const groupsHtml = grupos.map((g, gi) => {
      const isMulti = (g.maximo_escolhas || 1) > 1;
      const inputType = isMulti ? 'checkbox' : 'radio';
      const opcoes = g.opcoes || g.opcoes_grupo || [];
      return `
        <div class="card mb-2" style="background:var(--surface-alt);">
          <div class="flex justify-between items-center mb-2">
            <strong>${window.UI.escapeHtml(g.nome)}</strong>
            <span class="badge ${g.is_obrigatorio ? 'badge-danger' : 'badge-neutral'}">
              ${g.is_obrigatorio ? 'Obrigatório' : 'Opcional'} (máx. ${g.maximo_escolhas || 1})
            </span>
          </div>
          ${opcoes.map((op) => `
            <label class="flex justify-between items-center mb-1" style="cursor:pointer;padding:6px 0;">
              <span class="flex items-center gap-2 text-sm">
                <input type="${inputType}" name="grp-${gi}" value="${window.UI.escapeHtml(op.id)}" data-extra="${Number(op.preco_adicional || 0)}" ${op.is_disponivel === false ? 'disabled' : ''} />
                <span>${window.UI.escapeHtml(op.nome)} ${op.is_disponivel === false ? '(Esgotado)' : ''}</span>
              </span>
              <span class="text-xs font-bold">${op.preco_adicional > 0 ? '+' + window.UI.formatKwanza(op.preco_adicional) : 'Incluído'}</span>
            </label>
          `).join('')}
        </div>
      `;
    }).join('');

    window.UI.openModal({
      title: item.nome,
      bodyHtml: `
        ${storeData.is_aberta === false ? `<div class="card mb-2" style="background:rgba(239,68,68,.1);border-left:4px solid #dc2626;padding:10px 12px;font-size:0.82rem;color:#991b1b;"><strong>🔴 Loja fechada neste momento:</strong> Pode consultar os produtos e preços, mas não é possível comprar enquanto a loja estiver fechada.</div>` : ''}
        ${img ? `<img src="${window.UI.escapeHtml(img)}" alt="${window.UI.escapeHtml(item.nome)}" width="460" height="190" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:100%;height:190px;object-fit:cover;border-radius:14px;margin-bottom:12px;" />` : ''}
        <p class="text-sm text-muted" style="margin:0 0 12px;">${window.UI.escapeHtml(item.descricao || '')}</p>
        ${(item.alergenos || []).length ? `<div class="mb-2 flex gap-1 flex-wrap">${item.alergenos.map((a) => `<span class="badge badge-warning">⚠ ${window.UI.escapeHtml(a)}</span>`).join('')}</div>` : ''}
        ${groupsHtml}
        <div class="field mt-2">
          <label>Observações de Preparação (RN-045)</label>
          <textarea id="modal-item-notes" class="textarea" rows="2" placeholder="Ex.: Sem cebola, bem passado..."></textarea>
        </div>
        <div class="flex items-center justify-between gap-2 mt-3">
          <div class="flex items-center gap-2">
            <button type="button" class="btn btn-secondary btn-sm" id="modal-qty-minus">−</button>
            <strong id="modal-qty-val" style="min-width:24px;text-align:center;">1</strong>
            <button type="button" class="btn btn-secondary btn-sm" id="modal-qty-plus">+</button>
          </div>
          <button type="button" class="btn btn-primary btn-lg" id="modal-add-cart-btn" style="flex:1;" ${storeData.is_aberta === false ? 'disabled' : ''}>
            ${storeData.is_aberta === false ? '🔴 Loja Fechada — Indisponível' : `Adicionar • ${window.UI.formatKwanza(item.preco || 0)}`}
          </button>
        </div>
      `,
      onMount: (body) => {
        const calcTotal = () => {
          let extra = 0;
          body.querySelectorAll('input[data-extra]:checked').forEach((inp) => {
            extra += Number(inp.dataset.extra || 0);
          });
          const total = ((item.preco || 0) + extra) * qty;
          if (storeData.is_aberta === false) return;
          body.querySelector('#modal-add-cart-btn').textContent = `Adicionar • ${window.UI.formatKwanza(total)}`;
        };
        grupos.forEach((g, gi) => {
          const maxAllowed = Number(g.maximo_escolhas || 0);
          body.querySelectorAll(`input[name="grp-${gi}"]`).forEach((inp) => {
            inp.addEventListener('change', () => {
              if (maxAllowed > 0 && inp.type === 'checkbox') {
                const checkedCount = body.querySelectorAll(`input[name="grp-${gi}"]:checked`).length;
                if (checkedCount > maxAllowed) {
                  inp.checked = false;
                  window.UI.toast(`O grupo '${g.nome}' permite no máximo ${maxAllowed} opção(ões).`, 'warning');
                }
              }
              calcTotal();
            });
          });
        });
        body.querySelector('#modal-qty-minus').onclick = () => {
          if (qty > 1) { qty -= 1; body.querySelector('#modal-qty-val').textContent = qty; calcTotal(); }
        };
        body.querySelector('#modal-qty-plus').onclick = () => {
          if (qty < 20) { qty += 1; body.querySelector('#modal-qty-val').textContent = qty; calcTotal(); }
        };
        body.querySelector('#modal-add-cart-btn').onclick = async () => {
          if (storeData.is_aberta === false) {
            window.UI.toast('Esta loja está fechada neste momento e não aceita pedidos.', 'warning');
            return;
          }
          if (!window.Auth.requireAuth({ reason: 'Inicie sessão para adicionar artigos ao seu carrinho.' })) {
            return;
          }
          for (let gi = 0; gi < grupos.length; gi += 1) {
            const g = grupos[gi];
            const minReq = Math.max(g.is_obrigatorio ? 1 : 0, Number(g.minimo_escolhas || 0));
            const maxAllowed = Number(g.maximo_escolhas || 0);
            const checkedCount = body.querySelectorAll(`input[name="grp-${gi}"]:checked`).length;
            if (minReq > 0 && checkedCount < minReq) {
              window.UI.toast(`Selecione pelo menos ${minReq} opção(ões) em '${g.nome}'.`, 'warning');
              return;
            }
            if (maxAllowed > 0 && checkedCount > maxAllowed) {
              window.UI.toast(`O grupo '${g.nome}' permite no máximo ${maxAllowed} opção(ões).`, 'warning');
              return;
            }
          }

          const opcoesIds = Array.from(body.querySelectorAll('input[data-extra]:checked')).map((i) => i.value);
          const notas = body.querySelector('#modal-item-notes').value.trim();

          const addBtn = body.querySelector('#modal-add-cart-btn');
          if (addBtn?.disabled) return;
          const prevTxt = addBtn?.textContent || '';
          const desktopBadge = document.getElementById('desktop-cart-count');
          const prevCount = Number(desktopBadge?.textContent || 0);
          if (addBtn) {
            addBtn.disabled = true;
            addBtn.textContent = 'A adicionar...';
          }
          // Optimistic UI: atualiza badge imediatamente
          window.refreshCustomerCartBadge(prevCount + qty);

          const sendAdd = async (replaceCart = false) => {
            return window.API.post('/api/v1/cart/items/', {
              item_id: item.id,
              quantidade: qty,
              opcoes: opcoesIds,
              notas,
              substituir_carrinho_existente: replaceCart,
            });
          };

          try {
            const cartAtualizado = await sendAdd(false);
            window.UI.closeModal();
            window.UI.toast(`${item.nome} adicionado ao carrinho!`, 'success');
            window.refreshCustomerCartBadge(cartAtualizado);
          } catch (err) {
            window.refreshCustomerCartBadge(prevCount);
            const errCode = Array.isArray(err.data?.codigo) ? err.data.codigo[0] : err.data?.codigo;
            const errType = Array.isArray(err.data?.erro) ? err.data.erro[0] : err.data?.erro;
            if (err.data && (errCode === 'STORE_CONFLICT' || errType === 'RN-040_LOJA_DIFERENTE')) {
              const ok = await window.UI.confirmDialog({
                title: 'Substituir Carrinho?',
                message: (Array.isArray(err.data.mensagem) ? err.data.mensagem[0] : err.data.mensagem) || 'O seu carrinho tem itens de outra loja. Deseja limpar e adicionar este artigo?',
                confirmLabel: 'Sim, Substituir',
              });
              if (ok) {
                const cartNovo = await sendAdd(true);
                window.UI.closeModal();
                window.UI.toast(`${item.nome} adicionado ao novo carrinho!`, 'success');
                window.refreshCustomerCartBadge(cartNovo);
              }
            } else {
              window.UI.toast(err.message, 'error');
              if (addBtn) {
                addBtn.disabled = false;
                addBtn.textContent = prevTxt;
              }
            }
          }
        };
      },
    });
  }

  function renderSobreTab(container, sobre) {
    const galeria = sobre.galeria_midia || [];
    const chefImg = window.UI.resolveMediaUrl(sobre.chef_foto_url);

    container.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <h3 style="margin:0 0 8px;font-weight:900;">${window.UI.escapeHtml(sobre.titulo_historia || 'A Nossa História')}</h3>
          <p class="text-sm text-muted">${window.UI.escapeHtml(sobre.historia_restaurante || sobre.historia || '')}</p>
          <h4 class="mt-3 mb-1">🌾 Origem dos Ingredientes</h4>
          <p class="text-sm text-muted">${window.UI.escapeHtml(sobre.origem_pratos || '')}</p>
          <h4 class="mt-3 mb-1">✨ Filosofia da Equipa</h4>
          <p class="text-sm text-muted">${window.UI.escapeHtml(sobre.filosofia_equipa || '')}</p>
        </div>

        <div class="card">
          <h3 style="margin:0 0 12px;font-weight:900;">👨‍🍳 Curadoria Gastronómica</h3>
          <div class="flex items-center gap-3 mb-2">
            ${chefImg ? `<img src="${window.UI.escapeHtml(chefImg)}" alt="${window.UI.escapeHtml(sobre.chef_nome || 'Chef Executivo')}" width="76" height="76" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:76px;height:76px;border-radius:50%;object-fit:cover;" />` : ''}
            <div>
              <div class="font-black">${window.UI.escapeHtml(sobre.chef_nome || 'Chef Executivo')}</div>
              <div class="text-xs text-muted">${window.UI.escapeHtml(sobre.chef_titulo || '')}</div>
            </div>
          </div>
          <p class="text-sm text-muted">${window.UI.escapeHtml(sobre.chef_biografia || '')}</p>
        </div>
      </div>

      <h3 class="mt-4 mb-2" style="font-weight:900;">📸 Galeria Multimédia</h3>
      <div class="gallery-grid">
        ${galeria.map((g) => {
          const url = window.UI.escapeHtml(window.UI.resolveMediaUrl(g.url));
          if (g.tipo === 'video') {
            return `<div class="gallery-tile"><video controls preload="metadata"><source src="${url}" type="video/mp4" /></video><div class="text-xs p-2" style="padding:6px;">${window.UI.escapeHtml(g.legenda || '')}</div></div>`;
          }
          return `<div class="gallery-tile" data-open-url="${url}" style="cursor:pointer;"><img src="${url}" alt="${window.UI.escapeHtml(g.legenda || 'Galeria')}" width="200" height="130" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" /><div class="text-xs" style="padding:6px;">${window.UI.escapeHtml(g.legenda || '')}</div></div>`;
        }).join('')}
      </div>
    `;
    container.querySelectorAll('[data-open-url]').forEach((tile) => {
      tile.addEventListener('click', () => {
        const targetUrl = tile.dataset.openUrl || '';
        if (/^(https?:\/\/|\/)/i.test(targetUrl)) {
          window.open(targetUrl, '_blank', 'noopener,noreferrer');
        }
      });
    });
  }

  function renderReservasTab(container, resCfg) {
    const user = window.Auth.getUser() || {};
    const zonas = resCfg.zonas_disponiveis || ['Salão Principal Climatizado'];
    const horarios = resCfg.horarios_disponiveis || ['12:30', '19:30', '20:30'];
    const today = new Date().toISOString().slice(0, 10);

    container.innerHTML = `
      <div class="card" style="max-width:620px;">
        <h3 style="margin:0 0 6px;font-weight:900;">Agendar Mesa Online</h3>
        <p class="text-xs text-muted mb-3">${window.UI.escapeHtml(resCfg.politica_reserva || '')}</p>
        <form id="store-reservation-form">
          <div class="grid-2">
            <div class="field">
              <label>Nome *</label>
              <input id="res-nome" type="text" class="input" value="${window.UI.escapeHtml(user.nome || '')}" required />
            </div>
            <div class="field">
              <label>Telemóvel *</label>
              <input id="res-tel" type="tel" class="input" value="${window.UI.escapeHtml(user.telemovel || '+244')}" required />
            </div>
          </div>
          <div class="grid-3">
            <div class="field">
              <label>Data *</label>
              <input id="res-data" type="date" class="input" value="${today}" required />
            </div>
            <div class="field">
              <label>Horário *</label>
              <select id="res-hora" class="select">
                ${horarios.map((h) => `<option value="${window.UI.escapeHtml(h)}">${window.UI.escapeHtml(h)}</option>`).join('')}
              </select>
            </div>
            <div class="field">
              <label>Pessoas (máx. ${resCfg.capacidade_maxima_pessoas || 20})</label>
              <input id="res-pessoas" type="number" class="input" min="1" max="${resCfg.capacidade_maxima_pessoas || 20}" value="2" />
            </div>
          </div>
          <div class="field">
            <label>Zona Preferida</label>
            <select id="res-zona" class="select">
              ${zonas.map((z) => `<option value="${window.UI.escapeHtml(z)}">${window.UI.escapeHtml(z)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label>Notas Especiais</label>
            <input id="res-notas" type="text" class="input" placeholder="Aniversário, cadeira de bebé, alergias..." />
          </div>
          <button type="submit" class="btn btn-primary btn-lg w-full">Confirmar Reserva de Mesa</button>
        </form>
      </div>
    `;

    document.getElementById('store-reservation-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await window.API.post(`/api/v1/catalog/stores/${storeId}/reservations/`, {
          nome_cliente: document.getElementById('res-nome').value.trim(),
          telefone_cliente: document.getElementById('res-tel').value.trim(),
          email_cliente: user.email || '',
          data_reserva: document.getElementById('res-data').value,
          horario: document.getElementById('res-hora').value,
          numero_pessoas: parseInt(document.getElementById('res-pessoas').value || '2', 10),
          zona_preferida: document.getElementById('res-zona').value,
          notas_especiais: document.getElementById('res-notas').value.trim(),
        }, { skipAuth: !window.Auth.isAuthenticated() });
        window.UI.toast(res.mensagem || 'Reserva confirmada!', 'success');
        e.target.reset();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    });
  }

  function renderContactoTab(container, loc, horarios) {
    const lat = Number(loc.latitude || -8.8368);
    const lng = Number(loc.longitude || 13.2343);
    const dias = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];

    container.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <h3 style="margin:0 0 10px;font-weight:900;">Localização & Contactos</h3>
          <div id="store-contact-map" class="map-box mb-2" style="height:220px;"></div>
          <p class="text-sm"><strong>Morada:</strong> ${window.UI.escapeHtml(loc.morada_completa || storeData.morada_texto || '')}</p>
          <p class="text-xs text-muted">${window.UI.escapeHtml(loc.ponto_referencia || '')}</p>
          <div class="flex gap-2 flex-wrap mt-2">
            ${loc.telefone_principal ? `<a href="tel:${window.UI.escapeHtml(loc.telefone_principal)}" class="btn btn-secondary btn-sm">📞 Ligar</a>` : ''}
            ${loc.whatsapp ? `<a href="https://wa.me/${window.UI.escapeHtml(loc.whatsapp.replace(/\D/g, ''))}" target="_blank" class="btn btn-success btn-sm">💬 WhatsApp</a>` : ''}
            <a href="https://www.google.com/maps/search/?api=1&query=${lat},${lng}" target="_blank" class="btn btn-outline btn-sm">🗺️ Abrir Mapa</a>
          </div>
          <h4 class="mt-3 mb-1">Horários de Funcionamento</h4>
          <div class="text-xs text-muted">
            ${horarios.map((h) => `<div><strong>${dias[h.dia_semana] || 'Dia'}:</strong> ${window.UI.escapeHtml((h.hora_abertura || '').slice(0, 5))} – ${window.UI.escapeHtml((h.hora_fecho || '').slice(0, 5))} ${h.is_pausa_temporaria ? '(Pausa)' : ''}</div>`).join('') || 'Consulte horários na página principal.'}
          </div>
        </div>

        <div class="card">
          <h3 style="margin:0 0 10px;font-weight:900;">Enviar Mensagem ao Restaurante</h3>
          <form id="store-message-form">
            <div class="field">
              <label>O Seu Nome *</label>
              <input id="msg-nome" type="text" class="input" required />
            </div>
            <div class="field">
              <label>Contacto (Telemóvel/E-mail)</label>
              <input id="msg-contacto" type="text" class="input" />
            </div>
            <div class="field">
              <label>Assunto</label>
              <input id="msg-assunto" type="text" class="input" value="Dúvida / Sugestão" />
            </div>
            <div class="field">
              <label>Mensagem *</label>
              <textarea id="msg-texto" class="textarea" rows="4" required></textarea>
            </div>
            <button type="submit" class="btn btn-primary w-full">Enviar Mensagem Direta</button>
          </form>
        </div>
      </div>
    `;

    const map = window.MapHelper.createMap('store-contact-map', lat, lng, 15);
    if (map && window.L) {
      window.L.marker([lat, lng], { icon: window.MapHelper.divIcon('🏪', '#EA1D2C') }).addTo(map);
    }

    document.getElementById('store-message-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await window.API.post(`/api/v1/catalog/stores/${storeId}/messages/`, {
          nome: document.getElementById('msg-nome').value.trim(),
          contacto: document.getElementById('msg-contacto').value.trim(),
          assunto: document.getElementById('msg-assunto').value.trim(),
          mensagem: document.getElementById('msg-texto').value.trim(),
        }, { skipAuth: !window.Auth.isAuthenticated() });
        window.UI.toast(res.mensagem || 'Mensagem enviada!', 'success');
        e.target.reset();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    });
  }

  loadStore();
});
