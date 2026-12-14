/**
 * Portal do Cliente — Perfil (/perfil/), Moradas (/moradas/) e Central de Ajuda/Disputas (/ajuda/)
 */
document.addEventListener('DOMContentLoaded', () => {
  // ===========================================================================
  // 1. GESTOR DE MORADAS + MAPA LEAFLET PINO FIXO + 18 PROVÍNCIAS (/moradas/)
  // ===========================================================================
  const savedAddrList = document.getElementById('saved-addresses-list');
  if (savedAddrList) {
    let provincias = [];
    let pickerCoords = {
      lat: parseFloat(localStorage.getItem('ango_lat') || '-8.8368'),
      lng: parseFloat(localStorage.getItem('ango_lng') || '13.2343'),
    };
    const map = window.MapHelper.createMap('address-picker-map', pickerCoords.lat, pickerCoords.lng, 15);

    const updateCoordsLabel = () => {
      const lbl = document.getElementById('picker-coords-label');
      if (lbl) lbl.textContent = `Coordenadas selecionadas: ${pickerCoords.lat.toFixed(5)}, ${pickerCoords.lng.toFixed(5)}`;
    };
    updateCoordsLabel();

    if (map) {
      map.on('moveend', () => {
        const c = map.getCenter();
        pickerCoords = { lat: c.lat, lng: c.lng };
        updateCoordsLabel();
      });
    }

    async function loadGeo() {
      try {
        const data = await window.API.get('/api/v1/geo/provincias/', { skipAuth: true });
        provincias = data.provincias || [];
        const pSel = document.getElementById('addr-province');
        pSel.innerHTML = provincias.map((p) => `<option value="${window.UI.escapeHtml(p.codigo)}">${window.UI.escapeHtml(p.nome)} (${window.UI.escapeHtml(p.capital)})</option>`).join('');
        await loadZones(pSel.value || 'LUA');
        pSel.onchange = () => loadZones(pSel.value);
      } catch {}
    }

    async function loadZones(provCode) {
      try {
        const data = await window.API.get(`/api/v1/geo/municipios/?provincia=${encodeURIComponent(provCode)}`, { skipAuth: true });
        const zonas = data.zonas_rapidas || [];
        const zSel = document.getElementById('addr-zone');
        zSel.innerHTML = zonas.map((z) => `<option value="${z.lat},${z.lng}">${window.UI.escapeHtml(z.nome)}</option>`).join('');
        if (data.latitude && data.longitude && map) {
          map.setView([data.latitude, data.longitude], 13);
        }
        zSel.onchange = () => {
          const [latStr, lngStr] = zSel.value.split(',');
          const lat = parseFloat(latStr);
          const lng = parseFloat(lngStr);
          if (map && !Number.isNaN(lat)) map.setView([lat, lng], 15);
        };
      } catch {}
    }

    async function loadSavedAddresses() {
      if (!window.Auth.isAuthenticated()) {
        savedAddrList.innerHTML = window.UI.renderEmptyState('🔒', 'Inicie sessão para guardar moradas', 'Pode usar o seletor acima como visitante ou entrar na sua conta.', '<a href="/entrar/?next=/moradas/" class="btn btn-primary btn-sm">Entrar</a>');
        return;
      }
      try {
        const list = await window.API.get('/api/v1/auth/moradas/');
        const moradas = Array.isArray(list) ? list : (list?.results || []);
        if (moradas.length === 0) {
          savedAddrList.innerHTML = window.UI.renderEmptyState('📍', 'Nenhuma morada guardada', 'Adicione uma morada usando o mapa ao lado.');
          return;
        }
        savedAddrList.innerHTML = moradas.map((m) => `
          <div class="card flex justify-between items-center gap-2 flex-wrap">
            <div style="flex:1;">
              <div class="font-bold">📍 ${window.UI.escapeHtml(m.texto_endereco)}</div>
              <div class="text-xs text-muted">${window.UI.escapeHtml(m.referencia || '')} ${m.andar_porta ? '• ' + window.UI.escapeHtml(m.andar_porta) : ''}</div>
            </div>
            <div class="flex gap-1">
              <button type="button" class="btn btn-primary btn-sm" data-use-addr="${window.UI.escapeHtml(m.id)}">Usar</button>
              <button type="button" class="btn btn-secondary btn-sm" data-edit-addr="${window.UI.escapeHtml(m.id)}" title="Editar morada">✏️</button>
              <button type="button" class="btn btn-danger btn-sm" data-del-addr="${window.UI.escapeHtml(m.id)}" title="Remover morada">✕</button>
            </div>
          </div>
        `).join('');

        savedAddrList.querySelectorAll('[data-use-addr]').forEach((b) => {
          b.onclick = () => {
            const m = moradas.find((x) => String(x.id) === String(b.dataset.useAddr));
            if (!m) return;
            localStorage.setItem('ango_active_address_id', String(m.id));
            localStorage.setItem('ango_lat', String(m.lat ?? -8.8368));
            localStorage.setItem('ango_lng', String(m.lng ?? 13.2343));
            localStorage.setItem('ango_active_address_label', m.texto_endereco);
            const hdrLbl = document.getElementById('header-address-label');
            if (hdrLbl) hdrLbl.textContent = m.texto_endereco;
            window.UI.toast('Morada ativa selecionada!', 'success');
            window.location.href = '/';
          };
        });

        savedAddrList.querySelectorAll('[data-edit-addr]').forEach((b) => {
          b.onclick = () => {
            const m = moradas.find((x) => String(x.id) === String(b.dataset.editAddr));
            if (!m) return;
            const editIdEl = document.getElementById('addr-edit-id');
            if (editIdEl) editIdEl.value = String(m.id);
            document.getElementById('addr-texto').value = m.texto_endereco || '';
            document.getElementById('addr-ref').value = m.referencia || '';
            document.getElementById('addr-porta').value = m.andar_porta || '';
            document.getElementById('addr-instr').value = m.instrucoes_estafeta || '';
            if (m.lat != null && m.lng != null) {
              pickerCoords = { lat: Number(m.lat), lng: Number(m.lng) };
              if (map) map.setView([pickerCoords.lat, pickerCoords.lng], 16);
              updateCoordsLabel();
            }
            const submitBtn = document.querySelector('#address-save-form button[type="submit"]');
            if (submitBtn) submitBtn.textContent = 'Atualizar Morada';
            document.getElementById('addr-texto')?.focus();
          };
        });

        savedAddrList.querySelectorAll('[data-del-addr]').forEach((b) => {
          b.onclick = async () => {
            try {
              await window.API.delete(`/api/v1/auth/moradas/${b.dataset.delAddr}/`);
              window.UI.toast('Morada removida.', 'success');
              loadSavedAddresses();
            } catch (err) {
              window.UI.toast(err.message, 'error');
            }
          };
        });
      } catch (err) {
        savedAddrList.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar moradas', err.message);
      }
    }

    document.getElementById('btn-new-address')?.addEventListener('click', () => {
      const form = document.getElementById('address-save-form');
      form?.reset();
      const editIdEl = document.getElementById('addr-edit-id');
      if (editIdEl) editIdEl.value = '';
      const submitBtn = document.querySelector('#address-save-form button[type="submit"]');
      if (submitBtn) submitBtn.textContent = 'Guardar & Usar Esta Morada';
      document.getElementById('addr-texto')?.focus();
    });

    document.getElementById('btn-center-my-gps')?.addEventListener('click', () => {
      if (!navigator.geolocation) {
        window.UI.toast('Geolocalização não suportada neste dispositivo.', 'warning');
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          pickerCoords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
          if (map) map.setView([pickerCoords.lat, pickerCoords.lng], 16);
          updateCoordsLabel();
        },
        () => {
          window.UI.toast('Não foi possível obter a sua localização GPS. Arraste o mapa manualmente.', 'warning');
        }
      );
    });

    document.getElementById('address-save-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const texto = document.getElementById('addr-texto').value.trim();
      const editId = document.getElementById('addr-edit-id')?.value?.trim();
      localStorage.setItem('ango_lat', String(pickerCoords.lat));
      localStorage.setItem('ango_lng', String(pickerCoords.lng));
      localStorage.setItem('ango_active_address_label', texto);
      const hdrLbl = document.getElementById('header-address-label');
      if (hdrLbl) hdrLbl.textContent = texto;

      if (!window.Auth.isAuthenticated()) {
        window.UI.toast('Localização aplicada para esta sessão!', 'success');
        window.location.href = '/';
        return;
      }

      const payload = {
        texto_endereco: texto,
        referencia: document.getElementById('addr-ref').value.trim(),
        andar_porta: document.getElementById('addr-porta').value.trim(),
        instrucoes_estafeta: document.getElementById('addr-instr').value.trim(),
        latitude: pickerCoords.lat,
        longitude: pickerCoords.lng,
      };

      try {
        const saved = editId
          ? await window.API.patch(`/api/v1/auth/moradas/${editId}/`, payload)
          : await window.API.post('/api/v1/auth/moradas/', payload);
        if (saved?.id) {
          localStorage.setItem('ango_active_address_id', String(saved.id));
        }
        window.UI.toast(editId ? 'Morada atualizada com sucesso!' : 'Morada guardada com sucesso!', 'success');
        window.Compliance?.refresh(true);
        e.target.reset();
        const editIdEl = document.getElementById('addr-edit-id');
        if (editIdEl) editIdEl.value = '';
        const submitBtn = document.querySelector('#address-save-form button[type="submit"]');
        if (submitBtn) submitBtn.textContent = 'Guardar & Usar Esta Morada';
        loadSavedAddresses();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    });

    loadGeo();
    loadSavedAddresses();
  }

  // ===========================================================================
  // 2. PERFIL DO CLIENTE (/perfil/)
  // ===========================================================================
  const profileRoot = document.getElementById('profile-root');
  if (profileRoot) {
    async function loadProfile() {
      if (!window.Auth.isAuthenticated()) {
        profileRoot.innerHTML = window.UI.renderEmptyState(
          '👤',
          'Inicie sessão para aceder ao seu perfil',
          'Gerir dados pessoais, moradas, privacidade RGPD e palavra-passe.',
          '<a href="/entrar/?next=/perfil/" class="btn btn-primary">Entrar ou Criar Conta</a>'
        );
        return;
      }

      try {
        const data = await window.API.get('/api/v1/auth/profile/');
        const p = data.perfil || {};
        const c = data.consentimentos || {};
        const moradasList = Array.isArray(data.moradas) ? data.moradas : [];
        const firstAddr = moradasList[0]?.texto_endereco || localStorage.getItem('ango_active_address_label') || 'Adicionar morada de entrega';
        const initials = (p.nome || 'U').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
        const chevronSvg = '<svg class="profile-chevron" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>';

        profileRoot.innerHTML = `
          <div class="profile-hero">
            <div class="profile-hero-top">Perfil</div>
            <div class="profile-hero-row">
              <div class="profile-hero-user">
                <div class="profile-avatar">${window.UI.escapeHtml(initials)}</div>
                <div class="profile-user-meta">
                  <h2 class="profile-user-name">${window.UI.escapeHtml(p.nome || 'Utilizador')}</h2>
                  <p class="profile-user-sub">${window.UI.escapeHtml(p.telemovel || p.email || '')}</p>
                </div>
              </div>
              <button type="button" id="btn-open-cust-edit" class="profile-edit-btn" title="Editar Perfil" aria-label="Editar Perfil">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path></svg>
              </button>
            </div>
          </div>

          <div class="profile-sheet">
            <div id="customer-compliance-slot" class="mb-2"></div>

            <!-- Menu Principal (100% Fiel à Imagem) -->
            <div id="cust-profile-menu">
              <div class="profile-menu-list">
                <a href="/moradas/" class="profile-menu-card">
                  <div class="profile-menu-card-left">
                    <span class="profile-icon-box">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path><circle cx="12" cy="10" r="3"></circle></svg>
                    </span>
                    <div class="profile-card-text">
                      <div class="profile-card-title">Moradas Guardadas</div>
                      <div class="profile-card-sub">${window.UI.escapeHtml(firstAddr)}</div>
                    </div>
                  </div>
                  ${chevronSvg}
                </a>

                <button type="button" class="profile-menu-card" data-cust-sub="payments">
                  <div class="profile-menu-card-left">
                    <span class="profile-icon-box">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"></rect><line x1="2" y1="10" x2="22" y2="10"></line></svg>
                    </span>
                    <div class="profile-card-text">
                      <div class="profile-card-title">Métodos de Pagamento</div>
                      <div class="profile-card-sub">AppyPay / Multicaixa Express</div>
                    </div>
                  </div>
                  ${chevronSvg}
                </button>

                <a href="/pedidos/" class="profile-menu-card">
                  <div class="profile-menu-card-left">
                    <span class="profile-icon-box">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16l3-2 3 2 3-2 3 2 3-2V8z"></path><line x1="8" y1="10" x2="16" y2="10"></line><line x1="8" y1="14" x2="13" y2="14"></line></svg>
                    </span>
                    <div class="profile-card-text">
                      <div class="profile-card-title">Histórico de Faturas</div>
                    </div>
                  </div>
                  ${chevronSvg}
                </a>

                <button type="button" class="profile-menu-card" data-cust-sub="notifications">
                  <div class="profile-menu-card-left">
                    <span class="profile-icon-box">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"></path><path d="M13.73 21a2 2 0 0 1-3.46 0"></path></svg>
                    </span>
                    <div class="profile-card-text">
                      <div class="profile-card-title">Notificações</div>
                    </div>
                  </div>
                  ${chevronSvg}
                </button>

                <a href="/ajuda/" class="profile-menu-card">
                  <div class="profile-menu-card-left">
                    <span class="profile-icon-box">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><circle cx="12" cy="12" r="4"></circle><line x1="4.93" y1="4.93" x2="9.17" y2="9.17"></line><line x1="14.83" y1="14.83" x2="19.07" y2="19.07"></line><line x1="14.83" y1="9.17" x2="19.07" y2="4.93"></line><line x1="4.93" y1="19.07" x2="9.17" y2="14.83"></line></svg>
                    </span>
                    <div class="profile-card-text">
                      <div class="profile-card-title">Ajuda e Suporte</div>
                    </div>
                  </div>
                  ${chevronSvg}
                </a>

                ${(p.is_staff || p.is_superuser) ? `
                  <a href="/escolher-papel/" class="profile-menu-card">
                    <div class="profile-menu-card-left">
                      <span class="profile-icon-box">⇄</span>
                      <div class="profile-card-text">
                        <div class="profile-card-title">Trocar de Portal</div>
                        <div class="profile-card-sub">Cliente / Parceiro / Estafeta</div>
                      </div>
                    </div>
                    ${chevronSvg}
                  </a>
                ` : ''}
              </div>

              <div class="profile-logout-row">
                <button type="button" id="prof-logout-btn" class="profile-logout-btn">Terminar Sessão</button>
              </div>
            </div>

            <!-- Sub-vista 1: Editar Perfil & Segurança -->
            <div id="cust-sub-edit" class="hidden">
              <div class="profile-subview-bar">
                <button type="button" class="profile-back-btn" data-cust-back>← Voltar ao Perfil</button>
                <strong class="text-sm">Dados Pessoais &amp; Segurança</strong>
              </div>
              <div class="pwa-card mb-3">
                <form id="profile-edit-form">
                  <div class="pwa-field">
                    <label class="pwa-label">Nome Completo</label>
                    <input id="prof-nome" type="text" class="pwa-input" value="${window.UI.escapeHtml(p.nome || '')}" required />
                  </div>
                  <div class="pwa-field">
                    <label class="pwa-label">Data de Nascimento (RN-003 / RN-044)</label>
                    <input id="prof-dob" type="date" class="pwa-input" value="${window.UI.escapeHtml(p.data_nascimento || '')}" />
                  </div>
                  <div class="pwa-field">
                    <label class="pwa-label">E-mail</label>
                    <input id="prof-email" type="email" class="pwa-input" value="${window.UI.escapeHtml(p.email || '')}" />
                  </div>
                  <div class="pwa-field">
                    <label class="pwa-label">Telemóvel (+244)</label>
                    <input id="prof-tel" type="tel" class="pwa-input" value="${window.UI.escapeHtml(p.telemovel || '')}" placeholder="+244 923 000 000" />
                  </div>
                  <div class="pwa-field">
                    <label class="pwa-label">NIF Pessoal (Opcional — Fatura AGT)</label>
                    <input id="prof-nif" type="text" class="pwa-input" value="${window.UI.escapeHtml(p.nif || '')}" placeholder="Ex: 004512890LA042" />
                  </div>
                  <button type="submit" class="pwa-btn pwa-btn-primary pwa-btn-full">Guardar Alterações</button>
                </form>
              </div>
              <div class="pwa-card">
                <h3 style="margin:0 0 6px;font-size:0.95rem;font-weight:800;">🔐 Segurança &amp; Palavra-passe</h3>
                <p class="text-xs text-muted mb-3">Enviamos um link único para o seu e-mail para redefinir a sua palavra-passe com segurança.</p>
                <button type="button" id="btn-customer-reset-pw-link" class="pwa-btn pwa-btn-secondary pwa-btn-full">📧 Enviar E-mail para Redefinir Senha</button>
              </div>
            </div>

            <!-- Sub-vista 2: Métodos de Pagamento -->
            <div id="cust-sub-payments" class="hidden">
              <div class="profile-subview-bar">
                <button type="button" class="profile-back-btn" data-cust-back>← Voltar ao Perfil</button>
                <strong class="text-sm">Métodos de Pagamento</strong>
              </div>
              <div class="pwa-card">
                <p class="text-xs text-muted mb-3">Métodos ativos para os seus pedidos em Angola (RN-065):</p>
                <div class="flex-col gap-2">
                  <div class="pwa-card-soft flex justify-between items-center"><div><strong class="text-sm">Multicaixa Express / AppyPay</strong><div class="text-xs text-muted">Pagamento instantâneo via telemóvel</div></div><span class="badge badge-success">Ativo</span></div>
                  <div class="pwa-card-soft flex justify-between items-center"><div><strong class="text-sm">Cartão Bancário</strong><div class="text-xs text-muted">Débito ou Crédito tokenizado</div></div><span class="badge badge-success">Ativo</span></div>
                  <div class="pwa-card-soft flex justify-between items-center"><div><strong class="text-sm">Numerário na Entrega</strong><div class="text-xs text-muted">Pague diretamente ao estafeta</div></div><span class="badge badge-success">Ativo</span></div>
                  <div class="pwa-card-soft flex justify-between items-center"><div><strong class="text-sm">Carteira Ango_Ifood</strong><div class="text-xs text-muted">Saldo interno em Kwanzas</div></div><span class="badge badge-success">Ativo</span></div>
                </div>
              </div>
            </div>

            <!-- Sub-vista 3: Notificações & Privacidade -->
            <div id="cust-sub-notifications" class="hidden">
              <div class="profile-subview-bar">
                <button type="button" class="profile-back-btn" data-cust-back>← Voltar ao Perfil</button>
                <strong class="text-sm">Notificações &amp; Privacidade</strong>
              </div>
              <div class="pwa-card">
                <label class="flex items-center gap-2 text-sm mb-3" style="cursor:pointer;">
                  <input type="checkbox" id="prof-mkt" ${c.marketing ? 'checked' : ''} />
                  <span>Receber notificações de campanhas e promoções (RGPD)</span>
                </label>
                <label class="flex items-center gap-2 text-sm mb-4" style="cursor:pointer;">
                  <input type="checkbox" id="prof-gps" ${c.localizacao_segundo_plano ? 'checked' : ''} />
                  <span>Partilha de localização GPS para entregas rápidas</span>
                </label>
                <button type="button" id="btn-save-cust-notifs" class="pwa-btn pwa-btn-primary pwa-btn-full">Guardar Preferências</button>
              </div>
            </div>
          </div>
        `;

        const showCustSubview = (name) => {
          document.getElementById('cust-profile-menu')?.classList.toggle('hidden', Boolean(name));
          ['edit', 'payments', 'notifications'].forEach((k) => {
            document.getElementById(`cust-sub-${k}`)?.classList.toggle('hidden', k !== name);
          });
        };

        document.getElementById('btn-open-cust-edit')?.addEventListener('click', () => showCustSubview('edit'));
        profileRoot.querySelectorAll('[data-cust-sub]').forEach((btn) => {
          btn.addEventListener('click', () => showCustSubview(btn.dataset.custSub));
        });
        profileRoot.querySelectorAll('[data-cust-back]').forEach((btn) => {
          btn.addEventListener('click', () => showCustSubview(null));
        });
        document.getElementById('btn-save-cust-notifs')?.addEventListener('click', () => {
          document.getElementById('profile-edit-form')?.requestSubmit();
        });

        if (data.conformidade_perfil && window.Compliance?.renderProfileCard) {
          window.Compliance.renderProfileCard('customer-compliance-slot', data.conformidade_perfil);
        }

        document.getElementById('profile-edit-form')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          const dobVal = document.getElementById('prof-dob').value;
          try {
            const payload = {
              nome: document.getElementById('prof-nome').value.trim(),
              email: document.getElementById('prof-email').value.trim(),
              telemovel: document.getElementById('prof-tel').value.trim(),
              nif: document.getElementById('prof-nif')?.value.trim() || '',
              marketing: document.getElementById('prof-mkt').checked,
              localizacao_segundo_plano: document.getElementById('prof-gps').checked,
            };
            if (dobVal) payload.data_nascimento = dobVal;
            const upd = await window.API.patch('/api/v1/auth/profile/', payload);
            window.Auth.saveSession(null, upd.perfil);
            window.Compliance?.refresh(true);
            window.UI.toast('Perfil atualizado com sucesso!', 'success');
            loadProfile();
          } catch (err) {
            window.UI.toast(err.message, 'error');
          }
        });

        document.getElementById('btn-customer-reset-pw-link')?.addEventListener('click', async (e) => {
          const btn = e.currentTarget;
          btn.disabled = true;
          try {
            const res = await window.API.post('/api/v1/auth/password-reset/send-link/', {});
            window.UI.toast(res?.mensagem || 'E-mail de redefinição enviado!', 'success', 6000);
          } catch (err) {
            window.UI.toast(err.message, 'error');
          } finally {
            btn.disabled = false;
          }
        });

        document.getElementById('prof-logout-btn')?.addEventListener('click', () => window.Auth.logout('/'));
      } catch (err) {
        profileRoot.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar perfil', err.message);
      }
    }
    loadProfile();
  }

  // ===========================================================================
  // 3. CENTRAL DE AJUDA & DISPUTAS (/ajuda/)
  // ===========================================================================
  const disputesList = document.getElementById('my-disputes-list');
  if (disputesList) {
    async function loadHelpCenter() {
      if (!window.Auth.requireAuth({ reason: 'Inicie sessão para abrir ou acompanhar tickets de suporte.' })) return;
      try {
        const [ordersRes, ticketsRes] = await Promise.all([
          window.API.get('/api/v1/orders/'),
          window.API.get('/api/v1/support/disputes/'),
        ]);
        const orders = Array.isArray(ordersRes) ? ordersRes : (ordersRes?.results || []);
        const tickets = Array.isArray(ticketsRes) ? ticketsRes : (ticketsRes?.results || []);

        const pedSel = document.getElementById('dispute-pedido-id');
        if (pedSel) {
          pedSel.innerHTML = orders.length
            ? orders.map((o) => `<option value="${window.UI.escapeHtml(o.id)}">#${String(o.id).slice(0, 8).toUpperCase()} — ${window.UI.escapeHtml(o.loja_nome)} (${window.UI.formatKwanza(o.total_cobrado)})</option>`).join('')
            : '<option value="">Sem pedidos registados</option>';
          const presetOrderId = new URLSearchParams(window.location.search).get('pedido_id');
          if (presetOrderId && orders.some((o) => String(o.id) === String(presetOrderId))) {
            pedSel.value = String(presetOrderId);
          }
        }

        disputesList.innerHTML = tickets.length
          ? tickets.map((t) => `
              <div class="card">
                <div class="flex justify-between items-center mb-1">
                  <span class="font-mono font-bold text-xs">#${String(t.pedido_id || t.pedido).slice(0, 8).toUpperCase()}</span>
                  <span class="badge ${t.estado === 'RESOLVIDO' ? 'badge-success' : 'badge-warning'}">${window.UI.escapeHtml(t.estado)}</span>
                </div>
                <div class="font-bold text-sm">${window.UI.escapeHtml(t.tipo_incidente)} (${window.UI.escapeHtml(t.prioridade)})</div>
                <p class="text-xs text-muted mt-1">${window.UI.escapeHtml(t.motivo)}</p>
                ${t.decisao ? `<div class="badge badge-info mt-1">Decisão: ${window.UI.escapeHtml(t.decisao)} • Compensação: ${window.UI.formatKwanza(t.compensacao_valor || 0)}</div>` : ''}
                ${t.motivo_justificacao ? `<p class="text-xs mt-1"><strong>Parecer:</strong> ${window.UI.escapeHtml(t.motivo_justificacao)}</p>` : ''}
              </div>
            `).join('')
          : window.UI.renderEmptyState('🎧', 'Nenhum ticket aberto', 'Ainda não abriu nenhuma reclamação.');
      } catch (err) {
        disputesList.innerHTML = window.UI.renderEmptyState('⚠️', 'Erro ao carregar tickets', err.message);
      }
    }

    document.getElementById('dispute-create-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const pedidoId = document.getElementById('dispute-pedido-id').value;
      if (!pedidoId) {
        window.UI.toast('Selecione um pedido primeiro.', 'warning');
        return;
      }
      const submitBtn = e.target.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        await window.API.post('/api/v1/support/disputes/', {
          pedido_id: pedidoId,
          tipo_incidente: document.getElementById('dispute-tipo').value,
          prioridade: document.getElementById('dispute-prioridade').value,
          motivo: document.getElementById('dispute-motivo').value.trim(),
        });
        window.UI.toast('Ticket de suporte aberto com sucesso!', 'success');
        e.target.reset();
        loadHelpCenter();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    loadHelpCenter();
  }
});
