// Chamadas ao backend de cobranças Pix. Nenhuma credencial do Mercado Pago fica no app:
// o backend cria o Pix e confirma o pagamento direto com o Mercado Pago.

async function chamar(API_URL, token, caminho, opcoes = {}) {
  const res = await fetch(`${API_URL}/api/v1/cobrancas${caminho}`, {
    ...opcoes,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(opcoes.body ? { 'Content-Type': 'application/json' } : {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const erro = new Error(data?.detail || 'Não foi possível concluir a operação');
    erro.status = res.status;
    throw erro;
  }
  return data;
}

export const obterConfigPagamentos = (API_URL, token) => chamar(API_URL, token, '/config');
export const criarPixAssinaturaCadeiras = (API_URL, token, cadeirasAtivas) =>
  chamar(API_URL, token, '/pix/assinatura-cadeiras', {
    method: 'POST',
    body: JSON.stringify({ cadeiras_ativas: cadeirasAtivas }),
  });
// Valor das cadeiras novas calculado pelo servidor (o mesmo que vai para o Pix).
export const orcarCadeiras = (API_URL, token, cadeirasAtivas) =>
  chamar(API_URL, token, `/cadeiras/orcamento?cadeiras_ativas=${encodeURIComponent(cadeirasAtivas)}`);
export const criarPixMensalidade =(API_URL, token) => chamar(API_URL, token, '/pix/mensalidade', { method: 'POST' });
export const criarPixTaxaFreelancer = (API_URL, token) => chamar(API_URL, token, '/pix/taxa-freelancer', { method: 'POST' });
// Taxa de candidatura a vaga de diária: o backend valida a vaga e devolve o mesmo Pix em aberto se repetir.
// confirmacao=true: Pix para CONFIRMAR a diária quando o crédito já foi usado em outra confirmação.
export const criarPixCandidaturaVaga = (API_URL, token, vagaId, confirmacao = false) =>
  chamar(API_URL, token, '/pix/candidatura-vaga', {
    method: 'POST',
    body: JSON.stringify(confirmacao ? { vaga_id: vagaId, confirmacao: true } : { vaga_id: vagaId }),
  });
// Saldo e histórico dos créditos de candidatura (só leitura).
export const obterCreditosCandidatura = (API_URL, token) => chamar(API_URL, token, '/creditos-candidatura');
// 30 dias grátis de candidatura: situação calculada só no backend (aviso do Home do freelancer).
export const obterGratuidadeCandidatura = (API_URL, token) => chamar(API_URL, token, '/gratuidade-candidatura');
// 30 dias grátis da 1ª cadeira do proprietário: situação calculada só no backend (aviso do Home do dono).
export const obterGratuidadeCadeira = (API_URL, token) => chamar(API_URL, token, '/gratuidade-cadeira');
export const consultarCobranca =(API_URL, token, identificador) =>
  chamar(API_URL, token, `/${encodeURIComponent(identificador)}`);
