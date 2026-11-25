import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { MessageCircle, XCircle } from 'lucide-react';
import ChatVaga from './ChatVaga';
import {
  aoReceberMensagemVaga,
  buscarMinhasSelecoes,
  confirmarDiaria,
  desistirDiaria,
  MOTIVOS_RECUSAR_VAGA,
  recusarSelecao,
  textoPercentual,
} from '../utils/vagas';

const INTERVALO_ATUALIZACAO_MS = 15000;

const textoDia = (iso) => {
  if (!iso) return 'hoje';
  const [, m, d] = String(iso).split('-');
  return `${d}/${m}`;
};

// Vagas para as quais o freelancer foi selecionado. Diária: a seleção só vale depois que ele
// CONFIRMA (ou RECUSA); depois de confirmar, pode DESISTIR. Todas as regras ficam no backend.
export default function MinhasVagasSelecionadas({ API_URL, token, notify }) {
  const [vagas, setVagas] = useState([]);
  const [chatVaga, setChatVaga] = useState(null);
  const [acao, setAcao] = useState(null); // `${tipo}-${vagaId}` em andamento
  const [desistencia, setDesistencia] = useState(null); // { vaga, motivo }
  // "Recusar vaga": { vaga, etapa: 'motivo' | 'confirmar', motivo, detalhe }
  const [recusa, setRecusa] = useState(null);

  const avisar = (texto, tipo) => (notify ? notify(texto, tipo) : null);

  const carregar = useCallback(async () => {
    try {
      const lista = await buscarMinhasSelecoes(API_URL, token);
      setVagas(Array.isArray(lista) ? lista : []);
    } catch (_error) {
      // Mantem a ultima lista carregada; tenta de novo no proximo ciclo.
    }
  }, [API_URL, token]);

  useEffect(() => {
    if (!token) return undefined;
    carregar();
    const intervalo = window.setInterval(carregar, INTERVALO_ATUALIZACAO_MS);
    const pararDeOuvir = aoReceberMensagemVaga(carregar);
    return () => {
      window.clearInterval(intervalo);
      pararDeOuvir();
    };
  }, [carregar, token]);

  const executar = async (chave, fn, sucesso) => {
    setAcao(chave);
    try {
      await fn();
      avisar(sucesso, 'success');
    } catch (err) {
      avisar(err?.message || 'Não foi possível concluir agora. Tente novamente.', 'error');
    } finally {
      setAcao(null);
      carregar();
    }
  };

  const confirmar = (vaga) => executar(
    `confirmar-${vaga.id}`,
    () => confirmarDiaria(API_URL, token, vaga.id),
    'Diária confirmada! O proprietário foi avisado.',
  );

  const motivoRecusaValido = (r) => !!r?.motivo && (r.motivo !== 'outro' || r.detalhe.trim().length > 0);
  const textoMotivoRecusa = (r) => {
    const base = MOTIVOS_RECUSAR_VAGA.find((m) => m.valor === r.motivo)?.texto;
    return r.motivo === 'outro' && r.detalhe.trim() ? r.detalhe.trim() : base;
  };

  const concluirRecusa = () => {
    const { vaga, motivo, detalhe } = recusa;
    setRecusa(null);
    executar(
      `recusar-${vaga.id}`,
      () => recusarSelecao(API_URL, token, vaga.id, { motivo, motivo_detalhe: motivo === 'outro' ? detalhe.trim() : null }),
      'Vaga recusada. O proprietário foi avisado e seu crédito continua disponível.',
    );
  };

  const concluirDesistencia = () => {
    const { vaga, motivo } = desistencia;
    setDesistencia(null);
    executar(
      `desistir-${vaga.id}`,
      () => desistirDiaria(API_URL, token, vaga.id, motivo.trim()),
      'Desistência registrada. O proprietário foi avisado.',
    );
  };

  if (vagas.length === 0 && !chatVaga) return null;

  return (
    <div className="rounded-2xl border border-emerald-600/40 bg-emerald-950/10 p-4 space-y-2" data-testid="minhas-vagas">
      <p className="text-xs font-bold text-emerald-300 uppercase tracking-wide">Você foi escolhido</p>
      {vagas.map((vaga) => {
        const pendente = vaga.status === 'aguardando_confirmacao';
        const aguardandoChegada = vaga.status === 'aguardando_desbloqueio';
        const podeDesistir = aguardandoChegada && vaga.tipo_servico === 'vaga_diaria';
        const chatLiberado = vaga.chat_liberado ?? !pendente;
        let explicacao = 'Cadeira liberada.';
        if (pendente) explicacao = 'Você foi selecionado para esta diária. Confirme se puder comparecer. O chat com a barbearia é liberado depois da confirmação.';
        else if (aguardandoChegada && vaga.cadeira_bloqueada) explicacao = 'Diária confirmada. A barbearia libera a cadeira quando você chegar.';
        else if (aguardandoChegada) explicacao = 'Diária confirmada. Ao chegar, marque-se como PRESENTE nesta barbearia.';
        return (
          <div key={vaga.id} className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-3 space-y-2">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm font-bold text-white truncate">{vaga.barbearia_nome}</p>
                <p className="text-[11px] text-zinc-400">Diária de {textoDia(vaga.dia)}</p>
                {textoPercentual(vaga.percentual_freelancer) && (
                  <p className="text-xs font-semibold text-emerald-300">
                    Combinado: {textoPercentual(vaga.percentual_freelancer)} de cada serviço realizado
                  </p>
                )}
                <p className="text-xs text-zinc-400">{explicacao}</p>
              </div>
              {/* Chat só depois de CONFIRMAR a diária (o backend também recusa antes disso). */}
              {chatLiberado && (
              <button
                type="button"
                onClick={() => setChatVaga({ id: vaga.id, titulo: vaga.barbearia_nome })}
                className="relative shrink-0 inline-flex items-center gap-1 rounded-lg bg-zinc-800 px-3 py-2 text-xs font-bold text-white hover:bg-zinc-700"
              >
                <MessageCircle size={14} /> Chat
                {vaga.nao_lidas > 0 && (
                  <span className="absolute -top-1.5 -right-1.5 min-w-[16px] h-4 px-1 rounded-full bg-orange-500 text-[9px] font-black flex items-center justify-center">
                    {vaga.nao_lidas}
                  </span>
                )}
              </button>
              )}
            </div>

            {pendente && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  data-testid="confirmar-diaria"
                  onClick={() => confirmar(vaga)}
                  disabled={!!acao}
                  className="flex-1 min-w-[130px] rounded-lg bg-emerald-600 px-3 py-2 text-xs font-black text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  CONFIRMAR DIÁRIA
                </button>
                <button
                  type="button"
                  data-testid="recusar-vaga"
                  onClick={() => setRecusa({ vaga, etapa: 'motivo', motivo: '', detalhe: '' })}
                  disabled={!!acao}
                  className="flex-1 min-w-[130px] inline-flex items-center justify-center gap-1.5 rounded-lg bg-red-600 px-3 py-2 text-xs font-black text-white hover:bg-red-500 disabled:opacity-50"
                >
                  <XCircle size={14} /> Recusar vaga
                </button>
              </div>
            )}

            {podeDesistir && (
              <button
                type="button"
                data-testid="desistir-diaria"
                onClick={() => setDesistencia({ vaga, motivo: '' })}
                disabled={!!acao}
                className="w-full rounded-lg border border-zinc-700 px-3 py-1.5 text-[11px] font-bold text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
              >
                DESISTIR DA DIÁRIA
              </button>
            )}
          </div>
        );
      })}

      {recusa && createPortal(
        // Portal no <body> e acima da barra inferior (z-50 no painel): abre no alto da tela,
        // respeita a área segura e limita a altura à tela visível. Os motivos rolam por dentro;
        // título e botões ficam sempre à vista.
        <div
          className="fixed inset-0 z-[2400] flex items-start justify-center bg-black/70 px-4"
          style={{
            paddingTop: 'calc(env(safe-area-inset-top, 0px) + 24px)',
            paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 16px)',
          }}
          role="dialog"
          aria-modal="true"
          aria-labelledby="titulo-recusar-vaga"
          data-testid="modal-recusar-vaga"
        >
          <div className="flex w-full max-w-sm max-h-full flex-col overflow-hidden rounded-2xl border border-zinc-700 bg-zinc-900 shadow-2xl">
            <p id="titulo-recusar-vaga" className="shrink-0 px-4 pt-4 pb-2 text-sm font-black text-white">Recusar vaga</p>
            {recusa.etapa === 'motivo' ? (
              <>
                <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-3 space-y-3" data-testid="modal-recusar-conteudo">
                  <p className="text-xs text-zinc-300">
                    Tem certeza de que deseja recusar esta vaga? O proprietário da barbearia será notificado.
                  </p>
                  <p className="text-[11px] font-bold text-zinc-400 uppercase">Motivo (obrigatório)</p>
                  <div className="space-y-0.5">
                    {MOTIVOS_RECUSAR_VAGA.map((m) => (
                      <label key={m.valor} className="flex items-center gap-2 rounded-lg py-1.5 text-xs text-zinc-200">
                        <input
                          type="radio"
                          name="motivo-recusar-vaga"
                          value={m.valor}
                          checked={recusa.motivo === m.valor}
                          onChange={() => setRecusa((r) => ({ ...r, motivo: m.valor }))}
                          className="shrink-0"
                        />
                        {m.texto}
                      </label>
                    ))}
                  </div>
                  {recusa.motivo === 'outro' && (
                    <textarea
                      value={recusa.detalhe}
                      onChange={(e) => setRecusa((r) => ({ ...r, detalhe: e.target.value.slice(0, 500) }))}
                      onFocus={(e) => e.target.scrollIntoView({ block: 'center', behavior: 'smooth' })}
                      placeholder="Descreva o motivo"
                      rows={3}
                      className="w-full rounded-lg border border-zinc-700 bg-black/40 p-2 text-xs text-white"
                    />
                  )}
                </div>
                <div className="shrink-0 flex gap-2 border-t border-zinc-800 px-4 py-3">
                  <button type="button" onClick={() => setRecusa(null)} className="flex-1 rounded-lg bg-zinc-800 px-3 py-2.5 text-xs font-bold text-white">
                    Voltar
                  </button>
                  <button
                    type="button"
                    disabled={!motivoRecusaValido(recusa)}
                    onClick={() => setRecusa((r) => ({ ...r, etapa: 'confirmar' }))}
                    className="flex-1 rounded-lg bg-red-600 px-3 py-2.5 text-xs font-black text-white disabled:opacity-40"
                  >
                    Continuar
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-3">
                  <p className="text-xs text-zinc-300">
                    Confirma a recusa da diária da <b>{recusa.vaga.barbearia_nome}</b>? Motivo: {textoMotivoRecusa(recusa)}.
                    {' '}Seu crédito de candidatura continua disponível.
                  </p>
                </div>
                <div className="shrink-0 flex gap-2 border-t border-zinc-800 px-4 py-3">
                  <button type="button" onClick={() => setRecusa((r) => ({ ...r, etapa: 'motivo' }))} className="flex-1 rounded-lg bg-zinc-800 px-3 py-2.5 text-xs font-bold text-white">
                    Voltar
                  </button>
                  <button type="button" data-testid="confirmar-recusa" onClick={concluirRecusa} className="flex-1 rounded-lg bg-red-600 px-3 py-2.5 text-xs font-black text-white">
                    Sim, recusar vaga
                  </button>
                </div>
              </>
            )}
          </div>
        </div>,
        document.body,
      )}

      {desistencia && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-sm rounded-2xl border border-zinc-700 bg-zinc-900 p-4 space-y-3">
            <p className="text-sm font-black text-white">Desistir da diária?</p>
            <p className="text-xs text-zinc-300">
              A diária da {desistencia.vaga.barbearia_nome} será encerrada e o proprietário será avisado na hora.
              O crédito de R$ 3,00 usado nesta diária não é devolvido automaticamente.
            </p>
            <textarea
              value={desistencia.motivo}
              onChange={(e) => setDesistencia((d) => ({ ...d, motivo: e.target.value.slice(0, 500) }))}
              placeholder="Motivo (opcional)"
              rows={3}
              className="w-full rounded-lg border border-zinc-700 bg-black/40 p-2 text-xs text-white"
            />
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setDesistencia(null)}
                className="flex-1 rounded-lg bg-zinc-800 px-3 py-2 text-xs font-bold text-white"
              >
                Voltar
              </button>
              <button
                type="button"
                onClick={concluirDesistencia}
                className="flex-1 rounded-lg bg-red-600 px-3 py-2 text-xs font-black text-white"
              >
                Confirmar desistência
              </button>
            </div>
          </div>
        </div>
      )}

      {chatVaga && (
        <ChatVaga
          token={token}
          apiBase={API_URL}
          vagaId={chatVaga.id}
          titulo={chatVaga.titulo}
          onFechar={() => { setChatVaga(null); carregar(); }}
        />
      )}
    </div>
  );
}
