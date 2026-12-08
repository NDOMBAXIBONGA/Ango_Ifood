/**
 * Gestor Global de Conformidade Legal de Perfis (Angola)
 * - Banner persistente de progresso (0%–100%) em todos os portais (Cliente, Parceiro, Estafeta)
 * - Modal de boas-vindas pós-registo ("Solicitação Forte")
 * - Intercetador de bloqueios HTTP 403 (PROFILE_INCOMPLETE / VERIFICATION_PENDING / VERIFICATION_REJECTED)
 */
window.Compliance = (() => {
  let cachedData = null;
  let lastFetchMs = 0;
  let modalAlreadyShownForAction = false;

  const BLOCK_CODES = new Set([
    'PROFILE_INCOMPLETE',
    'VERIFICATION_PENDING',
    'VERIFICATION_REJECTED',
  ]);

  function escape(v) {
    return window.UI?.escapeHtml ? window.UI.escapeHtml(v) : String(v ?? '');
  }

  function renderBanner(data) {
    const slot = document.getElementById('dynamic-banners-slot');
    if (!slot) return;
    let bar = document.getElementById('compliance-global-banner');

    if (!data || data.aprovado_operacao || data.papel === 'STAFF' || data.papel === 'ANONIMO') {
      if (bar) bar.remove();
      return;
    }

    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'compliance-global-banner';
      slot.prepend(bar);
    }

    const pct = Number(data.percentagem || 0);
    const estado = data.estado_verificacao || 'INCOMPLETO';
    const url = data.url_completar || '/perfil/';
    const missingCount = (data.campos_em_falta || []).length + (data.documentos_em_falta || []).length;

    let bg = 'rgba(245, 158, 11, 0.14)';
    let border = 'rgba(245, 158, 11, 0.45)';
    let textColor = '#92400e';
    let title = `⚠️ Perfil ${pct}% completo — Faltam ${missingCount} dado(s) obrigatório(s) para operar a 100% em Angola`;
    let subtitle = (data.limitacoes_ativas && data.limitacoes_ativas[0]) || 'Algumas funcionalidades estão limitadas até completar o seu perfil.';
    let ctaLabel = 'Completar Agora →';

    if (estado === 'EM_ANALISE') {
      bg = 'rgba(37, 99, 235, 0.10)';
      border = 'rgba(37, 99, 235, 0.35)';
      textColor = '#1e40af';
      title = '⏳ Documentação 100% submetida — Em análise pela equipa de conformidade';
      subtitle = 'Pode continuar a configurar a sua área em modo limitado. Avisaremos assim que for aprovado.';
      ctaLabel = 'Ver Estado';
    } else if (estado === 'REJEITADO') {
      bg = 'rgba(239, 68, 68, 0.12)';
      border = 'rgba(239, 68, 68, 0.42)';
      textColor = '#991b1b';
      title = '❌ Correção documental solicitada pela equipa de conformidade';
      subtitle = data.motivo_rejeicao || 'Atualize os dados ou documentos indicados para nova análise.';
      ctaLabel = 'Corrigir Agora →';
    }

    bar.innerHTML = `
      <div style="margin:10px auto;max-width:1200px;padding:12px 16px;border-radius:12px;background:${bg};border:1px solid ${border};color:${textColor};display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <div style="flex:1;min-width:240px;">
          <div style="font-weight:800;font-size:0.9rem;">${escape(title)}</div>
          <div style="font-size:0.8rem;opacity:0.92;margin-top:2px;">${escape(subtitle)}</div>
          <div style="margin-top:6px;height:6px;background:rgba(0,0,0,0.08);border-radius:999px;overflow:hidden;max-width:340px;">
            <div style="height:100%;width:${pct}%;background:${estado === 'EM_ANALISE' ? '#2563eb' : (estado === 'REJEITADO' ? '#dc2626' : '#d97706')};transition:width .3s ease;"></div>
          </div>
        </div>
        <a href="${escape(url)}" class="btn btn-primary btn-sm" style="white-space:nowrap;">${escape(ctaLabel)}</a>
      </div>
    `;
  }

  function buildChecklistHtml(conf) {
    const missing = [...(conf.campos_em_falta || []), ...(conf.documentos_em_falta || [])];
    if (!missing.length) return '';
    return `
      <div class="mb-3" style="background:var(--surface-alt,#f8fafc);border-radius:10px;padding:10px 12px;">
        <div class="text-xs font-bold mb-1">Dados obrigatórios em falta (${missing.length}):</div>
        <ul style="margin:0;padding-left:18px;font-size:0.83rem;line-height:1.55;">
          ${missing.slice(0, 8).map((m) => `<li>${escape(m.rotulo)}</li>`).join('')}
          ${missing.length > 8 ? `<li><em>...e mais ${missing.length - 8} item(ns) no perfil</em></li>` : ''}
        </ul>
      </div>
    `;
  }

  function showPostRegistrationModal(data) {
    if (!window.UI?.openModal || !data || data.aprovado_operacao) return;
    const pct = Number(data.percentagem || 0);
    const url = data.url_completar || '/perfil/';
    const lims = (data.limitacoes_ativas || [])
      .map((l) => `<li>${escape(l)}</li>`)
      .join('');

    window.UI.openModal({
      title: '🎉 Conta criada! Complete o seu perfil legal',
      bodyHtml: `
        <p class="text-sm mb-2">
          A sua conta foi criada com sucesso. Para trabalhar e utilizar <strong>100% da plataforma de forma legal em Angola</strong>, complete agora os dados obrigatórios abaixo.
        </p>
        <div class="mb-3">
          <div class="flex justify-between text-xs font-bold mb-1">
            <span>Progresso do Perfil</span>
            <span>${pct}%</span>
          </div>
          <div style="height:8px;background:rgba(0,0,0,0.08);border-radius:999px;overflow:hidden;">
            <div style="height:100%;width:${pct}%;background:var(--primary,#EA1D2C);"></div>
          </div>
        </div>
        ${buildChecklistHtml(data)}
        ${lims ? `<div class="text-xs text-muted mb-3"><strong>Enquanto não completar 100%:</strong><ul style="margin:4px 0 0;padding-left:18px;">${lims}</ul></div>` : ''}
        <div class="flex flex-col gap-2">
          <a href="${escape(url)}" class="btn btn-primary btn-lg w-full" style="text-align:center;">Completar Dados Obrigatórios Agora →</a>
          <button type="button" id="btn-compliance-explore-later" class="btn btn-secondary btn-sm w-full">Explorar primeiro (acesso limitado)</button>
        </div>
      `,
      onMount: () => {
        document.getElementById('btn-compliance-explore-later')?.addEventListener('click', () => {
          window.UI.closeModal();
        });
      },
    });
  }

  function showRestrictionModal(errorData) {
    if (!window.UI?.openModal || modalAlreadyShownForAction) return;
    const conf = errorData?.conformidade || cachedData;
    if (!conf) return;
    modalAlreadyShownForAction = true;
    setTimeout(() => { modalAlreadyShownForAction = false; }, 1200);

    const estado = conf.estado_verificacao || 'INCOMPLETO';
    const url = conf.url_completar || '/perfil/';
    const title = estado === 'EM_ANALISE'
      ? '⏳ Verificação documental em análise'
      : (estado === 'REJEITADO' ? '❌ Correção documental necessária' : '🔒 Funcionalidade limitada — Complete o seu perfil');

    window.UI.openModal({
      title,
      bodyHtml: `
        <p class="text-sm mb-3">${escape(errorData?.detalhe || errorData?.erro || 'Complete os dados obrigatórios do perfil para desbloquear esta funcionalidade.')}</p>
        ${buildChecklistHtml(conf)}
        <div class="flex gap-2">
          <a href="${escape(url)}" class="btn btn-primary flex-1" style="text-align:center;">Ir para o Perfil Legal →</a>
          <button type="button" id="btn-compliance-close-block" class="btn btn-secondary">Fechar</button>
        </div>
      `,
      onMount: () => {
        document.getElementById('btn-compliance-close-block')?.addEventListener('click', () => {
          window.UI.closeModal();
        });
      },
    });
  }

  function renderProfileCard(containerId, data) {
    const el = document.getElementById(containerId);
    if (!el || !data) return;
    const pct = Number(data.percentagem || 0);
    const estado = data.estado_verificacao || 'INCOMPLETO';
    const itens = Array.isArray(data.itens) ? data.itens : [];

    let badgeClass = 'badge-warning';
    let badgeText = `Incompleto (${pct}%)`;
    if (estado === 'APROVADO') { badgeClass = 'badge-success'; badgeText = '✅ Verificado e 100% Ativo'; }
    else if (estado === 'EM_ANALISE') { badgeClass = 'badge-info'; badgeText = '⏳ 100% Submetido — Em Análise'; }
    else if (estado === 'REJEITADO') { badgeClass = 'badge-danger'; badgeText = '❌ Correção Solicitada'; }

    el.innerHTML = `
      <div class="card mb-4" id="conformidade-legal">
        <div class="flex justify-between items-center flex-wrap gap-2 mb-2">
          <div>
            <h2 class="text-base font-bold" style="margin:0;">🛡️ Conformidade Legal (Angola)</h2>
            <div class="text-xs text-muted">${data.itens_concluidos || 0} de ${data.total_itens || 0} requisitos obrigatórios cumpridos</div>
          </div>
          <span class="badge ${badgeClass}">${escape(badgeText)}</span>
        </div>
        <div style="height:8px;background:rgba(0,0,0,0.08);border-radius:999px;overflow:hidden;margin-bottom:10px;">
          <div style="height:100%;width:${pct}%;background:${estado === 'APROVADO' ? '#10b981' : (estado === 'EM_ANALISE' ? '#2563eb' : '#EA1D2C')};transition:width .3s ease;"></div>
        </div>
        ${data.motivo_rejeicao ? `<div class="mb-2" style="padding:8px 10px;border-radius:8px;background:rgba(239,68,68,.12);color:#991b1b;font-size:0.82rem;"><strong>Motivo da equipa de conformidade:</strong> ${escape(data.motivo_rejeicao)}</div>` : ''}
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:6px;font-size:0.82rem;">
          ${itens.map((it) => `
            <div style="display:flex;align-items:center;gap:6px;padding:4px 6px;border-radius:6px;background:${it.ok ? 'rgba(16,185,129,.08)' : 'rgba(245,158,11,.10)'};">
              <span>${it.ok ? '✅' : '⬜'}</span>
              <span style="${it.ok ? 'opacity:0.85;' : 'font-weight:700;'}">${escape(it.rotulo)}</span>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }

  async function refresh(force = false) {
    if (!window.Auth?.isAuthenticated?.() || window.Auth?.isStaffOrSuperuser?.()) {
      renderBanner(null);
      return null;
    }
    if (!force && cachedData && Date.now() - lastFetchMs < 15000) {
      renderBanner(cachedData);
      return cachedData;
    }
    try {
      const data = await window.API.get('/api/v1/auth/profile-compliance/');
      cachedData = data;
      lastFetchMs = Date.now();
      renderBanner(data);
      const justReg = sessionStorage.getItem('ango_just_registered') === '1';
      const promptKey = `ango_compliance_prompted_${data.papel || 'USER'}`;
      const alreadyPrompted = sessionStorage.getItem(promptKey) === '1';
      if (justReg) {
        sessionStorage.removeItem('ango_just_registered');
      }
      if (
        !data.aprovado_operacao
        && data.estado_verificacao !== 'EM_ANALISE'
        && (justReg || (!alreadyPrompted && (data.papel === 'PARCEIRO' || data.papel === 'ESTAFETA')))
      ) {
        sessionStorage.setItem(promptKey, '1');
        setTimeout(() => showPostRegistrationModal(data), 350);
      }
      return data;
    } catch {
      return cachedData;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    refresh(false);
  });

  return {
    refresh,
    getCached: () => cachedData,
    isBlockCode: (code) => BLOCK_CODES.has(code),
    showRestrictionModal,
    renderProfileCard,
  };
})();
