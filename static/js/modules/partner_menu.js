/**
 * Gestão Completa de Cardápio do Parceiro (Categorias + Produtos + Upload Canvas + Alergénios)
 */
(() => {
  const ALLERGENS = ['Glúten', 'Lactose', 'Amendoim', 'Frutos do Mar', 'Peixe', 'Ovos', 'Soja', 'Picante'];
  let categories = [];
  let items = [];
  let selectedCatId = 'ALL';

  async function loadCatalog() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [catRes, itemRes] = await Promise.all([
        window.API.get('/api/v1/partner/catalog/categories/'),
        window.API.get('/api/v1/partner/catalog/items/'),
      ]);
      categories = Array.isArray(catRes) ? catRes : (catRes?.results || []);
      items = Array.isArray(itemRes) ? itemRes : (itemRes?.results || []);
      renderCategories();
      renderItems();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function renderCategories() {
    const bar = document.getElementById('menu-categories-bar');
    if (!bar) return;
    bar.innerHTML = `
      <button type="button" class="chip ${selectedCatId === 'ALL' ? 'active' : ''}" data-cat="ALL">Todas (${items.length})</button>
      ${categories.map((c) => `
        <span class="chip ${String(selectedCatId) === String(c.id) ? 'active' : ''}" style="display:inline-flex;gap:6px;align-items:center;">
          <span data-cat="${window.UI.escapeHtml(c.id)}" style="cursor:pointer;">${window.UI.escapeHtml(c.nome)} (${c.total_itens || 0})</span>
          <button type="button" data-edit-cat="${window.UI.escapeHtml(c.id)}" title="Editar categoria" style="border:none;background:none;color:inherit;cursor:pointer;font-size:0.75rem;">✏️</button>
          <button type="button" data-del-cat="${window.UI.escapeHtml(c.id)}" title="Remover categoria" style="border:none;background:none;color:var(--danger);cursor:pointer;font-weight:900;">×</button>
        </span>
      `).join('')}
    `;
    bar.querySelectorAll('[data-cat]').forEach((el) => {
      el.onclick = () => {
        selectedCatId = el.getAttribute('data-cat');
        renderCategories();
        renderItems();
      };
    });
    bar.querySelectorAll('[data-edit-cat]').forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const cat = categories.find((x) => String(x.id) === btn.getAttribute('data-edit-cat'));
        if (cat) openCategoryModal(cat);
      };
    });
    bar.querySelectorAll('[data-del-cat]').forEach((btn) => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const id = btn.getAttribute('data-del-cat');
        const ok = await window.UI.confirmDialog({
          title: 'Eliminar Categoria',
          message: 'Deseja eliminar esta categoria do cardápio?',
          danger: true,
        });
        if (!ok) return;
        try {
          await window.API.delete(`/api/v1/partner/catalog/categories/${id}/`);
          window.UI.toast('Categoria eliminada.', 'success');
          if (String(selectedCatId) === String(id)) selectedCatId = 'ALL';
          loadCatalog();
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      };
    });
  }

  function renderItems() {
    const grid = document.getElementById('menu-items-grid');
    if (!grid) return;
    const q = (document.getElementById('menu-search')?.value || '').trim().toLowerCase();
    const avail = document.getElementById('menu-avail-filter')?.value || 'ALL';

    const filtered = items.filter((it) => {
      if (selectedCatId !== 'ALL' && String(it.categoria) !== String(selectedCatId)) return false;
      if (avail === 'AVAILABLE' && !it.is_disponivel) return false;
      if (avail === 'PAUSED' && it.is_disponivel) return false;
      if (q && !(it.nome || '').toLowerCase().includes(q) && !(it.descricao || '').toLowerCase().includes(q)) return false;
      return true;
    });

    if (!filtered.length) {
      grid.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">
        <div class="empty-state-icon">🍽️</div>
        <div class="font-bold">Nenhum produto encontrado</div>
        <div class="text-sm text-muted">Adicione categorias e produtos no botão "+ Novo Produto".</div>
      </div>`;
      return;
    }

    grid.innerHTML = filtered.map((it) => {
      const precoCentimos = Number(it.preco || 0);
      const allergens = Array.isArray(it.alergenos) ? it.alergenos : [];
      return `
        <article class="card flex-col justify-between">
          <div>
            ${it.imagem_url ? `<img src="${window.UI.escapeHtml(window.UI.resolveMediaUrl(it.imagem_url))}" alt="${window.UI.escapeHtml(it.nome)}" width="320" height="140" loading="lazy" decoding="async" onerror="window.UI?.onImgError?.(this)" style="width:100%;height:140px;object-fit:cover;border-radius:10px;margin-bottom:10px;" />` : ''}
            <div class="flex justify-between items-start gap-2">
              <strong class="text-base">${window.UI.escapeHtml(it.nome)}</strong>
              <span class="badge ${it.is_disponivel ? 'badge-success' : 'badge-danger'}">${it.is_disponivel ? 'Disponível' : 'Esgotado'}</span>
            </div>
            <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(it.categoria_nome || '')}</div>
            <p class="text-xs text-muted mt-2" style="margin-bottom:8px;">${window.UI.escapeHtml(it.descricao || '')}</p>
            ${allergens.length ? `<div class="chips-row mb-2">${allergens.map((a) => `<span class="badge badge-warning">${window.UI.escapeHtml(a)}</span>`).join('')}</div>` : ''}
            <div class="font-extrabold text-primary mb-3">${window.UI.formatKwanza(precoCentimos)}</div>
          </div>

          <div class="flex gap-1" style="flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary btn-sm flex-1" data-toggle-avail="${window.UI.escapeHtml(it.id)}">${it.is_disponivel ? 'Pausar' : 'Ativar'}</button>
            <button type="button" class="btn btn-secondary btn-sm" data-toggle-star="${window.UI.escapeHtml(it.id)}" title="Destaque na loja">${it.is_destaque ? '⭐' : '☆'}</button>
            <button type="button" class="btn btn-secondary btn-sm" data-edit-item="${window.UI.escapeHtml(it.id)}">✏️</button>
            <button type="button" class="btn btn-danger btn-sm" data-del-item="${window.UI.escapeHtml(it.id)}">🗑️</button>
          </div>
        </article>
      `;
    }).join('');

    grid.querySelectorAll('[data-toggle-avail]').forEach((b) => {
      b.onclick = async () => {
        const it = items.find((x) => String(x.id) === b.getAttribute('data-toggle-avail'));
        if (!it) return;
        try {
          await window.API.patch(`/api/v1/partner/catalog/items/${it.id}/availability/`, { is_disponivel: !it.is_disponivel });
          loadCatalog();
        } catch (err) { window.UI.toast(err.message, 'error'); }
      };
    });

    grid.querySelectorAll('[data-toggle-star]').forEach((b) => {
      b.onclick = async () => {
        const it = items.find((x) => String(x.id) === b.getAttribute('data-toggle-star'));
        if (!it) return;
        try {
          await window.API.patch(`/api/v1/partner/catalog/items/${it.id}/highlight/`, { is_destaque: !it.is_destaque });
          loadCatalog();
        } catch (err) { window.UI.toast(err.message, 'error'); }
      };
    });

    grid.querySelectorAll('[data-edit-item]').forEach((b) => {
      b.onclick = () => {
        const it = items.find((x) => String(x.id) === b.getAttribute('data-edit-item'));
        if (it) openItemModal(it);
      };
    });

    grid.querySelectorAll('[data-del-item]').forEach((b) => {
      b.onclick = async () => {
        const id = b.getAttribute('data-del-item');
        const ok = await window.UI.confirmDialog({
          title: 'Remover Produto',
          message: 'Tem certeza que deseja remover este item do cardápio?',
          danger: true,
        });
        if (!ok) return;
        try {
          await window.API.delete(`/api/v1/partner/catalog/items/${id}/`);
          window.UI.toast('Produto removido.', 'success');
          loadCatalog();
        } catch (err) { window.UI.toast(err.message, 'error'); }
      };
    });
  }

  function openCategoryModal(existingCat = null) {
    window.UI.openModal({
      title: existingCat ? 'Editar Categoria do Cardápio' : 'Nova Categoria do Cardápio',
      bodyHtml: `
        <form id="cat-modal-form">
          <div class="form-group">
            <label class="form-label">Nome da Categoria *</label>
            <input id="cat-nome" type="text" class="form-control" value="${window.UI.escapeHtml(existingCat?.nome || '')}" placeholder="Ex: Grelhados, Sobremesas, Bebidas" required />
          </div>
          <div class="form-group">
            <label class="form-label">Ordem de Exibição</label>
            <input id="cat-ordem" type="number" min="0" value="${existingCat ? (existingCat.ordem_exibicao ?? 0) : (categories.length + 1)}" class="form-control" />
          </div>
          <button type="submit" class="btn btn-primary w-full">${existingCat ? 'Guardar Categoria' : 'Criar Categoria'}</button>
        </form>
      `,
      onMount: () => {
        document.getElementById('cat-modal-form').onsubmit = async (e) => {
          e.preventDefault();
          const body = {
            nome: document.getElementById('cat-nome').value.trim(),
            ordem_exibicao: Number(document.getElementById('cat-ordem').value || 0),
          };
          try {
            if (existingCat) {
              await window.API.patch(`/api/v1/partner/catalog/categories/${existingCat.id}/`, body);
              window.UI.toast('Categoria atualizada!', 'success');
            } else {
              await window.API.post('/api/v1/partner/catalog/categories/', body);
              window.UI.toast('Categoria criada!', 'success');
            }
            window.UI.closeModal();
            loadCatalog();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };
      },
    });
  }

  function openItemModal(existing = null) {
    if (!categories.length) {
      window.UI.toast('Crie primeiro uma categoria de cardápio.', 'warning');
      openCategoryModal(null);
      return;
    }
    const selAllergens = new Set(Array.isArray(existing?.alergenos) ? existing.alergenos : []);
    const gruposOpcoes = Array.isArray(existing?.grupos_opcoes)
      ? existing.grupos_opcoes.map((g) => ({
          ...(g.id ? { id: g.id } : {}),
          nome: g.nome || '',
          is_obrigatorio: Boolean(g.is_obrigatorio),
          minimo_escolhas: Number(g.minimo_escolhas || 0),
          maximo_escolhas: Math.max(1, Number(g.maximo_escolhas || 1)),
          opcoes: Array.isArray(g.opcoes)
            ? g.opcoes.map((op) => ({
                ...(op.id ? { id: op.id } : {}),
                nome: op.nome || '',
                preco_adicional_kz: Number(op.preco_adicional || 0) / 100,
                is_disponivel: op.is_disponivel !== false,
              }))
            : [],
        }))
      : [];

    window.UI.openModal({
      title: existing ? 'Editar Produto' : 'Novo Produto no Cardápio',
      large: true,
      bodyHtml: `
        <form id="item-modal-form">
          <div class="grid-2">
            <div class="form-group">
              <label class="form-label">Nome do Produto *</label>
              <input id="item-nome" type="text" class="form-control" value="${window.UI.escapeHtml(existing?.nome || '')}" required />
            </div>
            <div class="form-group">
              <label class="form-label">Categoria *</label>
              <select id="item-cat" class="form-control" required>
                ${categories.map((c) => `<option value="${window.UI.escapeHtml(c.id)}" ${String(existing?.categoria) === String(c.id) ? 'selected' : ''}>${window.UI.escapeHtml(c.nome)}</option>`).join('')}
              </select>
            </div>
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label class="form-label">Preço (Kz) *</label>
              <input id="item-preco" type="number" min="1" step="0.01" class="form-control" value="${existing ? (Number(existing.preco || 0) / 100).toFixed(2) : ''}" required />
            </div>
            <div class="form-group">
              <label class="form-label">Foto do Prato (Upload)</label>
              <input id="item-img-file" type="file" accept="image/*" class="form-control" />
              <input id="item-img-url" type="text" class="form-control mt-2" placeholder="Ou URL da imagem" value="${window.UI.escapeHtml(existing?.imagem_url || '')}" />
            </div>
          </div>
          <div class="form-group">
            <label class="form-label">Descrição &amp; Acompanhamentos</label>
            <textarea id="item-desc" rows="2" class="form-control">${window.UI.escapeHtml(existing?.descricao || '')}</textarea>
          </div>
          <div class="form-group">
            <label class="form-label">Alergénios</label>
            <div class="allergen-grid" id="item-allergens-grid">
              ${ALLERGENS.map((a) => `<button type="button" class="allergen-pill ${selAllergens.has(a) ? 'selected' : ''}" data-allergen="${a}">${a}</button>`).join('')}
            </div>
          </div>

          <div class="form-group">
            <div class="flex justify-between items-center mb-2">
              <label class="form-label" style="margin:0;">Personalizações &amp; Extras (RN-014)</label>
              <button type="button" id="btn-add-opt-group" class="btn btn-secondary btn-sm">+ Adicionar Grupo de Opções</button>
            </div>
            <div id="item-option-groups-list" class="flex-col gap-2"></div>
          </div>

          <button type="submit" class="btn btn-primary btn-lg w-full">${existing ? 'Guardar Alterações' : 'Adicionar ao Cardápio'}</button>
        </form>
      `,
      onMount: (root) => {
        const renderOptionGroups = () => {
          const listHost = root.querySelector('#item-option-groups-list');
          if (!listHost) return;
          if (!gruposOpcoes.length) {
            listHost.innerHTML = '<div class="text-xs text-muted">Sem grupos de personalização (opcional — ex.: Acompanhamentos, Molhos, Extras).</div>';
            return;
          }
          listHost.innerHTML = gruposOpcoes.map((g, gi) => `
            <div class="card" style="padding:12px;background:var(--surface-alt);" data-grp-idx="${gi}">
              <div class="flex justify-between items-center gap-2 mb-2" style="flex-wrap:wrap;">
                <input type="text" class="form-control" style="flex:1;min-width:160px;" placeholder="Nome do Grupo (ex.: Extras)" value="${window.UI.escapeHtml(g.nome)}" data-grp-field="nome" data-gi="${gi}" />
                <label class="flex items-center gap-1 text-xs font-bold" style="cursor:pointer;">
                  <input type="checkbox" ${g.is_obrigatorio ? 'checked' : ''} data-grp-field="is_obrigatorio" data-gi="${gi}" />
                  Obrigatório
                </label>
                <div class="flex items-center gap-1 text-xs">
                  <span>Mín:</span>
                  <input type="number" min="0" max="20" class="form-control" style="width:60px;padding:4px 6px;" value="${g.minimo_escolhas}" data-grp-field="minimo_escolhas" data-gi="${gi}" />
                  <span>Máx:</span>
                  <input type="number" min="1" max="20" class="form-control" style="width:60px;padding:4px 6px;" value="${g.maximo_escolhas}" data-grp-field="maximo_escolhas" data-gi="${gi}" />
                </div>
                <button type="button" class="btn btn-danger btn-sm" data-del-grp="${gi}" title="Remover grupo">🗑️</button>
              </div>
              <div class="flex-col gap-1">
                ${(g.opcoes || []).map((op, oi) => `
                  <div class="flex items-center gap-2" style="flex-wrap:wrap;">
                    <input type="text" class="form-control" style="flex:1;min-width:140px;padding:6px 8px;" placeholder="Nome da opção (ex.: Queijo Extra)" value="${window.UI.escapeHtml(op.nome)}" data-op-field="nome" data-gi="${gi}" data-oi="${oi}" />
                    <input type="number" min="0" step="0.01" class="form-control" style="width:110px;padding:6px 8px;" placeholder="+ Kz" value="${op.preco_adicional_kz}" data-op-field="preco_adicional_kz" data-gi="${gi}" data-oi="${oi}" />
                    <label class="flex items-center gap-1 text-xs" style="cursor:pointer;">
                      <input type="checkbox" ${op.is_disponivel !== false ? 'checked' : ''} data-op-field="is_disponivel" data-gi="${gi}" data-oi="${oi}" />
                      Disp.
                    </label>
                    <button type="button" class="btn btn-secondary btn-sm" data-del-op="${gi}:${oi}" title="Remover opção">✕</button>
                  </div>
                `).join('')}
                <div>
                  <button type="button" class="btn btn-secondary btn-sm mt-1" data-add-op="${gi}">+ Adicionar Opção</button>
                </div>
              </div>
            </div>
          `).join('');

          listHost.querySelectorAll('[data-grp-field]').forEach((el) => {
            el.oninput = el.onchange = () => {
              const gi = Number(el.getAttribute('data-gi'));
              const field = el.getAttribute('data-grp-field');
              if (field === 'is_obrigatorio') {
                gruposOpcoes[gi][field] = el.checked;
                if (el.checked && gruposOpcoes[gi].minimo_escolhas < 1) {
                  gruposOpcoes[gi].minimo_escolhas = 1;
                }
              } else if (field === 'minimo_escolhas' || field === 'maximo_escolhas') {
                gruposOpcoes[gi][field] = Number(el.value || 0);
              } else {
                gruposOpcoes[gi][field] = el.value;
              }
            };
          });
          listHost.querySelectorAll('[data-op-field]').forEach((el) => {
            el.oninput = el.onchange = () => {
              const gi = Number(el.getAttribute('data-gi'));
              const oi = Number(el.getAttribute('data-oi'));
              const field = el.getAttribute('data-op-field');
              if (field === 'is_disponivel') {
                gruposOpcoes[gi].opcoes[oi][field] = el.checked;
              } else if (field === 'preco_adicional_kz') {
                gruposOpcoes[gi].opcoes[oi][field] = Number(el.value || 0);
              } else {
                gruposOpcoes[gi].opcoes[oi][field] = el.value;
              }
            };
          });
          listHost.querySelectorAll('[data-del-grp]').forEach((btn) => {
            btn.onclick = () => {
              gruposOpcoes.splice(Number(btn.getAttribute('data-del-grp')), 1);
              renderOptionGroups();
            };
          });
          listHost.querySelectorAll('[data-add-op]').forEach((btn) => {
            btn.onclick = () => {
              const gi = Number(btn.getAttribute('data-add-op'));
              gruposOpcoes[gi].opcoes.push({ nome: '', preco_adicional_kz: 0, is_disponivel: true });
              renderOptionGroups();
            };
          });
          listHost.querySelectorAll('[data-del-op]').forEach((btn) => {
            btn.onclick = () => {
              const [gi, oi] = btn.getAttribute('data-del-op').split(':').map(Number);
              gruposOpcoes[gi].opcoes.splice(oi, 1);
              renderOptionGroups();
            };
          });
        };

        renderOptionGroups();
        root.querySelector('#btn-add-opt-group').onclick = () => {
          gruposOpcoes.push({
            nome: '',
            is_obrigatorio: false,
            minimo_escolhas: 0,
            maximo_escolhas: 1,
            opcoes: [{ nome: '', preco_adicional_kz: 0, is_disponivel: true }],
          });
          renderOptionGroups();
        };

        root.querySelectorAll('[data-allergen]').forEach((pill) => {
          pill.onclick = () => {
            const a = pill.getAttribute('data-allergen');
            if (selAllergens.has(a)) selAllergens.delete(a);
            else selAllergens.add(a);
            pill.classList.toggle('selected');
          };
        });

        document.getElementById('item-img-file').onchange = async (e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          try {
            const compressed = await window.API.compressImageFile(f);
            const fd = new FormData();
            fd.append('arquivo', compressed);
            fd.append('destino', 'catalogo');
            const res = await window.API.post('/api/v1/partner/store/upload/', fd, { isMultipart: true });
            document.getElementById('item-img-url').value = res.url || '';
            window.UI.toast('Imagem carregada!', 'success');
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };

        document.getElementById('item-modal-form').onsubmit = async (e) => {
          e.preventDefault();
          const serializedGroups = gruposOpcoes
            .filter((g) => String(g.nome || '').trim())
            .map((g) => ({
              ...(g.id ? { id: g.id } : {}),
              nome: String(g.nome).trim(),
              is_obrigatorio: Boolean(g.is_obrigatorio),
              minimo_escolhas: Math.max(0, Number(g.minimo_escolhas || 0)),
              maximo_escolhas: Math.max(1, Number(g.maximo_escolhas || 1)),
              opcoes: (g.opcoes || [])
                .filter((op) => String(op.nome || '').trim())
                .map((op) => ({
                  ...(op.id ? { id: op.id } : {}),
                  nome: String(op.nome).trim(),
                  preco_adicional: Math.max(0, Math.round(Number(op.preco_adicional_kz || 0) * 100)),
                  is_disponivel: op.is_disponivel !== false,
                })),
            }));

          const payload = {
            categoria: document.getElementById('item-cat').value,
            nome: document.getElementById('item-nome').value.trim(),
            descricao: document.getElementById('item-desc').value.trim(),
            preco: Math.round(Number(document.getElementById('item-preco').value || 0) * 100),
            imagem_url: document.getElementById('item-img-url').value.trim(),
            alergenos: Array.from(selAllergens),
            is_disponivel: existing ? existing.is_disponivel : true,
            grupos_opcoes: serializedGroups,
          };
          try {
            if (existing) {
              await window.API.patch(`/api/v1/partner/catalog/items/${existing.id}/`, payload);
              window.UI.toast('Produto atualizado!', 'success');
            } else {
              await window.API.post('/api/v1/partner/catalog/items/', payload);
              window.UI.toast('Produto adicionado ao cardápio!', 'success');
            }
            window.UI.closeModal();
            loadCatalog();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        };
      },
    });
  }

  let menuPollTimer = null;

  document.addEventListener('DOMContentLoaded', () => {
    loadCatalog();
    document.getElementById('btn-new-category').onclick = () => openCategoryModal(null);
    document.getElementById('btn-new-item').onclick = () => openItemModal(null);
    document.getElementById('menu-search').oninput = renderItems;
    document.getElementById('menu-avail-filter').onchange = renderItems;

    // Atualização em tempo real do cardápio (a cada 5s quando visível e sem modal aberto)
    menuPollTimer = setInterval(() => {
      const modalOpen = !document.getElementById('global-modal')?.classList.contains('hidden');
      if (!document.hidden && !modalOpen) {
        loadCatalog();
      }
    }, 5000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) loadCatalog();
    });
    window.addEventListener('beforeunload', () => {
      if (menuPollTimer) clearInterval(menuPollTimer);
    });
  });
})();
