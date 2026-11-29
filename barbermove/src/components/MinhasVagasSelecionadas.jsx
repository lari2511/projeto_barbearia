import React, { useCallback, useEffect, useState } from 'react';
import { MessageCircle, XCircle } from 'lucide-react';
import ChatVaga from './ChatVaga';
import JanelaConfirmacao from './JanelaConfirmacao';
import PagamentoPix from './PagamentoPix';
import { criarPixCandidaturaVaga } from '../utils/cobrancasPix';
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
export default function MinhasVagasSelecionadas({ API_URL, token, notify, perfilEmAnalise = false }) {
  const [vagas, setVagas] = useState([]);
  const [chatVaga, setChatVaga] = useState(null);
  const [acao, setAcao] = useState(null); // `${tipo}-${vagaId}` em andamento
  const [desistencia, setDesistencia] = useState(null); // { vaga, motivo }
  // "Recusar vaga": { vaga, etapa: 'motivo' | 'confirmar', motivo, detalhe }
  const [recusa, setRecusa] = useState(null);
  // Confirmar diária sem crédito (já usado em outra confirmação): Pix de R$ 3,00 dentro do cartão.
  const [pixConfirmacao, setPixConfirmacao] = useState(null); // { vagaId, cobranca, carregando, erro }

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

  const gerarPixConfirmacao = async (vagaId) => {
    setPixConfirmacao({ vagaId, cobranca: null, carregando: true, erro: null });
    try {
      const cobranca = await criarPixCandidaturaVaga(API_URL, token, vagaId, true);
      setPixConfirmacao({ vagaId, cobranca, carregando: false, erro: null });
    } catch (err) {
      setPixConfirmacao({ vagaId, cobranca: null, carregando: false, erro: err?.message || 'Não foi possível gerar o Pix agora.' });
    }
  };

  const confirmar = async (vaga) => {
    setAcao(`confirmar-${vaga.id}`);
    try {
      await confirmarDiaria(API_URL, token, vaga.id);
      setPixConfirmacao((atual) => (atual?.vagaId === vaga.id ? null : atual));
      avisar('Diária confirmada! O proprietário foi avisado.', 'success');
    } catch (err) {
      if (err?.status === 402) {
        // Crédito já usado em outra diária: paga R$ 3,00 e a confirmação sai em seguida.
        avisar(err.message, 'info');
        await gerarPixConfirmacao(vaga.id);
      } else {
        avisar(err?.message || 'Não foi possível concluir agora. Tente novamente.', 'error');
      }
    } finally {
      setAcao(null);
      carregar();
    }
  };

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
        else if (aguardandoChegada && vaga.cadeira_bloqueada) explicacao = 'Diária confirmada. Você já está PRESENTE nesta barbearia; ela libera a cadeira quando você chegar.';
        else if (aguardandoChegada) explicacao = 'Diária confirmada. Você já está PRESENTE nesta barbearia.';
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
                  disabled={!!acao || perfilEmAnalise}
                  title={perfilEmAnalise ? 'Seu perfil precisa ser aprovado pelo BarberMove' : undefined}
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

            {pendente && pixConfirmacao?.vagaId === vaga.id && (
              <div className="space-y-2" data-testid="pix-confirmacao">
                <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-2">
                  <p className="text-[11px] font-black uppercase tracking-wide text-amber-300">Taxa para confirmar: R$ 3,00</p>
                  <p className="text-[11px] text-amber-50/90">
                    Seu crédito já foi usado em outra diária confirmada. Assim que o pagamento for aprovado, esta diária é confirmada.
                  </p>
                </div>
                {pixConfirmacao.carregando && <p className="text-xs text-zinc-300">Gerando o Pix...</p>}
                {pixConfirmacao.erro && (
                  <div className="flex items-center gap-2">
                    <p className="flex-1 text-xs text-red-300">{pixConfirmacao.erro}</p>
                    <button type="button" onClick={() => gerarPixConfirmacao(vaga.id)} className="rounded-lg bg-zinc-800 px-3 py-2 text-xs font-bold text-white">
                      Tentar de novo
                    </button>
                  </div>
                )}
                {pixConfirmacao.cobranca && (
                  <PagamentoPix
                    key={pixConfirmacao.cobranca.identificador}
                    token={token}
                    API_URL={API_URL}
                    cobranca={pixConfirmacao.cobranca}
                    titulo="Pagamento para confirmar a diária"
                    notify={notify}
                    rotuloCopiar="Copiar código Pix"
                    mensagemConfirmado="✅ Pagamento confirmado. Confirmando a diária..."
                    onConfirmado={() => confirmar(vaga)}
                    onGerarNovo={() => gerarPixConfirmacao(vaga.id)}
                    onFechar={() => setPixConfirmacao(null)}
                  />
                )}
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

      {recusa && (
        <JanelaConfirmacao
          titulo="Recusar vaga"
          testId="modal-recusar-vaga"
          idConteudo="modal-recusar-conteudo"
          rodape={recusa.etapa === 'motivo' ? (
            <>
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
            </>
          ) : (
            <>
              <button type="button" onClick={() => setRecusa((r) => ({ ...r, etapa: 'motivo' }))} className="flex-1 rounded-lg bg-zinc-800 px-3 py-2.5 text-xs font-bold text-white">
                Voltar
              </button>
              <button type="button" data-testid="confirmar-recusa" onClick={concluirRecusa} className="flex-1 rounded-lg bg-red-600 px-3 py-2.5 text-xs font-black text-white">
                Sim, recusar vaga
              </button>
            </>
          )}
        >
          {recusa.etapa === 'motivo' ? (
            <>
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
            </>
          ) : (
            <p className="text-xs text-zinc-300">
              Confirma a recusa da diária da <b>{recusa.vaga.barbearia_nome}</b>? Motivo: {textoMotivoRecusa(recusa)}.
              {' '}Seu crédito de candidatura continua disponível.
            </p>
          )}
        </JanelaConfirmacao>
      )}

      {desistencia && (
        <JanelaConfirmacao
          titulo="Desistir da diária?"
          testId="modal-desistir-diaria"
          rodape={
            <>
              <button type="button" onClick={() => setDesistencia(null)} className="flex-1 rounded-lg bg-zinc-800 px-3 py-2.5 text-xs font-bold text-white">
                Voltar
              </button>
              <button type="button" onClick={concluirDesistencia} className="flex-1 rounded-lg bg-red-600 px-3 py-2.5 text-xs font-black text-white">
                Confirmar desistência
              </button>
            </>
          }
        >
          <p className="text-xs text-zinc-300">
            A diária da {desistencia.vaga.barbearia_nome} será encerrada e o proprietário será avisado na hora.
            O crédito de R$ 3,00 usado nesta diária não é devolvido automaticamente.
          </p>
          <textarea
            value={desistencia.motivo}
            onChange={(e) => setDesistencia((d) => ({ ...d, motivo: e.target.value.slice(0, 500) }))}
            onFocus={(e) => e.target.scrollIntoView({ block: 'center', behavior: 'smooth' })}
            placeholder="Motivo (opcional)"
            rows={3}
            className="w-full rounded-lg border border-zinc-700 bg-black/40 p-2 text-xs text-white"
          />
        </JanelaConfirmacao>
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
