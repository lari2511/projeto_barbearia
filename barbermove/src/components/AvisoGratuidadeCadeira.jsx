import { useCallback, useEffect, useState } from 'react';
import JanelaConfirmacao from './JanelaConfirmacao';
import PagamentoPix, { usePixDisponivel } from './PagamentoPix';
import { criarPixMensalidade, obterGratuidadeCadeira } from '../utils/cobrancasPix';

// Aviso dos 30 dias grátis da 1ª cadeira no Home do PROPRIETÁRIO. Nenhuma conta de data aqui:
// status, dias restantes e data de encerramento vêm do backend (app/gratuidade_cadeira.py).
// Terminado o prazo, nada é cobrado sozinho: o dono só paga se gerar e pagar o Pix daqui
// (ou de "Adicionar cadeiras" > "Outras opções").

const INTERVALO_ATUALIZACAO_MS = 10 * 60 * 1000;

const brl = (v) => `R$ ${Number(v || 0).toFixed(2).replace('.', ',')}`;

const textoContador = (dados) => {
  if (dados.ultimo_dia) return 'ÚLTIMO DIA DA SUA GRATUIDADE';
  const n = dados.dias_restantes;
  return `FALTAM ${n} ${n === 1 ? 'DIA GRÁTIS' : 'DIAS GRÁTIS'}`;
};

export default function AvisoGratuidadeCadeira({ API_URL, token, notify, onAbrirAssinatura }) {
  const [dados, setDados] = useState(null);
  const [confirmando, setConfirmando] = useState(false);
  const [gerando, setGerando] = useState(false);
  const [cobranca, setCobranca] = useState(null);
  const pixReal = usePixDisponivel(API_URL, token);

  const carregar = useCallback(async () => {
    if (!token) return;
    try {
      setDados(await obterGratuidadeCadeira(API_URL, token));
    } catch (_) {
      // Sem resposta: o aviso não aparece (nunca inventa um prazo no aparelho).
    }
  }, [API_URL, token]);

  useEffect(() => {
    carregar();
    const intervalo = window.setInterval(carregar, INTERVALO_ATUALIZACAO_MS);
    const aoVoltar = () => document.visibilityState === 'visible' && carregar();
    document.addEventListener('visibilitychange', aoVoltar);
    return () => {
      window.clearInterval(intervalo);
      document.removeEventListener('visibilitychange', aoVoltar);
    };
  }, [carregar]);

  const gerarPix = async () => {
    setGerando(true);
    try {
      setCobranca(await criarPixMensalidade(API_URL, token));
      setConfirmando(false);
    } catch (e) {
      notify?.(e.message || 'Não foi possível gerar o Pix agora.', 'error');
    } finally {
      setGerando(false);
    }
  };

  if (!dados?.tem_gratuidade || dados.status === 'CONVERTIDO') return null;

  if (dados.status === 'GRATUITO') {
    return (
      <div
        data-testid="aviso-cadeira-gratis"
        className="rounded-2xl border border-orange-500/50 bg-gradient-to-br from-orange-500/25 via-zinc-900 to-zinc-900 p-4 space-y-2 shadow-lg shadow-orange-500/10"
      >
        <p className="text-base font-black tracking-tight text-white">🎉 SUA CADEIRA É GRÁTIS!</p>
        <p className="text-xs leading-relaxed text-zinc-200">
          Você ganhou {dados.dias_gratuitos} dias gratuitos no BarberMove para anunciar suas vagas e encontrar freelancers para sua barbearia.
        </p>
        <p className="text-xs leading-relaxed text-zinc-300">
          Aproveite esse período para experimentar a plataforma e aproveitar novas oportunidades!
        </p>
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-black/30 px-3 py-2">
          <p data-testid="aviso-cadeira-gratis-contador" className="text-sm font-black text-orange-400">
            {textoContador(dados)}
          </p>
          {dados.fim_texto && (
            <p className="text-[11px] text-zinc-400">até {dados.fim_texto}</p>
          )}
        </div>
      </div>
    );
  }

  // EXPIRADO: aviso de encerramento + contratação (só com o Pix que o dono gerar e pagar).
  const valor = dados.valor_mensalidade_devida || dados.valor_primeira_cadeira;
  return (
    <div data-testid="aviso-cadeira-gratis-encerrada" className="bm-card rounded-2xl border border-zinc-700 bg-zinc-900 p-4 space-y-2">
      <p className="text-sm font-black text-white">Seu período gratuito terminou</p>
      <p className="text-xs leading-relaxed text-zinc-300">
        {dados.fim_texto ? `Os ${dados.dias_gratuitos} dias grátis da sua cadeira terminaram em ${dados.fim_texto}. ` : ''}
        Para voltar a anunciar vagas, contrate a assinatura da sua cadeira por {brl(dados.valor_primeira_cadeira)} por mês.
        Seu histórico continua salvo.
      </p>

      {!cobranca && (
        <button
          type="button"
          data-testid="contratar-cadeira"
          disabled={pixReal === null}
          onClick={() => (pixReal ? setConfirmando(true) : onAbrirAssinatura?.())}
          className="w-full rounded-xl bg-orange-500 px-3 py-2.5 text-sm font-black text-white hover:bg-orange-600 disabled:opacity-60"
        >
          Contratar assinatura · {brl(dados.valor_primeira_cadeira)}/mês
        </button>
      )}

      {cobranca && (
        <PagamentoPix
          key={cobranca.identificador}
          token={token}
          API_URL={API_URL}
          cobranca={cobranca}
          titulo="Assinatura da sua cadeira"
          notify={notify}
          onConfirmado={() => { setCobranca(null); carregar(); }}
          onGerarNovo={gerarPix}
          onFechar={() => setCobranca(null)}
        />
      )}

      {confirmando && (
        <JanelaConfirmacao
          titulo="Contratar a assinatura da cadeira"
          testId="janela-contratar-cadeira"
          rodape={(
            <>
              <button
                type="button"
                onClick={() => setConfirmando(false)}
                className="flex-1 rounded-xl bg-zinc-800 px-3 py-2 text-sm font-bold text-zinc-200"
              >
                Agora não
              </button>
              <button
                type="button"
                data-testid="confirmar-contratar-cadeira"
                disabled={gerando}
                onClick={gerarPix}
                className="flex-1 rounded-xl bg-orange-500 px-3 py-2 text-sm font-black text-white disabled:opacity-60"
              >
                {gerando ? 'Gerando Pix…' : 'Autorizo e gerar Pix'}
              </button>
            </>
          )}
        >
          <p className="text-xs leading-relaxed text-zinc-300">
            Assinatura mensal da 1ª cadeira: <strong className="text-white">{brl(dados.valor_primeira_cadeira)} por mês</strong>.
          </p>
          {valor !== dados.valor_primeira_cadeira && (
            <p className="text-xs leading-relaxed text-zinc-300">
              Valor deste Pix (inclui outras cadeiras vencidas): <strong className="text-white">{brl(valor)}</strong>.
            </p>
          )}
          <p className="text-xs leading-relaxed text-zinc-400">
            Pagamento por Pix. A cadeira vale 1 mês a partir da confirmação do pagamento. Não há cobrança automática:
            a renovação só acontece quando você gerar e pagar um novo Pix.
          </p>
        </JanelaConfirmacao>
      )}
    </div>
  );
}
