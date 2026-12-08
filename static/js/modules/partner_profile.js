/**
 * Perfil da Loja, Métricas Financeiras e Conformidade Legal (Angola)
 */
(() => {
  function setDocPreview(id, url) {
    const el = document.getElementById(id);
    if (!el) return;
    if (url) {
      el.innerHTML = `<span class="text-success font-bold">✓ Enviado:</span> <a href="${window.UI.escapeHtml(url)}" target="_blank">Ver documento</a>`;
    } else {
      el.textContent = 'Ainda não enviado.';
    }
  }

  async function uploadPartnerDoc(inputId, previewId, destino) {
    const file = document.getElementById(inputId)?.files?.[0];
    if (!file) return;
    const prev = document.getElementById(previewId);
    if (prev) prev.textContent = 'A enviar documento...';
    try {
      const processed = file.type.startsWith('image/') ? await window.API.compressImageFile(file) : file;
      const fd = new FormData();
      fd.append('arquivo', processed);
      fd.append('destino', destino);
      const res = await window.API.post('/api/v1/partner/store/upload/', fd, { isMultipart: true });
      setDocPreview(previewId, res.url || '');
      window.UI.toast('Documento carregado com sucesso!', 'success');
      const conf = await window.Compliance?.refresh(true);
      if (conf) window.Compliance.renderProfileCard('partner-compliance-slot', conf);
    } catch (err) {
      if (prev) prev.textContent = `Erro: ${err.message}`;
      window.UI.toast(err.message, 'error');
    }
  }

  async function loadPartnerProfile() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [fin, set] = await Promise.allSettled([
        window.API.get('/api/v1/partner/store/finances/'),
        window.API.get('/api/v1/partner/store/settings/'),
      ]);

      if (fin.status === 'fulfilled' && fin.value) {
        const f = fin.value;
        document.getElementById('fin-gross').textContent = window.UI.formatKwanza(f.faturacao_bruta_hoje_centimos || 0);
        document.getElementById('fin-completed').textContent = f.pedidos_concluidos_hoje ?? 0;
        document.getElementById('fin-avg').textContent = window.UI.formatKwanza(f.ticket_medio_centimos || 0);
        document.getElementById('fin-comm').textContent = `${f.comissao_percentagem ?? 0}%`;
        const netEl = document.getElementById('fin-net');
        if (netEl) netEl.textContent = window.UI.formatKwanza(f.valor_liquido_repassar_centimos || 0);
        const histEl = document.getElementById('fin-history');
        if (histEl) {
          histEl.textContent = `${window.UI.formatKwanza(f.total_historico_faturado_centimos || 0)} (${f.total_pedidos_historico ?? 0} pedidos)`;
        }
      }

      if (set.status === 'fulfilled' && set.value) {
        const s = set.value;
        const setVal = (id, val) => { const el = document.getElementById(id); if (el) el.value = val ?? ''; };
        setVal('set-nome', s.nome || s.loja_nome || '');
        setVal('set-nif', (s.nif || '').startsWith('PEND-') ? '' : (s.nif || ''));
        setVal('set-provincia', s.provincia || '');
        setVal('set-municipio', s.municipio || '');
        setVal('set-contacto', s.contacto || '');
        setVal('set-morada', s.morada_texto || '');
        setVal('set-alvara', s.alvara || '');
        setVal('set-licenca', s.licenca_sanitaria || '');
        setVal('set-rep-nome', s.representante_nome || '');
        setVal('set-rep-bi', s.representante_bi || '');
        setVal('set-prep-time', s.tempo_preparacao_padrao_minutos || 25);
        setVal('set-radius-km', s.raio_entrega_km || 8);

        const freeEl = document.getElementById('set-free-delivery');
        if (freeEl) freeEl.checked = Boolean(s.is_entrega_gratis);
        const contEl = document.getElementById('set-contrato');
        if (contEl) contEl.checked = Boolean(s.contrato_aceite_em);

        const db = s.dados_bancarios || {};
        setVal('set-banco', db.banco_nome || '');
        setVal('set-titular', db.titular_conta || '');
        setVal('set-iban', db.iban || '');

        setDocPreview('prev-doc-alvara', s.alvara_url);
        setDocPreview('prev-doc-licenca', s.licenca_sanitaria_url);
        setDocPreview('prev-doc-rep-bi', s.representante_bi_url);
        setDocPreview('prev-doc-iban', s.comprovativo_iban_url);

        if (s.conformidade_perfil && window.Compliance?.renderProfileCard) {
          window.Compliance.renderProfileCard('partner-compliance-slot', s.conformidade_perfil);
        }
      } else if (set.status === 'rejected') {
        window.UI.toast(set.reason?.message || 'Erro ao carregar definições da loja.', 'error');
      }
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadPartnerProfile();

    document.getElementById('set-doc-alvara')?.addEventListener('change', () => uploadPartnerDoc('set-doc-alvara', 'prev-doc-alvara', 'alvara'));
    document.getElementById('set-doc-licenca')?.addEventListener('change', () => uploadPartnerDoc('set-doc-licenca', 'prev-doc-licenca', 'licenca_sanitaria'));
    document.getElementById('set-doc-rep-bi')?.addEventListener('change', () => uploadPartnerDoc('set-doc-rep-bi', 'prev-doc-rep-bi', 'representante_bi'));
    document.getElementById('set-doc-iban')?.addEventListener('change', () => uploadPartnerDoc('set-doc-iban', 'prev-doc-iban', 'comprovativo_iban'));

    document.getElementById('partner-settings-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const val = (id) => document.getElementById(id)?.value.trim() || '';
        const payload = {
          tempo_preparacao_padrao_minutos: Number(document.getElementById('set-prep-time').value || 25),
          raio_entrega_km: Number(document.getElementById('set-radius-km').value || 8),
          is_entrega_gratis: Boolean(document.getElementById('set-free-delivery')?.checked),
          aceitar_contrato: Boolean(document.getElementById('set-contrato')?.checked),
          dados_bancarios: {
            banco_nome: val('set-banco'),
            titular_conta: val('set-titular'),
            iban: val('set-iban'),
          },
        };
        [
          ['nome', 'set-nome'],
          ['nif', 'set-nif'],
          ['provincia', 'set-provincia'],
          ['municipio', 'set-municipio'],
          ['contacto', 'set-contacto'],
          ['morada_texto', 'set-morada'],
          ['alvara', 'set-alvara'],
          ['licenca_sanitaria', 'set-licenca'],
          ['representante_nome', 'set-rep-nome'],
          ['representante_bi', 'set-rep-bi'],
        ].forEach(([key, id]) => {
          const v = val(id);
          if (v) payload[key] = v;
        });

        const saved = await window.API.patch('/api/v1/partner/store/settings/', payload);
        const nameEl = document.getElementById('partner-store-name');
        if (nameEl && saved?.nome) nameEl.textContent = saved.nome;
        if (saved?.conformidade_perfil && window.Compliance?.renderProfileCard) {
          window.Compliance.renderProfileCard('partner-compliance-slot', saved.conformidade_perfil);
        }
        window.Compliance?.refresh(true);
        window.UI.toast('Configurações legais e da loja guardadas com sucesso!', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };

    document.getElementById('btn-partner-reset-pw-link')?.addEventListener('click', async (e) => {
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

    document.getElementById('btn-partner-logout').onclick = () => window.Auth.logout('/');
  });
})();
