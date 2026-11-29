import { formatarDataSP, formatarHoraSP, formatarDataHoraSP } from '../utils/dataHora';
import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { Home, ClipboardList, Star, User, CreditCard, LogOut, CheckCircle, XCircle, DollarSign, Copy, Phone, Scissors, MapPin, RefreshCw, Bell } from 'lucide-react';
import { useApp } from '../contexts/AppContext';
import { getApiBaseUrl, getWsBaseUrl, resolveMediaUrl } from '../utils/api';
import { obterLocalizacaoAtual } from '../utils/location';
import AbaPadronizadaAvaliacoes from './AbaPadronizadaAvaliacoes';
import AvaliacaoModal from './AvaliacaoModal';
import AvaliacoesDiariaPendentes from './AvaliacoesDiariaPendentes';
import TelaPerfilUsuario from './TelaPerfilUsuario';
import PagamentoDiarioFreelancer from './PagamentoDiarioFreelancer';
import AlterarServicoFreelancer from './AlterarServicoFreelancer';
import TrackingPanel from './TrackingPanel';
import ChatRoom from './ChatRoom';
import ProfileCard from './ProfileCard';
import { EstruturaDaVaga } from './EstruturaBarbearia';
import MinhasVagasSelecionadas from './MinhasVagasSelecionadas';
import CronometroAtendimento, { parseDataServidorUTC } from './CronometroAtendimento';
import BotaoVoltar from './BotaoVoltar';
import { useBackHandler } from '../utils/useBackHandler';
import { avisarMensagemVaga, recusarVagaDireta, textoPercentual } from '../utils/vagas';
import PagamentoPix from './PagamentoPix';
import CreditosCandidatura from './CreditosCandidatura';
import AvisoGratuidade from './AvisoGratuidade';
import { criarPixCandidaturaVaga } from '../utils/cobrancasPix';

const TIPO_VAGA_DIARIA = 'vaga_diaria'; // app/vagas.py
// Regioes da capital (app/sao_paulo_capital.py), na ordem em que as vagas de diaria aparecem.
const ORDEM_REGIOES_SP = ['Zona Leste', 'Zona Sul', 'Zona Norte', 'Zona Oeste', 'Centro'];

function Avatar({ nome, foto, API_URL, size = 44 }) {
  const url = foto ? resolveMediaUrl(foto, API_URL) : '';
  const iniciais = (nome || '?').trim().split(/\s+/).slice(0, 2).map((p) => p[0]).join('').toUpperCase();
  if (url) {
    return (
      <img
        src={url}
        alt={nome || 'Cliente'}
        style={{ width: size, height: size }}
        className="rounded-full object-cover border border-zinc-700 shrink-0"
      />
    );
  }
  return (
    <div
      style={{ width: size, height: size }}
      className="rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center text-xs font-bold text-zinc-300 shrink-0"
    >
      {iniciais || '?'}
    </div>
  );
}

export default function PainelBarberMovePremium({ token: tokenProp, logout: logoutProp, API_URL: apiUrlProp, notify: notifyProp }) {
  const { user, logout: ctxLogout, token: ctxToken, notify: ctxNotify } = useApp();
  const token = tokenProp || ctxToken;
  const logout = logoutProp || ctxLogout;
  const notify = notifyProp || ctxNotify || ((msg, type) => console.log(`[${type}]`, msg));
  const API_URL = apiUrlProp || getApiBaseUrl();

  const TABS = ['inicio', 'chamados', 'perfil'];
  const PERFIL_SECTIONS = ['dados', 'carteira', 'avaliacoes'];
  const FILTROS_HISTORICO = [
    { id: 'todos', label: 'Todos' },
    { id: 'hoje', label: 'Hoje' },
    { id: 'semana', label: 'Semana' },
    { id: 'mes', label: 'Mês' },
  ];
  const [tab, setTab] = useState(() => {
    const s = localStorage.getItem('barbeiro_dashboard_tab') || 'inicio';
    return TABS.includes(s) ? s : 'inicio';
  });
  const [perfilSection, setPerfilSection] = useState('dados');
  const [chamados, setChamados] = useState([]);
  const [chamadoAtivo, setChamadoAtivo] = useState(null);

  // Servico(s) do chamado ativo (lista quando o cliente contratou varios servicos no mesmo grupo_id).
  const membrosGrupoAtivo = useMemo(() => {
    if (!chamadoAtivo) return [];
    const base = Array.isArray(chamados) ? chamados : [];
    return chamadoAtivo.grupo_id
      ? base.filter((c) => c.grupo_id === chamadoAtivo.grupo_id && String(c.status || '').toLowerCase() !== 'cancelado')
      : [chamadoAtivo];
  }, [chamadoAtivo, chamados]);

  const servicoNomeAtivo = useMemo(() => {
    const nomes = membrosGrupoAtivo.map((m) => m?.servico_nome || m?.descricao).filter(Boolean);
    return [...new Set(nomes)].join(' + ');
  }, [membrosGrupoAtivo]);

  const valorTotalAtivo = useMemo(
    () => membrosGrupoAtivo.reduce((soma, m) => soma + (Number(m?.valor) || 0), 0),
    [membrosGrupoAtivo]
  );

  const duracaoTotalAtivo = useMemo(
    () => membrosGrupoAtivo.reduce((soma, m) => soma + (Number(m?.duracao_minutos) || 0), 0),
    [membrosGrupoAtivo]
  );
  const [minhaPosicao, setMinhaPosicao] = useState(null);
  const [ganhos, setGanhos] = useState(null);
  const [pixQuitacao, setPixQuitacao] = useState(null);
  const [pagamentoDiario, setPagamentoDiario] = useState(null);
  const [processandoQuitacao, setProcessandoQuitacao] = useState(false);
  const [processandoSaque, setProcessandoSaque] = useState(false);
  const [perfil, setPerfil] = useState(user || null);
  const [vagasRelampago, setVagasRelampago] = useState([]);
  const [aceitandoVagaId, setAceitandoVagaId] = useState(null);
  // Taxa de candidatura (vaga de diária): Pix aberto abaixo do card da vaga. { vagaId, direta, cobranca, carregando, erro }
  const [pixCandidatura, setPixCandidatura] = useState(null);
  const [vagasCandidatadas, setVagasCandidatadas] = useState(() => new Set()); // ids de vaga que este freelancer ja se candidatou
  const [versaoCreditos, setVersaoCreditos] = useState(0); // recarrega o card de créditos de candidatura
  // Sino de notificações (fonte única: Notificacao) — mesmo sistema já usado
  // no painel da barbearia (novo chamado, agendamento, vaga de cadeira, etc).
  const [notificacoes, setNotificacoes] = useState([]);
  const [notificacoesAbertas, setNotificacoesAbertas] = useState(false);
  const naoLidasCount = notificacoes.filter((n) => !n.lido).length;
  const [agoraMs, setAgoraMs] = useState(Date.now());
  const [isPaused, setIsPaused] = useState(false);
  const [pausadoEmMs, setPausadoEmMs] = useState(null);
  const [pausaAcumuladaMs, setPausaAcumuladaMs] = useState(0);
  const [alternandoPausa, setAlternandoPausa] = useState(false);
  const [verHistorico, setVerHistorico] = useState(false);
  const [filtroHistorico, setFiltroHistorico] = useState('todos');
  const [chamadoParaFinalizarId, setChamadoParaFinalizarId] = useState(null);
  const [barbeariaParaAvaliar, setBarbeariaParaAvaliar] = useState(null); // { id, nome }
  const [barbeariasProximas, setBarbeariasProximas] = useState([]); // visibilidade: barbearias BarberMove na regiao
  const [totalBarbeariasCadastradas, setTotalBarbeariasCadastradas] = useState(null); // total real na plataforma, sem filtro de distancia
  const [barbeariaPerfilModal, setBarbeariaPerfilModal] = useState(null); // { usuario_id, nome } — perfil publico da barbearia
  const scrollRef = useRef(null);
  const ultimaSyncGpsRef = useRef(0);
  const barbeariaPresenteRef = useRef(null); // ultima barbearia onde o freelancer esteve presente
  // Barbearias com avaliação de DIÁRIA ainda pendente: o cartão AVALIAR BARBEARIA já cobre, sem popup extra.
  const barbeariasComDiariaPendenteRef = useRef(new Set());
  const guardarPendentesDiaria = useCallback((lista) => {
    barbeariasComDiariaPendenteRef.current = new Set((lista || []).map((p) => p.barbearia_id));
  }, []);
  // Muda a cada pausar/retomar: polling que saiu antes disso traz horarios velhos e é descartado.
  const pausaSeqRef = useRef(0);

  // Uma avaliacao de barbearia por dia (backend valida de verdade; isto e so
  // pra esconder a opcao na hora, com a data local do aparelho como chave).
  const dataHojeChave = () => new Date().toISOString().slice(0, 10);

  const barbeariaAvaliada = useCallback((barbeariaId) => {
    try {
      const brutos = JSON.parse(localStorage.getItem('bm_freela_aval_barbearia') || '[]');
      const hoje = dataHojeChave();
      return Array.isArray(brutos) && brutos.some((item) => item?.id === barbeariaId && item?.data === hoje);
    } catch (_e) {
      return false;
    }
  }, []);

  const marcarBarbeariaAvaliada = useCallback((barbeariaId) => {
    try {
      const brutos = JSON.parse(localStorage.getItem('bm_freela_aval_barbearia') || '[]');
      const hoje = dataHojeChave();
      const lista = (Array.isArray(brutos) ? brutos : []).filter((item) => item?.data === hoje);
      if (!lista.some((item) => item?.id === barbeariaId)) {
        lista.push({ id: barbeariaId, data: hoje });
      }
      localStorage.setItem('bm_freela_aval_barbearia', JSON.stringify(lista.slice(-50)));
    } catch (_e) {
      // sem persistencia entre sessoes
    }
  }, []);

  const enviarAvaliacaoBarbearia = useCallback(async ({ nota, comentario }) => {
    if (!barbeariaParaAvaliar?.id) return false;
    try {
      const res = await fetch(`${API_URL}/api/v1/avaliacoes/barbearia/${barbeariaParaAvaliar.id}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ chamado_id: null, nota, comentario: comentario || null }),
      });
      if (!res.ok) {
        const erro = await res.json().catch(() => ({}));
        notify(erro.detail || 'Nao foi possivel enviar a avaliacao', 'error');
        return false;
      }
      marcarBarbeariaAvaliada(barbeariaParaAvaliar.id);
      setBarbeariaParaAvaliar(null);
      notify('Barbearia avaliada. Obrigado!', 'success');
      return true;
    } catch (_e) {
      notify('Erro de conexao ao enviar avaliacao', 'error');
      return false;
    }
  }, [API_URL, token, notify, barbeariaParaAvaliar, marcarBarbeariaAvaliada]);

  const atualizarStatusRadar = useCallback(async (isOnline) => {
    if (!token) return;
    try {
      await fetch(`${API_URL}/api/v1/on-demand/ligar-radar`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ is_online: isOnline }),
      });
    } catch (_) {
      // polling continua funcionando mesmo sem sincronizar status
    }
  }, [token, API_URL]);

  const handleLogout = useCallback(async () => {
    await atualizarStatusRadar(false);
    logout();
  }, [atualizarStatusRadar, logout]);

  const obterChavePausa = useCallback((id) => `barbermove.timer.pause.${id}`, []);

  const calcularTempoRestanteMs = useCallback((chamado) => {
    if (!chamado) return null;
    const fim = chamado.data_hora_fim ? parseDataServidorUTC(chamado.data_hora_fim) : NaN;
    if (!Number.isFinite(fim)) return null;

    // data_hora_fim já inclui as pausas encerradas (o backend empurra ao retomar).
    const pausaAtualMs = isPaused && pausadoEmMs ? (agoraMs - pausadoEmMs) : 0;
    return fim - agoraMs + pausaAtualMs;
  }, [agoraMs, isPaused, pausadoEmMs, parseDataServidorUTC]);

  const [pedindoNovaAnalise, setPedindoNovaAnalise] = useState(false);
  const carregarPerfilRef = useRef(null);
  const solicitarNovaAnalise = useCallback(async () => {
    if (!token || pedindoNovaAnalise) return;
    setPedindoNovaAnalise(true);
    try {
      const res = await fetch(`${API_URL}/api/v1/usuarios/me/solicitar-nova-analise`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Não foi possível enviar agora.');
      notify?.(data?.mensagem || 'Seu cadastro voltou para análise.', 'success');
      await carregarPerfilRef.current?.();
    } catch (e) {
      notify?.(e?.message || 'Não foi possível enviar agora.', 'error');
    } finally {
      setPedindoNovaAnalise(false);
    }
  }, [token, API_URL, notify, pedindoNovaAnalise]);

  const carregarPerfil = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/usuarios/perfil-completo`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json().catch(() => null);
      if (data) setPerfil(data);
    } catch (_) {
      // sem bloqueio de UX por falha pontual
    }
  }, [token, API_URL]);
  carregarPerfilRef.current = carregarPerfil;

  const handleStatusAtualizado = useCallback((novoPerfil) => {
    if (!novoPerfil || typeof novoPerfil !== 'object') return;

    const statusAtualNormalizado = String(novoPerfil.status_atual || '').trim().toLowerCase();
    const isPresente = statusAtualNormalizado
      ? statusAtualNormalizado === 'presente'
      : Boolean(novoPerfil.presente_em_local);
    const isOnline = statusAtualNormalizado
      ? statusAtualNormalizado === 'online' || statusAtualNormalizado === 'presente'
      : Boolean(novoPerfil.online_regiao || novoPerfil.disponivel || novoPerfil.presente_em_local);

    setPerfil((atual) => {
      const estavaPresente = Boolean(atual?.presente_em_local);
      const barbeariaAnteriorId = atual?.barbearia_atual_id || barbeariaPresenteRef.current?.id || null;
      const barbeariaAnteriorNome = atual?.barbearia_atual_nome || barbeariaPresenteRef.current?.nome || '';

      if (isPresente && (novoPerfil.barbearia_atual_id || atual?.barbearia_atual_id)) {
        barbeariaPresenteRef.current = {
          id: novoPerfil.barbearia_atual_id || atual?.barbearia_atual_id,
          nome: novoPerfil.barbearia_atual_nome || atual?.barbearia_atual_nome || '',
        };
      }

      // Saiu da barbearia (presente -> disponivel/offline): oferecer avaliacao da barbearia
      if (estavaPresente && !isPresente && barbeariaAnteriorId && !barbeariaAvaliada(barbeariaAnteriorId)
        && !barbeariasComDiariaPendenteRef.current.has(barbeariaAnteriorId)) {
        setBarbeariaParaAvaliar({ id: barbeariaAnteriorId, nome: barbeariaAnteriorNome });
      }

      return {
        ...(atual || {}),
        ...novoPerfil,
        presente_em_local: isPresente,
        online_regiao: isOnline,
        disponivel: isOnline,
        saida_pendente: novoPerfil.saida_pendente ?? (isPresente ? (atual?.saida_pendente || null) : null),
        barbearia_atual_nome: isPresente ? (novoPerfil.barbearia_atual_nome || atual?.barbearia_atual_nome || '') : '',
        barbearia_atual_id: isPresente ? (novoPerfil.barbearia_atual_id || atual?.barbearia_atual_id || null) : null,
      };
    });
  }, [barbeariaAvaliada]);

  const textoStatusTopo = (() => {
    if (perfil?.presente_em_local) {
      const base = perfil?.barbearia_atual_nome
        ? `PRESENTE NA BARBEARIA ${String(perfil.barbearia_atual_nome).toUpperCase()}`
        : 'PRESENTE NA BARBEARIA';
      if (perfil?.saida_pendente) {
        return `${base} · saindo em breve`;
      }
      return base;
    }

    if (perfil?.online_regiao || perfil?.disponivel) {
      return 'Disponível na região';
    }

    return 'Offline';
  })();
  
  // Buscar perfil completo
  useEffect(() => {
    carregarPerfil();
  }, [carregarPerfil]);

  useBackHandler(() => {
    if (notificacoesAbertas) {
      setNotificacoesAbertas(false);
      return true;
    }
    if (barbeariaPerfilModal) {
      setBarbeariaPerfilModal(null);
      return true;
    }
    if (tab === 'perfil' && perfilSection !== 'dados') {
      setPerfilSection('dados');
      return true;
    }
    if (tab !== 'inicio') {
      setTab('inicio');
      return true;
    }
    return false;
  }, [tab, perfilSection, barbeariaPerfilModal, notificacoesAbertas]);

  const carregarGanhos = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/freelancer/comissoes/relatorio`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setGanhos(await res.json());
    } catch (_) {}
  }, [token, API_URL]);

  const abrirPerfil = useCallback((section = 'dados') => {
    setPerfilSection(PERFIL_SECTIONS.includes(section) ? section : 'dados');
    setTab('perfil');
    if (section === 'carteira') carregarGanhos();
  }, [carregarGanhos]);

  useEffect(() => { localStorage.setItem('barbeiro_dashboard_tab', tab); }, [tab]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTo({ top: 0, behavior: 'auto' });
    }
  }, [tab, perfilSection]);

  useEffect(() => {
    if (isPaused) return undefined;

    const t = setInterval(() => setAgoraMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, [isPaused]);

  // GPS contínuo
  useEffect(() => {
    if (!navigator.geolocation) return undefined;
    let watchId = null;
    let cancelled = false;

    const iniciarWatch = () => {
      if (cancelled) return;
      watchId = navigator.geolocation.watchPosition(
        (pos) => setMinhaPosicao({ latitude: pos.coords.latitude, longitude: pos.coords.longitude }),
        (err) => {
          console.error('[GPS freelancer] falha no watchPosition', err);
        },
        { enableHighAccuracy: true, maximumAge: 5000 }
      );
    };

    // No app nativo, o navigator.geolocation cru so funciona depois que a
    // permissao foi pedida via plugin do Capacitor - sem isso, o watchPosition
    // fica preso sem nunca chamar sucesso nem erro (GPS "parado" pra sempre).
    if (typeof window !== 'undefined' && window.Capacitor?.isNativePlatform?.()) {
      import('@capacitor/geolocation')
        .then(async ({ Geolocation }) => {
          try {
            const permissao = await Geolocation.requestPermissions();
            if (permissao?.location === 'denied' && permissao?.coarseLocation === 'denied') {
              notify?.('Permissão de localização negada. Ative nas configurações do celular pra aparecer disponível.', 'error');
              return;
            }
          } catch (err) {
            console.error('[GPS freelancer] falha ao pedir permissao via Capacitor', err);
          }
          iniciarWatch();
        })
        .catch(() => iniciarWatch());
    } else {
      iniciarWatch();
    }

    return () => {
      cancelled = true;
      if (watchId != null) navigator.geolocation.clearWatch(watchId);
    };
  }, [notify]);

  useEffect(() => {
    if (!token) return;
    atualizarStatusRadar(true);
  }, [token, atualizarStatusRadar]);

  useEffect(() => {
    if (!token || !minhaPosicao?.latitude || !minhaPosicao?.longitude) return;

    const agora = Date.now();
    if (agora - ultimaSyncGpsRef.current < 8000) return;
    ultimaSyncGpsRef.current = agora;

    fetch(`${API_URL}/api/v1/on-demand/atualizar-localizacao`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        latitude: minhaPosicao.latitude,
        longitude: minhaPosicao.longitude,
      }),
    }).catch(() => {
      // mantem silencioso para nao poluir UX com erro intermitente de GPS/rede
    });
  }, [token, API_URL, minhaPosicao]);

  const carregarChamados = useCallback(async () => {
    if (!token) return;
    const seqInicio = pausaSeqRef.current;
    try {
      let res = await fetch(`${API_URL}/api/v1/barbeiro/agendamentos/meus`, {
        headers: { Authorization: `Bearer ${token}` },
      });

      // Compatibilidade com ambientes legados: se falhar, tenta chamados abertos.
      if (!res.ok) {
        res = await fetch(`${API_URL}/api/v1/chamados/abertos`, {
          headers: { Authorization: `Bearer ${token}` },
        });
      }

      if (!res.ok) {
        setChamados([]);
        setChamadoAtivo(null);
        return;
      }

      const data = await res.json();
      // Um pausar/retomar aconteceu durante esta requisição: os horários podem ser de
      // antes dele. Descarta; o próximo polling (8s) já vem certo.
      if (pausaSeqRef.current !== seqInicio) return;
      const lista = Array.isArray(data) ? data : [];
      setChamados(lista);
      const prioridadeStatus = { em_atendimento: 3, confirmado: 2, aceito: 2, pendente: 1 };
      const candidatos = lista.filter(c => !['concluido','concluído','cancelado'].includes((c.status||'').toLowerCase()));
      const ativo = candidatos.sort((a, b) => {
        const pa = prioridadeStatus[(a.status || '').toLowerCase()] || 0;
        const pb = prioridadeStatus[(b.status || '').toLowerCase()] || 0;
        if (pb !== pa) return pb - pa;
        const da = new Date(a.data_hora_inicio || a.data_agendamento || 0);
        const db_ = new Date(b.data_hora_inicio || b.data_agendamento || 0);
        return da - db_;
      })[0] || null;
      setChamadoAtivo(ativo);
    } catch (_) {}
  }, [token, API_URL]);

  const copiarTexto = useCallback(async (texto) => {
    try {
      await navigator.clipboard.writeText(texto || '');
      notify('Código PIX copiado', 'success');
    } catch (_err) {
      notify('Não foi possível copiar', 'error');
    }
  }, [notify]);

  const gerarPixQuitacao = async () => {
    try {
      setProcessandoQuitacao(true);
      const res = await fetch(`${API_URL}/api/v1/freelancer/carteira/quitacao/pix-gerar`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao gerar PIX de quitação');
      setPixQuitacao(data);
      notify('PIX de quitação gerado', 'success');
    } catch (err) {
      notify(err?.message || 'Falha ao gerar PIX', 'error');
    } finally {
      setProcessandoQuitacao(false);
    }
  };

  const confirmarQuitacao = async () => {
    try {
      if (!pixQuitacao?.valor_devedor) {
        notify('Gere o PIX de quitação primeiro', 'warning');
        return;
      }
      setProcessandoQuitacao(true);
      const res = await fetch(`${API_URL}/api/v1/freelancer/carteira/quitacao/confirmar`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ valor: Number(pixQuitacao.valor_devedor) }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao confirmar quitação');
      notify(data?.message || 'Saldo devedor quitado e app liberado', 'success');
      setPixQuitacao(null);
      carregarGanhos();
    } catch (err) {
      notify(err?.message || 'Falha ao confirmar quitação', 'error');
    } finally {
      setProcessandoQuitacao(false);
    }
  };

  const solicitarSaquePix = async () => {
    try {
      const saldo = Number(ganhos?.saldo_carteira || 0);
      if (saldo <= 0) {
        notify('Sem saldo positivo para saque', 'warning');
        return;
      }
      const chave = window.prompt('Informe sua chave PIX para saque:');
      if (!chave || !chave.trim()) return;

      setProcessandoSaque(true);
      const res = await fetch(`${API_URL}/api/v1/freelancer/carteira/saque/pix`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ chave_pix: chave.trim(), valor: saldo }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.detail || 'Erro ao solicitar saque');
      notify('Saque solicitado via PIX', 'success');
      carregarGanhos();
    } catch (err) {
      notify(err?.message || 'Falha ao solicitar saque', 'error');
    } finally {
      setProcessandoSaque(false);
    }
  };

  const carregarVagasRelampago = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/ativas`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        setVagasRelampago([]);
        return;
      }

      const data = await res.json();
      setVagasRelampago(Array.isArray(data) ? data : []);
    } catch (_) {
      setVagasRelampago([]);
    }
  }, [token, API_URL]);

  // Sino de notificações — fonte única (Notificacao), mesmo endpoint já usado
  // no painel da barbearia. GET com token so retorna notificacoes do proprio
  // freelancer autenticado.
  const carregarNotificacoes = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/notificacoes/?limite=20`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json();
      setNotificacoes(Array.isArray(data) ? data : []);
    } catch (_err) {
      // Notificações são um extra; falha silenciosa não deve travar o painel.
    }
  }, [token, API_URL]);

  const marcarNotificacaoLida = async (id) => {
    setNotificacoes((prev) => prev.map((n) => (n.id === id ? { ...n, lido: true } : n)));
    try {
      await fetch(`${API_URL}/api/v1/notificacoes/${id}/marcar-lida`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch (_err) {
      // UI já foi atualizada; próxima sincronização corrige se falhar.
    }
  };

  const marcarTodasNotificacoesLidas = async () => {
    setNotificacoes((prev) => prev.map((n) => ({ ...n, lido: true })));
    try {
      await fetch(`${API_URL}/api/v1/notificacoes/marcar-todas-lidas`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch (_err) {
      // idem
    }
  };

  // Candidatar-se a uma vaga de cadeira: so registra o interesse do freelancer.
  // Nao assume a cadeira nem muda o status pra PRESENTE - isso so acontece
  // quando o proprietario escolhe o freelancer entre os candidatos.
  const candidatarSeVagaRelampago = async (vagaId, direta = false) => {
    if (!vagaId || candidaturaTravadaPorSaldo || perfilEmAnalise) return;
    try {
      setAceitandoVagaId(vagaId);
      const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/${vagaId}/candidatar-se`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 402) {
        // Taxa de candidatura: nada foi registrado; gera o Pix e a candidatura sai na confirmação.
        await gerarPixCandidatura(vagaId, direta);
        return;
      }
      if (!res.ok) {
        throw new Error(data?.detail || 'Não foi possível se candidatar a vaga');
      }

      notify(
        direta ? 'Vaga aceita! Aguarde o proprietário confirmar.' : 'Candidatura registrada! Aguarde o proprietário escolher.',
        'success'
      );
      setVagasCandidatadas((prev) => new Set(prev).add(Number(vagaId)));
    } catch (err) {
      notify(err?.message || 'Erro ao se candidatar a vaga', 'error');
    } finally {
      setAceitandoVagaId(null);
    }
  };

  // Pix da taxa de candidatura. Repetir para a mesma vaga devolve o mesmo Pix em aberto (backend).
  const gerarPixCandidatura = async (vagaId, direta = false) => {
    setPixCandidatura({ vagaId: Number(vagaId), direta, cobranca: null, carregando: true, erro: null });
    try {
      const cobranca = await criarPixCandidaturaVaga(API_URL, token, vagaId);
      setPixCandidatura({ vagaId: Number(vagaId), direta, cobranca, carregando: false, erro: null });
    } catch (err) {
      setPixCandidatura({
        vagaId: Number(vagaId), direta, cobranca: null, carregando: false,
        erro: err?.message || 'Não foi possível gerar o Pix agora. Tente novamente.',
      });
    }
  };

  const candidaturaPagaConfirmada = (vagaId, direta) => {
    setVagasCandidatadas((prev) => new Set(prev).add(Number(vagaId)));
    setVersaoCreditos((v) => v + 1);
    notify(
      direta ? 'Pagamento confirmado! Vaga aceita, aguarde o proprietário confirmar.' : 'Pagamento confirmado! Candidatura enviada ao proprietário.',
      'success'
    );
    setTimeout(() => setPixCandidatura((atual) => (atual?.vagaId === Number(vagaId) ? null : atual)), 4000);
  };

  // Vaga enviada direto: o convidado pode recusar; a vaga encerra e some da lista.
  const recusarVaga = async (vagaId) => {
    if (!vagaId) return;
    try {
      setAceitandoVagaId(vagaId);
      await recusarVagaDireta(API_URL, token, vagaId);
      notify('Vaga recusada. O proprietário foi avisado.', 'success');
      setVagasRelampago((prev) => prev.filter((vaga) => Number(vaga.id) !== Number(vagaId)));
    } catch (err) {
      notify(err?.message || 'Não foi possível recusar a vaga', 'error');
    } finally {
      setAceitandoVagaId(null);
      carregarVagasRelampago();
    }
  };

  // Vagas por diaria tem secao propria (com as regras); as demais seguem na lista de relampago.
  const vagasDiaria = vagasRelampago.filter((vaga) => vaga.tipo_servico === TIPO_VAGA_DIARIA);
  const vagasOutras = vagasRelampago.filter((vaga) => vaga.tipo_servico !== TIPO_VAGA_DIARIA);
  // Vaga de diaria vale para a capital inteira: agrupa pela regiao da barbearia (app/sao_paulo_capital.py).
  const vagasDiariaPorRegiao = ORDEM_REGIOES_SP
    .map((regiao) => ({ regiao, vagas: vagasDiaria.filter((vaga) => vaga.barbearia_regiao === regiao) }))
    .concat([{ regiao: 'Outras', vagas: vagasDiaria.filter((vaga) => !ORDEM_REGIOES_SP.includes(vaga.barbearia_regiao)) }])
    .filter((grupo) => grupo.vagas.length > 0);

  const renderCardVaga = (vaga) => {
    const jaCandidatado = vagasCandidatadas.has(Number(vaga.id));
    const direta = vaga.convidado_id != null;
    const abrirPerfilDaVaga = () => {
      if (vaga.barbearia_usuario_id) {
        setBarbeariaPerfilModal({ usuario_id: vaga.barbearia_usuario_id, nome: vaga.barbearia_nome });
      }
    };
    return (
    <div
      key={vaga.id}
      role={vaga.barbearia_usuario_id ? 'button' : undefined}
      tabIndex={vaga.barbearia_usuario_id ? 0 : undefined}
      onClick={abrirPerfilDaVaga}
      onKeyDown={(e) => {
        if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          abrirPerfilDaVaga();
        }
      }}
      className={`rounded-xl border border-zinc-700 bg-zinc-900/80 p-3 ${vaga.barbearia_usuario_id ? 'cursor-pointer hover:border-zinc-500' : ''}`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          {vaga.tipo_servico === TIPO_VAGA_DIARIA && (
            <p className="text-[11px] font-black uppercase tracking-wide text-emerald-300">
              {direta ? 'Vaga de diária · enviada para você' : 'Vaga de diária'}
            </p>
          )}
          <p className="text-sm font-bold text-white">{vaga.barbearia_nome || 'Barbearia'} {vaga.cadeira_numero ? `• Cadeira ${vaga.cadeira_numero}` : ''}</p>
          {vaga.tipo_servico === TIPO_VAGA_DIARIA ? (
            <>
              {vaga.barbearia_regiao && (
                <p className="text-xs font-semibold text-emerald-200">
                  📍 {vaga.barbearia_regiao}{vaga.barbearia_bairro ? ` • ${vaga.barbearia_bairro}` : ''}
                </p>
              )}
              {vaga.barbearia_endereco && (
                <p className="text-xs text-zinc-300 break-words">{vaga.barbearia_endereco}</p>
              )}
              {vaga.eta_min_usuario_atual != null && (
                <p className="text-xs text-zinc-400">Cerca de {vaga.eta_min_usuario_atual} min de você</p>
              )}
              {textoPercentual(vaga.percentual_freelancer) && (
                <div className="mt-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1.5" data-testid="remuneracao-vaga">
                  <p className="text-[11px] font-black uppercase tracking-wide text-emerald-300">
                    Remuneração do freelancer: {textoPercentual(vaga.percentual_freelancer)}
                  </p>
                  <p className="text-[11px] text-emerald-100/80">
                    {textoPercentual(vaga.percentual_freelancer)} do valor de cada serviço realizado.
                  </p>
                </div>
              )}
            </>
          ) : (
            <p className="text-xs text-zinc-400">ETA atual: {vaga.eta_min_usuario_atual ?? '-'} min</p>
          )}
          {vaga.barbearia_usuario_id && (
            <p className="text-[11px] font-semibold text-orange-300 mt-1">Ver perfil da barbearia ›</p>
          )}
        </div>
        {/* Wrapper: o clique na candidatura (mesmo com o botao desabilitado) nao abre o perfil. */}
        <div className="shrink-0 flex flex-col gap-1.5" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => !candidaturaTravadaPorSaldo && !perfilEmAnalise && candidatarSeVagaRelampago(vaga.id, direta)}
            disabled={aceitandoVagaId === vaga.id || candidaturaTravadaPorSaldo || perfilEmAnalise || jaCandidatado}
            className="rounded-lg bg-red-600 hover:bg-red-500 disabled:bg-red-800/50 disabled:text-red-200/80 text-white px-3 py-2 text-xs font-bold"
          >
            {candidaturaTravadaPorSaldo
              ? '⛔ Bloqueado'
              : perfilEmAnalise && !jaCandidatado
                ? '⏳ Em análise'
                : direta
                ? (jaCandidatado ? 'Vaga aceita' : aceitandoVagaId === vaga.id ? 'Enviando...' : 'Aceitar')
                : (jaCandidatado ? 'Candidatura enviada' : aceitandoVagaId === vaga.id ? 'Candidatando...' : 'Candidatar-se')}
          </button>
          {direta && (
            <button
              type="button"
              onClick={() => recusarVaga(vaga.id)}
              disabled={aceitandoVagaId === vaga.id}
              className="rounded-lg border border-zinc-600 px-3 py-2 text-xs font-bold text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
            >
              Recusar
            </button>
          )}
        </div>
      </div>
      {pixCandidatura?.vagaId === Number(vaga.id) && (
        <div className="mt-3 cursor-default space-y-2" onClick={(e) => e.stopPropagation()} data-testid="pix-candidatura">
          <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-2">
            <p className="text-[11px] font-black uppercase tracking-wide text-amber-300">Taxa de candidatura: R$ 3,00</p>
            <p className="text-[11px] text-amber-50/90">
              Sua candidatura será liberada e enviada ao proprietário após a confirmação do pagamento.
            </p>
          </div>
          {pixCandidatura.carregando && <p className="text-xs text-zinc-300">Gerando o Pix...</p>}
          {pixCandidatura.erro && (
            <div className="space-y-2">
              <p className="text-xs text-red-300">{pixCandidatura.erro}</p>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => gerarPixCandidatura(vaga.id, direta)}
                  className="rounded-lg bg-zinc-800 hover:bg-zinc-700 px-3 py-2 text-xs font-bold text-white"
                >
                  Tentar de novo
                </button>
                <button
                  type="button"
                  onClick={() => setPixCandidatura(null)}
                  className="rounded-lg border border-zinc-600 px-3 py-2 text-xs font-bold text-zinc-300"
                >
                  Fechar
                </button>
              </div>
            </div>
          )}
          {pixCandidatura.cobranca && (
            <PagamentoPix
              key={pixCandidatura.cobranca.identificador}
              token={token}
              API_URL={API_URL}
              cobranca={pixCandidatura.cobranca}
              titulo="Pagamento da candidatura"
              notify={notify}
              rotuloCopiar="Copiar código Pix"
              mensagemConfirmado="✅ Pagamento confirmado. Candidatura enviada ao proprietário."
              onConfirmado={() => candidaturaPagaConfirmada(vaga.id, direta)}
              onGerarNovo={() => gerarPixCandidatura(vaga.id, direta)}
              onFechar={() => setPixCandidatura(null)}
            />
          )}
        </div>
      )}
      <div className="cursor-default" onClick={(e) => e.stopPropagation()}>
        <EstruturaDaVaga API_URL={API_URL} token={token} barbeariaId={vaga.barbearia_id} />
      </div>
    </div>
    );
  };

  // Visibilidade (somente leitura): quais barbearias BarberMove existem perto.
  // Usa a localizacao ja salva no perfil (sincronizada via /on-demand/atualizar-localizacao).
  // `coords` opcional: quando o freelancer toca em "atualizar GPS", passa a
  // posicao recem-obtida para o recalculo ser imediato (sem esperar o sync).
  const carregarBarbeariasProximas = useCallback(async (coords) => {
    if (!token) return;
    try {
      let url = `${API_URL}/api/v1/visibilidade/barbearias-proximas?raio_km=5`;
      if (coords?.latitude != null && coords?.longitude != null) {
        url += `&latitude=${coords.latitude}&longitude=${coords.longitude}`;
      }
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        setBarbeariasProximas([]);
        return;
      }
      const data = await res.json();
      setBarbeariasProximas(Array.isArray(data?.barbearias) ? data.barbearias : []);
    } catch (_) {
      setBarbeariasProximas([]);
    }
  }, [token, API_URL]);

  // Total real de barbearias cadastradas no BarberMove, independente de distancia
  // (mesmo endpoint que a Home do cliente ja usa para listar todas as aprovadas).
  const carregarTotalBarbeariasCadastradas = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/barbearias/todas-aprovadas`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json();
      const total = typeof data?.total === 'number'
        ? data.total
        : (Array.isArray(data?.barbearias) ? data.barbearias.length : null);
      if (total != null) setTotalBarbeariasCadastradas(total);
    } catch (_) {
      // mantem o ultimo valor conhecido
    }
  }, [token, API_URL]);

  const [atualizandoGpsBarbearias, setAtualizandoGpsBarbearias] = useState(false);
  const [verTodasBarbeariasProximas, setVerTodasBarbeariasProximas] = useState(false); // Home: "Ver outras barbearias"
  // Toque manual em "atualizar GPS": obtem a posicao atual, persiste para
  // descoberta (mesmo endpoint do sync automatico) e recalcula a lista/distancias.
  const atualizarGpsBarbeariasProximas = useCallback(async () => {
    if (!token || atualizandoGpsBarbearias) return;
    setAtualizandoGpsBarbearias(true);
    try {
      const loc = await obterLocalizacaoAtual();
      if (loc?.latitude == null || loc?.longitude == null) {
        notify?.('Não foi possível obter sua localização agora', 'error');
        return;
      }
      setMinhaPosicao({ latitude: loc.latitude, longitude: loc.longitude });
      ultimaSyncGpsRef.current = Date.now();
      await fetch(`${API_URL}/api/v1/on-demand/atualizar-localizacao`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ latitude: loc.latitude, longitude: loc.longitude }),
      }).catch(() => {});
      await carregarBarbeariasProximas({ latitude: loc.latitude, longitude: loc.longitude });
      notify?.('Localização atualizada', 'success');
    } catch (_e) {
      notify?.('Não foi possível obter sua localização agora', 'error');
    } finally {
      setAtualizandoGpsBarbearias(false);
    }
  }, [token, API_URL, atualizandoGpsBarbearias, carregarBarbeariasProximas, notify]);

  useEffect(() => { carregarChamados(); }, [carregarChamados]);
  useEffect(() => { carregarGanhos(); }, [carregarGanhos]);
  useEffect(() => { carregarVagasRelampago(); }, [carregarVagasRelampago]);
  useEffect(() => {
    carregarBarbeariasProximas();
    const t = setInterval(carregarBarbeariasProximas, 60000);
    return () => clearInterval(t);
  }, [carregarBarbeariasProximas]);
  useEffect(() => {
    carregarTotalBarbeariasCadastradas();
    const t = setInterval(carregarTotalBarbeariasCadastradas, 60000);
    return () => clearInterval(t);
  }, [carregarTotalBarbeariasCadastradas]);
  useEffect(() => {
    const t = setInterval(() => {
      carregarChamados();
      // Etapa 7: mantém a presença/saída pendente em dia (ex.: liberada ao concluir a fila)
      carregarPerfil();
    }, 8000);
    return () => clearInterval(t);
  }, [carregarChamados, carregarPerfil]);
  useEffect(() => {
    const t = setInterval(carregarVagasRelampago, 8000);
    return () => clearInterval(t);
  }, [carregarVagasRelampago]);

  useEffect(() => {
    if (!token) return;
    carregarNotificacoes();
    const t = setInterval(carregarNotificacoes, 20000);
    return () => clearInterval(t);
  }, [token, carregarNotificacoes]);

  useEffect(() => {
    if (!token) return;
    const wsUrl = import.meta.env.VITE_WS_URL?.trim() || getWsBaseUrl();
    let ws = null;

    try {
      ws = new WebSocket(wsUrl);
      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          if (payload?.type === 'cadeira_acionada_aberta') {
            const vaga = payload?.vaga;
            if (!vaga?.id) return;
            setVagasRelampago((prev) => {
              const semAtual = prev.filter((item) => Number(item.id) !== Number(vaga.id));
              return [vaga, ...semAtual];
            });
            return;
          }

          if (payload?.type === 'cadeira_acionada_fechada') {
            const vaga = payload?.vaga;
            if (!vaga?.id) return;
            setVagasRelampago((prev) => prev.filter((item) => Number(item.id) !== Number(vaga.id)));
            setVersaoCreditos((v) => v + 1); // escolha/cancelamento pode ter usado ou devolvido crédito
            // Seleção cancelada pelo dono: "Você foi escolhido" e o chat da diária somem na hora.
            avisarMensagemVaga();
            return;
          }

          // Etapa 7: status do freelancer mudou (ex.: saída pendente aplicada ao concluir a fila)
          if (payload?.type === 'freelancer_status_changed') {
            carregarPerfil();
          }
        } catch (_) {
          // ignora mensagens nao json
        }
      };
    } catch (_) {
      // sem websocket, polling continua
    }

    return () => {
      if (ws) {
        try { ws.close(); } catch (_) { /* noop */ }
      }
    };
  }, [token]);

  const aceitarChamado = async (id) => {
    try {
      const res = await fetch(`${API_URL}/api/v1/chamados/${id}/aceitar`, {
        method: 'PUT', headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) { notify('Chamado aceito!', 'success'); carregarChamados(); }
      else {
        const data = await res.json().catch(() => ({}));
        notify(data?.detail || 'Erro ao aceitar', 'error');
      }
    } catch (_) { notify('Erro de conexão', 'error'); }
  };

  const recusarChamado = async (id) => {
    try {
      const res = await fetch(`${API_URL}/api/v1/chamados/${id}/recusar`, {
        method: 'PUT', headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        notify('Chamado recusado', 'info');
        setChamados((prev) => prev.filter((c) => c.id !== id));
        setChamadoAtivo((prev) => (prev?.id === id ? null : prev));
      } else {
        const data = await res.json().catch(() => ({}));
        notify(data?.detail || 'Erro ao recusar', 'error');
      }
    } catch (_) { notify('Erro de conexão', 'error'); }
  };

  // Cancela um chamado ja aceito, disponivel so antes do atendimento comecar.
  const cancelarChamadoBarbeiro = async (id) => {
    if (!window.confirm('Cancelar este chamado? O cliente será avisado imediatamente.')) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/chamados/${id}/cancelar-barbeiro`, {
        method: 'PUT', headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        notify('Chamado cancelado', 'info');
        setChamados((prev) => prev.filter((c) => c.id !== id));
        setChamadoAtivo((prev) => (prev?.id === id ? null : prev));
        carregarChamados();
      } else {
        const data = await res.json().catch(() => ({}));
        notify(data?.detail || 'Erro ao cancelar', 'error');
      }
    } catch (_) { notify('Erro de conexão', 'error'); }
  };

  useEffect(() => {
    if (!chamadoAtivo?.id) {
      setIsPaused(false);
      setPausadoEmMs(null);
      setPausaAcumuladaMs(0);
      return;
    }

    // Fonte da verdade e o backend (campo persistido no Chamado). So cai pro
    // localStorage se o servidor ainda nao devolveu esses campos (ex: chamado
    // veio do endpoint legado /chamados/abertos, que nao os inclui).
    if (chamadoAtivo.pausado_em !== undefined || chamadoAtivo.pausa_acumulada_segundos !== undefined) {
      const pausadoEmMsServidor = chamadoAtivo.pausado_em ? parseDataServidorUTC(chamadoAtivo.pausado_em) : null;
      const acumuladoMsServidor = Math.round((Number(chamadoAtivo.pausa_acumulada_segundos) || 0) * 1000);
      setIsPaused(Boolean(chamadoAtivo.pausado));
      setPausadoEmMs(Number.isFinite(pausadoEmMsServidor) ? pausadoEmMsServidor : null);
      setPausaAcumuladaMs(acumuladoMsServidor);
      return;
    }

    try {
      const raw = localStorage.getItem(obterChavePausa(chamadoAtivo.id));
      if (!raw) {
        setIsPaused(false);
        setPausadoEmMs(null);
        setPausaAcumuladaMs(0);
        return;
      }

      const parsed = JSON.parse(raw);
      const pausado = parsed?.timerPausado === true;
      const pausadoEm = Number(parsed?.pausadoEmMs);
      const acumulado = Number(parsed?.pausaAcumuladaMs);

      setIsPaused(pausado);
      setPausadoEmMs(Number.isFinite(pausadoEm) ? pausadoEm : null);
      setPausaAcumuladaMs(Number.isFinite(acumulado) ? acumulado : 0);
    } catch (_err) {
      setIsPaused(false);
      setPausadoEmMs(null);
      setPausaAcumuladaMs(0);
    }
  }, [chamadoAtivo?.id, obterChavePausa, parseDataServidorUTC]);

  useEffect(() => {
    if (!chamadoAtivo?.id) return;
    try {
      localStorage.setItem(obterChavePausa(chamadoAtivo.id), JSON.stringify({
        timerPausado: isPaused,
        pausadoEmMs,
        pausaAcumuladaMs,
      }));
    } catch (_err) {
      // Sem persistencia, segue fluxo normal.
    }
  }, [chamadoAtivo?.id, isPaused, pausadoEmMs, pausaAcumuladaMs, obterChavePausa]);

  const togglePausaTemporizador = async () => {
    if (!token || !chamadoAtivo?.id || alternandoPausa) return;
    try {
      setAlternandoPausa(true);
      const pausarAgora = !isPaused;
      // Instante do toque no relógio DESTE aparelho: o cronômetro congela exatamente no
      // valor que estava na tela (o horário do servidor pode diferir do relógio do celular).
      const tocadoEmMs = Date.now();
      pausaSeqRef.current += 1;
      const res = await fetch(`${API_URL}/api/v1/chamados/${chamadoAtivo.id}/pausar-atendimento?pausar=${pausarAgora ? 'true' : 'false'}`, {
        method: 'PATCH',
        headers: { Authorization: `Bearer ${token}` },
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData?.detail || 'Não foi possível alterar o status de pausa');
      }

      const confirmado = await res.json().catch(() => ({}));
      pausaSeqRef.current += 1;
      const pausadoEmMsServidor = confirmado?.pausado_em ? parseDataServidorUTC(confirmado.pausado_em) : null;
      const acumuladoMsServidor = Math.round((Number(confirmado?.pausa_acumulada_segundos) || 0) * 1000);

      // Ao retomar, o backend empurra data_hora_fim (deste e dos próximos serviços do
      // grupo) pelo tempo pausado. Aplica os horários ABSOLUTOS que ele devolveu, no mesmo
      // render em que a pausa sai, pra o cronômetro continuar EXATAMENTE do ponto da pausa.
      // (Valor absoluto, não delta: se o polling já trouxe o grupo empurrado, não soma 2x.)
      if (!pausarAgora && confirmado?.data_hora_fim) {
        const idAtivo = chamadoAtivo.id;
        const novos = new Map((Array.isArray(confirmado.grupo) ? confirmado.grupo : []).map((m) => [m.id, m]));
        novos.set(idAtivo, { ...(novos.get(idAtivo) || {}), data_hora_fim: confirmado.data_hora_fim });
        const ajustar = (c) => {
          const novo = novos.get(c.id);
          if (!novo) return c;
          return {
            ...c,
            ...(novo.data_hora_inicio ? { data_hora_inicio: novo.data_hora_inicio } : {}),
            ...(novo.data_hora_fim ? { data_hora_fim: novo.data_hora_fim } : {}),
          };
        };
        setChamados((prev) => prev.map(ajustar));
        setChamadoAtivo((prev) => (prev && prev.id === idAtivo ? ajustar(prev) : prev));
      }

      const pausado = Boolean(confirmado?.pausado);
      setIsPaused(pausado);
      setPausadoEmMs(pausado ? tocadoEmMs : (Number.isFinite(pausadoEmMsServidor) ? pausadoEmMsServidor : null));
      setPausaAcumuladaMs(acumuladoMsServidor);
      notify(pausarAgora ? 'Temporizador pausado.' : 'Temporizador retomado.', pausarAgora ? 'warning' : 'success');
    } catch (err) {
      notify(err?.message || 'Falha ao pausar/retomar temporizador', 'error');
    } finally {
      setAlternandoPausa(false);
    }
  };

  const finalizarChamado = async (id) => {
    try {
      const res = await fetch(`${API_URL}/api/v1/chamados/${id}/finalizar`, {
        method: 'PUT', headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) { notify('Serviço finalizado!', 'success'); carregarChamados(); }
      else notify('Erro ao finalizar', 'error');
    } catch (_) { notify('Erro de conexão', 'error'); }
  };

  const confirmarFinalizarChamado = async () => {
    if (!chamadoParaFinalizarId) return;
    await finalizarChamado(chamadoParaFinalizarId);
    setChamadoParaFinalizarId(null);
  };

  const statusColor = (s) => {
    const st = (s||'').toLowerCase();
    if (st === 'pendente') return 'text-yellow-400 bg-yellow-500/10 border-yellow-500/30';
    if (['aceito','confirmado','em_atendimento'].includes(st)) return 'text-green-400 bg-green-500/10 border-green-500/30';
    if (st.includes('conclu')) return 'text-blue-400 bg-blue-500/10 border-blue-500/30';
    return 'text-zinc-400 bg-zinc-500/10 border-zinc-500/30';
  };

  const bloqueadoFinanceiro = Boolean(ganhos?.bloqueado_financeiro);
  const taxaPendente = Boolean(pagamentoDiario?.bloqueado ?? ganhos?.pagamento_diario?.bloqueado);
  // Com taxa pendente o botao segue ativo: o backend recusa e a mensagem explica como voltar a trabalhar.
  const candidaturaTravadaPorSaldo = bloqueadoFinanceiro && !taxaPendente;
  // Só freelancer aprovado pelo ADM se candidata (o backend também recusa). O perfil é
  // recarregado a cada 8 s: quando o ADM aprovar, libera sozinho.
  const perfilEmAnalise = perfil?.perfil_aprovado === false;
  // Recusado pelo ADM (continua travado como em análise; o backend também esconde as vagas).
  const perfilRecusado = perfilEmAnalise && perfil?.status_analise === 'RECUSADO';
  const saldoCarteiraAtual = Number(ganhos?.saldo_carteira || 0);
  const historicoChamados = chamados.filter((c) => ['concluido', 'concluído', 'cancelado'].includes((c.status || '').toLowerCase()));
  const filaEspera = chamados
    .filter((c) => c.id !== chamadoAtivo?.id && ['pendente', 'confirmado'].includes((c.status || '').toLowerCase()))
    .sort((a, b) => new Date(a.data_hora_inicio || a.data_agendamento || 0) - new Date(b.data_hora_inicio || b.data_agendamento || 0));
  const proximoNaFila = filaEspera[0] || null;
  // Depois que o atendimento inicia, a tela fica enxuta: sem mapa/GPS/ETA/deslocamento.
  const chamadoAtivoEmAtendimento = String(chamadoAtivo?.status || '').toLowerCase() === 'em_atendimento';
  const historicoFiltrado = historicoChamados.filter((c) => {
    if (filtroHistorico === 'todos') return true;
    const dataRef = c.data_hora_inicio || c.data_agendamento;
    if (!dataRef) return false;
    const agora = new Date();
    const diffDias = (agora.getTime() - parseDataServidorUTC(dataRef)) / (1000 * 60 * 60 * 24);
    if (filtroHistorico === 'hoje') return formatarDataSP(dataRef) === formatarDataSP(agora);
    if (filtroHistorico === 'semana') return diffDias <= 7;
    if (filtroHistorico === 'mes') return diffDias <= 30;
    return true;
  });

  return (
    <div className="min-h-[100dvh] w-full bg-[#050505] text-white flex justify-center">
      <div className="w-full max-w-[430px] flex flex-col min-h-[100dvh] bg-[#050505]">

        {/* HEADER */}
        <div className="sticky top-0 z-20 px-3 pt-3 pb-2 bg-[#050505]/95 backdrop-blur-xl">
          <div className={tab === 'inicio'
            ? 'flex justify-between items-center gap-3 px-1'
            : 'flex justify-between items-center rounded-2xl border border-zinc-800/80 bg-zinc-950/90 px-4 py-3'}>
            {tab === 'inicio' ? (
              <div className="flex items-center gap-3 min-w-0">
                <Avatar nome={perfil?.nome} foto={perfil?.foto_perfil} API_URL={API_URL} size={44} />
                <div className="min-w-0">
                  <h1 className="text-base font-black text-white truncate">Olá, {perfil?.nome?.split(' ')[0] || 'Freelancer'}!</h1>
                  {pagamentoDiario?.bloqueado && !perfil?.presente_em_local ? (
                    <p className="text-[11px] text-red-300 truncate">Offline · pagamento pendente</p>
                  ) : (
                  <p className="text-[11px] text-emerald-300 truncate">
                    {perfil?.presente_em_local && perfil?.barbearia_atual_nome
                      ? `Presente na barbearia ${perfil.barbearia_atual_nome}`
                      : 'Disponível na região'}
                  </p>
                  )}
                </div>
              </div>
            ) : (
            <div className="flex items-center gap-2 min-w-0">
              <BotaoVoltar />
              <div className="min-w-0">
                <p className="text-[10px] uppercase tracking-widest text-zinc-500">Freelancer</p>
                <h1 className="text-base font-black text-white truncate">✂️ {perfil?.nome || 'Barbeiro'}</h1>
              </div>
            </div>
            )}
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => setNotificacoesAbertas((v) => !v)}
                className="relative h-10 w-10 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center text-zinc-400 hover:text-white hover:bg-zinc-800 transition-colors"
                aria-label="Notificações"
              >
                <Bell size={18} />
                {naoLidasCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-orange-500 text-white text-[10px] font-bold flex items-center justify-center leading-none">
                    {naoLidasCount > 9 ? '9+' : naoLidasCount}
                  </span>
                )}
              </button>
              {tab !== 'inicio' && (
              <button onClick={handleLogout} className="h-10 w-10 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center text-zinc-400 hover:text-white transition-colors">
                <LogOut size={16} />
              </button>
              )}
            </div>
          </div>
        </div>

        {/* CONTEÚDO */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto pb-[calc(5rem+env(safe-area-inset-bottom))]">

          {/* INÍCIO */}
          {tab === 'inicio' && (
            <div className="px-4 pt-1 pb-4 space-y-4">
              <PagamentoDiarioFreelancer token={token} API_URL={API_URL} notify={notify} onResumo={setPagamentoDiario} />
              {chamadoAtivo && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
                  <p className="font-bold text-amber-300">🔔 Chamado ativo: #{chamadoAtivo.id}</p>
                  <p className="text-xs text-zinc-400 mt-0.5">{servicoNomeAtivo || chamadoAtivo.servico_nome || chamadoAtivo.descricao}</p>
                  <div className="mt-2">
                    <CronometroAtendimento
                      chamado={chamadoAtivo}
                      chamadosGrupo={chamados}
                      chamadoAtivoId={chamadoAtivo?.id}
                      isPausado={isPaused}
                      pausadoEmMs={pausadoEmMs}
                      pausaAcumuladaMs={pausaAcumuladaMs}
                      agoraMs={agoraMs}
                      compacto
                    />
                  </div>
                </div>
              )}

              <MinhasVagasSelecionadas API_URL={API_URL} token={token} notify={notify} perfilEmAnalise={perfilEmAnalise} />

              {/* Liberadas na confirmação final da diária; ficam até avaliar (sair não tira). */}
              <AvaliacoesDiariaPendentes API_URL={API_URL} token={token} notify={notify} onPendentes={guardarPendentesDiaria} />

              {perfilEmAnalise && !perfilRecusado && (
                <div data-testid="aviso-perfil-em-analise" className="rounded-2xl border border-amber-500/50 bg-amber-500/10 p-4">
                  <p className="text-sm font-black text-amber-300">⏳ Perfil em análise</p>
                  <p className="mt-1 text-xs leading-relaxed text-amber-50/90">
                    Seu perfil ainda está em análise. Você poderá se candidatar às vagas assim que for aprovado pelo BarberMove.
                  </p>
                </div>
              )}

              {perfilRecusado && (
                <div data-testid="aviso-perfil-recusado" className="rounded-2xl border border-red-500/40 bg-red-500/10 p-4">
                  <p className="text-sm font-black text-red-300">Cadastro não aprovado neste momento</p>
                  <p className="mt-1 text-xs leading-relaxed text-red-50/90">
                    Continue praticando e aperfeiçoando suas técnicas. Quando quiser, atualize seu perfil e fotos e peça uma nova análise. As vagas voltam a aparecer depois de uma nova aprovação.
                  </p>
                  <button
                    type="button"
                    onClick={solicitarNovaAnalise}
                    disabled={pedindoNovaAnalise}
                    className="mt-3 w-full rounded-xl bg-orange-500 px-3 py-2 text-sm font-black text-black disabled:opacity-60"
                  >
                    {pedindoNovaAnalise ? 'Enviando...' : 'Solicitar nova análise'}
                  </button>
                </div>
              )}

              {/* 30 dias grátis de candidatura (só no Home do freelancer), perto das vagas. */}
              <AvisoGratuidade API_URL={API_URL} token={token} />

              <div className="grid grid-cols-2 gap-3">
                <button onClick={() => setTab('chamados')} className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 flex flex-col items-center gap-2 hover:border-orange-500 transition-colors">
                  <ClipboardList size={22} className="text-orange-400" />
                  <span className="text-sm font-bold">Chamados</span>
                  <span className="text-xs text-zinc-500">{chamadoAtivo ? 'Em andamento' : `${historicoChamados.length} no histórico`}</span>
                </button>
                {/* Vagas relâmpago: a lista com "Candidatar-se" fica na aba Chamados. */}
                <button onClick={() => setTab('chamados')} className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 flex flex-col items-center gap-2 hover:border-orange-500 transition-colors">
                  <Scissors size={22} className="text-emerald-400" />
                  <span className="text-sm font-bold">Vagas de cadeira</span>
                  <span className="text-xs text-zinc-500">{vagasRelampago.length} {vagasRelampago.length === 1 ? 'disponível' : 'disponíveis'}</span>
                </button>
              </div>

              {/* VISIBILIDADE: barbearias BarberMove perto de voce (somente visualizacao) */}
              <div className="space-y-3">
                <div className="space-y-1.5">
                  <h2 className="text-xl font-black text-white tracking-tight">Barbearias perto de você</h2>
                  <div className="flex items-center justify-between gap-2">
                    <p className="min-w-0 flex items-center gap-1 text-[11px] text-zinc-400">
                      <MapPin size={11} className="shrink-0 text-orange-400" />
                      <span className="truncate">
                        {perfil?.endereco || (minhaPosicao || perfil?.latitude != null ? 'Sua localização atual' : 'Localização não definida')}
                      </span>
                    </p>
                    <button
                      type="button"
                      onClick={atualizarGpsBarbeariasProximas}
                      disabled={atualizandoGpsBarbearias}
                      className="shrink-0 flex items-center gap-1 rounded-lg border border-zinc-700 bg-black/30 px-2.5 py-1.5 text-[11px] font-bold text-zinc-300 hover:border-orange-500 hover:text-orange-300 transition-colors disabled:opacity-60"
                    >
                      <RefreshCw size={12} className={atualizandoGpsBarbearias ? 'animate-spin' : ''} />
                      {atualizandoGpsBarbearias ? 'Atualizando...' : 'Atualizar localização'}
                    </button>
                  </div>
                </div>

                {barbeariasProximas.length === 0 ? (
                  <p className="text-xs text-zinc-500 py-4 text-center">Nenhuma barbearia BarberMove encontrada por perto ainda.</p>
                ) : (
                  <div className="space-y-2">
                    {(verTodasBarbeariasProximas ? barbeariasProximas : barbeariasProximas.slice(0, 6)).map((b) => (
                      <button
                        type="button"
                        key={b.id}
                        onClick={() => b.usuario_id && setBarbeariaPerfilModal({ usuario_id: b.usuario_id, nome: b.nome })}
                        className="w-full text-left rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 flex items-start justify-between gap-3 hover:border-zinc-700"
                      >
                        <div className="min-w-0 flex items-start gap-3">
                          <Avatar nome={b.nome} foto={b.foto_perfil} API_URL={API_URL} size={36} />
                          <div className="min-w-0">
                          <p className="text-sm font-bold text-white truncate">
                            {b.cadeira_disponivel ? '🔥' : '💈'} {b.nome}
                          </p>
                          <p className="text-[11px] text-zinc-400 truncate">{b.endereco || 'Endereco nao informado'}</p>
                          <div className="mt-1 flex items-center gap-2">
                            <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-black uppercase tracking-wide ${b.cadeira_disponivel ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30' : 'bg-zinc-800 text-zinc-400 border border-zinc-700'}`}>
                              {b.cadeira_disponivel ? 'Cadeira disponivel' : 'Cadastrada no BarberMove'}
                            </span>
                            {Array.isArray(b.portfolio_fotos) && b.portfolio_fotos.length > 0 && (
                              <span className="text-[10px] text-zinc-500">📷 {b.portfolio_fotos.length}</span>
                            )}
                          </div>
                          </div>
                        </div>
                        <span className="shrink-0 text-[11px] text-zinc-400 font-semibold">
                          {typeof b.distancia_km === 'number' ? `${b.distancia_km.toFixed(1)} km` : ''}
                        </span>
                      </button>
                    ))}
                  </div>
                )}

                {barbeariasProximas.length > 6 && !verTodasBarbeariasProximas && (
                  <button
                    type="button"
                    onClick={() => setVerTodasBarbeariasProximas(true)}
                    className="w-full py-2 text-center text-xs font-semibold text-zinc-500 hover:text-orange-300 transition-colors"
                  >
                    Ver outras barbearias
                  </button>
                )}
              </div>
            </div>
          )}

          {/* CHAMADOS */}
          {tab === 'chamados' && (
            <div className="p-4 space-y-3">
              <h2 className="text-xs font-black text-zinc-500 uppercase tracking-widest">Chamados</h2>

              {perfilEmAnalise && !perfilRecusado && (
                <div data-testid="aviso-perfil-em-analise" className="rounded-2xl border border-amber-500/50 bg-amber-500/10 p-4">
                  <p className="text-sm font-black text-amber-300">⏳ Perfil em análise</p>
                  <p className="mt-1 text-xs leading-relaxed text-amber-50/90">
                    Seu perfil ainda está em análise. Você poderá se candidatar às vagas assim que for aprovado pelo BarberMove.
                  </p>
                </div>
              )}

              {perfilRecusado && (
                <div data-testid="aviso-perfil-recusado" className="rounded-2xl border border-red-500/40 bg-red-500/10 p-4">
                  <p className="text-sm font-black text-red-300">Cadastro não aprovado neste momento</p>
                  <p className="mt-1 text-xs leading-relaxed text-red-50/90">
                    Continue praticando e aperfeiçoando suas técnicas. Quando quiser, atualize seu perfil e fotos e peça uma nova análise. As vagas voltam a aparecer depois de uma nova aprovação.
                  </p>
                  <button
                    type="button"
                    onClick={solicitarNovaAnalise}
                    disabled={pedindoNovaAnalise}
                    className="mt-3 w-full rounded-xl bg-orange-500 px-3 py-2 text-sm font-black text-black disabled:opacity-60"
                  >
                    {pedindoNovaAnalise ? 'Enviando...' : 'Solicitar nova análise'}
                  </button>
                </div>
              )}

              <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-3">
                <p className="text-[11px] text-zinc-400 uppercase tracking-wide">Status atual</p>
                <p className="text-sm font-bold text-white mt-1">
                  {textoStatusTopo}
                </p>
              </div>

              {bloqueadoFinanceiro && (
                <div className="rounded-2xl border border-red-500/40 bg-red-500/10 p-4">
                  <p className="text-xs font-bold text-red-300 uppercase tracking-wide">Bloqueado por saldo devedor</p>
                  <p className="text-sm text-red-100 mt-1">Seu saldo atual é R$ {saldoCarteiraAtual.toFixed(2)}. Quite a fatura na aba Carteira para voltar a aceitar chamados.</p>
                </div>
              )}

              {/* Fora do bloco das vagas: o saldo aparece mesmo sem vaga aberta no momento. */}
              <CreditosCandidatura API_URL={API_URL} token={token} versao={versaoCreditos} />

              {vagasDiaria.length > 0 && (
                <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-4 space-y-3">
                  <p className="text-xs font-bold text-emerald-300 uppercase tracking-wide">Vagas por diária</p>
                  <div data-testid="regras-diaria" className="rounded-xl border-2 border-amber-400/70 bg-amber-400/10 p-3 space-y-2">
                    <p className="text-sm font-black text-amber-300">ATENÇÃO — REGRAS DA DIÁRIA</p>
                    <p className="text-xs leading-relaxed text-amber-50">Ao se candidatar e aceitar uma vaga de diária, você assume o compromisso de permanecer nessa barbearia durante todo o dia combinado.</p>
                    <p className="text-xs leading-relaxed text-amber-50">Durante esse período, você não poderá receber nem aceitar chamados de outras barbearias. Seu compromisso será cumprir a diária integralmente no estabelecimento que anunciou a vaga.</p>
                  </div>
                  <p className="text-xs text-emerald-100/80">Vagas em toda a cidade de São Paulo. Confira a região e o endereço antes de se candidatar.</p>
                  {vagasDiariaPorRegiao.map((grupo) => (
                    <div key={grupo.regiao} className="space-y-2">
                      <p className="text-[11px] font-black uppercase tracking-wide text-emerald-300">
                        {grupo.regiao} <span className="text-emerald-100/60">({grupo.vagas.length})</span>
                      </p>
                      {grupo.vagas.map(renderCardVaga)}
                    </div>
                  ))}
                </div>
              )}

              {vagasOutras.length > 0 && (
                <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-4 space-y-3">
                  <p className="text-xs font-bold text-red-300 uppercase tracking-wide">⚡ Vagas relâmpago próximas</p>
                  <div className="space-y-2">
                    {vagasOutras.slice(0, 5).map(renderCardVaga)}
                  </div>
                </div>
              )}

              {chamadoAtivo ? (
                <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 space-y-4">
                  <div className="flex items-center gap-2">
                    <span className="w-2 h-2 rounded-full bg-emerald-400" />
                    <p className="text-xs font-bold text-emerald-300 uppercase tracking-wide">
                      {String(chamadoAtivo.status || '').toLowerCase() === 'em_atendimento'
                        ? 'Em atendimento'
                        : String(chamadoAtivo.status || '').toLowerCase() === 'pendente'
                          ? 'Chamado recebido'
                          : ['confirmado', 'aceito'].includes(String(chamadoAtivo.status || '').toLowerCase())
                            ? 'Chamado aceito'
                            : `Chamado #${chamadoAtivo.id}`}
                    </p>
                  </div>

                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <Avatar nome={chamadoAtivo.cliente_nome || chamadoAtivo.nome_cliente} foto={chamadoAtivo.cliente_foto} API_URL={API_URL} />
                      <div className="min-w-0">
                        <p className="text-[10px] uppercase tracking-wide text-zinc-500">Cliente</p>
                        <p className="text-sm font-bold text-white truncate">{chamadoAtivo.cliente_nome || chamadoAtivo.nome_cliente}</p>
                      </div>
                    </div>
                    {chamadoAtivo.cliente_telefone && (
                      <a
                        href={`tel:${chamadoAtivo.cliente_telefone}`}
                        className="w-10 h-10 rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center text-zinc-300 hover:text-orange-400 hover:border-orange-500 shrink-0"
                        aria-label="Ligar para o cliente"
                      >
                        <Phone size={16} />
                      </a>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-3 border-t border-zinc-800 pt-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <Scissors size={16} className="text-orange-400 shrink-0" />
                      <div className="min-w-0">
                        <p className="text-[10px] uppercase tracking-wide text-zinc-500">Serviço</p>
                        <p className="text-sm font-bold text-white truncate">
                          {servicoNomeAtivo || chamadoAtivo.servico_nome || chamadoAtivo.descricao}
                          {duracaoTotalAtivo ? ` · ${duracaoTotalAtivo} min` : ''}
                        </p>
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <p className="text-[10px] uppercase tracking-wide text-zinc-500">Valor</p>
                      <p className="text-sm font-bold text-emerald-400">R$ {valorTotalAtivo.toFixed(2)}</p>
                    </div>
                  </div>

                  {['aceito', 'confirmado', 'em_atendimento'].includes(String(chamadoAtivo.status || '').toLowerCase()) && (
                    <AlterarServicoFreelancer
                      chamadoId={chamadoAtivo.id}
                      token={token}
                      API_URL={API_URL}
                      notify={notify}
                      onAtualizado={carregarChamados}
                    />
                  )}

                  {chamadoAtivoEmAtendimento && (
                    <CronometroAtendimento
                      variante="circular"
                      chamado={chamadoAtivo}
                      chamadosGrupo={chamados}
                      chamadoAtivoId={chamadoAtivo?.id}
                      isPausado={isPaused}
                      pausadoEmMs={pausadoEmMs}
                      pausaAcumuladaMs={pausaAcumuladaMs}
                      agoraMs={agoraMs}
                      onTogglePausa={togglePausaTemporizador}
                      alternandoPausa={alternandoPausa}
                    />
                  )}

                  {/* Atendimento iniciado: botao de finalizar fica logo abaixo do cronometro, sem rolar a tela. */}
                  {chamadoAtivoEmAtendimento && (
                    <button
                      onClick={() => setChamadoParaFinalizarId(chamadoAtivo.id)}
                      className="w-full inline-flex items-center justify-center gap-2 bg-orange-600 hover:bg-orange-500 text-white font-black rounded-xl py-3.5 text-sm"
                    >
                      <Scissors size={16} />
                      Finalizar corte
                    </button>
                  )}

                  {/* Deslocamento (mapa compacto do cliente + a caminho + Cheguei): so depois de aceito e antes do atendimento. */}
                  {!chamadoAtivoEmAtendimento && (
                    <TrackingPanel
                      chamado={chamadoAtivo}
                      token={token}
                      API_URL={API_URL}
                      notify={notify}
                      modo="barbeiro"
                      minhaPosicao={minhaPosicao}
                      compacto
                    />
                  )}
                  {/* Chamado recebido: so o essencial para aceitar/recusar (conversa aparece depois de aceito). */}
                  {(chamadoAtivo.status || '').toLowerCase() !== 'pendente' && (
                    <ChatRoom chamadoId={chamadoAtivo.id} token={token} API_URL={API_URL} compact />
                  )}
                  {['pendente'].includes((chamadoAtivo.status||'').toLowerCase()) && (
                    <div className="flex gap-2">
                      <button
                        onClick={() => !bloqueadoFinanceiro && aceitarChamado(chamadoAtivo.id)}
                        disabled={bloqueadoFinanceiro}
                        className="flex-1 bg-green-600 hover:bg-green-700 disabled:bg-zinc-700 disabled:text-zinc-400 text-white font-black rounded-xl py-3 text-sm"
                      >
                        {bloqueadoFinanceiro ? '⛔ Bloqueado por saldo devedor' : '✅ ACEITAR CHAMADO'}
                      </button>
                      <button
                        onClick={() => recusarChamado(chamadoAtivo.id)}
                        className="rounded-xl border border-red-500/60 text-red-400 hover:bg-red-500/10 font-black px-4 py-3 text-sm"
                      >
                        ❌ RECUSAR
                      </button>
                    </div>
                  )}

                  {/* So depois de aceito (confirmado) e antes do atendimento comecar. */}
                  {!chamadoAtivoEmAtendimento && ['confirmado', 'aceito'].includes((chamadoAtivo.status || '').toLowerCase()) && (
                    <button
                      onClick={() => cancelarChamadoBarbeiro(chamadoAtivo.id)}
                      className="w-full rounded-xl border border-red-500/60 text-red-400 hover:bg-red-500/10 font-black py-3 text-sm"
                    >
                      ❌ Cancelar Chamado
                    </button>
                  )}

                  {proximoNaFila && (
                    <div className="border-t border-zinc-800 pt-3">
                      <p className="text-[10px] uppercase tracking-wide text-zinc-500 mb-2">Próximo na fila</p>
                      <div className="flex items-center gap-3">
                        <Avatar nome={proximoNaFila.cliente_nome || proximoNaFila.nome_cliente} foto={proximoNaFila.cliente_foto} API_URL={API_URL} size={36} />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-bold text-white truncate">{proximoNaFila.cliente_nome || proximoNaFila.nome_cliente}</p>
                          <p className="text-xs text-amber-300">
                            {String(proximoNaFila.status || '').toLowerCase() === 'pendente' ? 'Aguardando sua resposta' : 'Aguardando'}
                          </p>
                        </div>
                        <span className="text-[10px] font-bold px-2 py-1 rounded-full border border-zinc-700 text-zinc-300 shrink-0">Posição 2º</span>
                      </div>
                      {String(proximoNaFila.status || '').toLowerCase() === 'pendente' && (
                        <div className="flex gap-2 mt-2">
                          <button
                            onClick={() => !bloqueadoFinanceiro && aceitarChamado(proximoNaFila.id)}
                            disabled={bloqueadoFinanceiro}
                            className="flex-1 bg-green-600 hover:bg-green-700 disabled:bg-zinc-700 disabled:text-zinc-400 text-white font-black rounded-xl py-2.5 text-xs"
                          >
                            {bloqueadoFinanceiro ? '⛔ Bloqueado por saldo devedor' : '✅ Aceitar'}
                          </button>
                          <button
                            onClick={() => recusarChamado(proximoNaFila.id)}
                            className="rounded-xl border border-red-500/60 text-red-400 hover:bg-red-500/10 font-black px-4 py-2.5 text-xs"
                          >
                            ❌ Recusar
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="text-center py-12">
                  <p className="text-zinc-600 text-sm">Nenhum atendimento em andamento</p>
                </div>
              )}

              <button
                onClick={() => setVerHistorico((v) => !v)}
                className="w-full rounded-xl border border-zinc-800 bg-zinc-900 hover:border-orange-500 transition-colors py-3 text-xs font-bold text-zinc-300"
              >
                {verHistorico ? '▲ Ocultar histórico' : `▼ Ver histórico (${historicoChamados.length})`}
              </button>

              {verHistorico && (
                <>
                  <div className="flex gap-2 overflow-x-auto pb-1">
                    {FILTROS_HISTORICO.map((f) => (
                      <button
                        key={f.id}
                        onClick={() => setFiltroHistorico(f.id)}
                        className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-bold border transition-colors ${filtroHistorico === f.id ? 'bg-orange-500 border-orange-500 text-white' : 'border-zinc-800 text-zinc-400 hover:border-zinc-600'}`}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                  {historicoFiltrado.length === 0 ? (
                    <div className="text-center py-8">
                      <p className="text-zinc-600 text-sm">Nenhum atendimento no histórico ainda</p>
                    </div>
                  ) : (
                  <div className="space-y-2">
                    {historicoFiltrado.map(c => (
                      <div key={c.id} className="rounded-xl border border-zinc-800 bg-zinc-900 p-3.5 space-y-1.5">
                        <div className="flex justify-between items-start gap-2">
                          <div className="flex items-center gap-2.5 min-w-0">
                            <Avatar nome={c.cliente_nome || c.nome_cliente} foto={c.cliente_foto} API_URL={API_URL} size={36} />
                            <div className="min-w-0">
                              <p className="font-bold text-sm truncate">{c.cliente_nome || c.nome_cliente}</p>
                              <p className="text-xs text-zinc-400 truncate">{c.servico_nome || c.descricao || 'Serviço'}</p>
                            </div>
                          </div>
                          <span className={`text-[10px] font-bold px-2 py-1 rounded-full border shrink-0 ${statusColor(c.status)}`}>
                            {(c.status||'').toLowerCase().includes('conclu') ? 'Concluído' : 'Cancelado'}
                          </span>
                        </div>
                        <p className="text-xs text-zinc-500">
                          {c.data_agendamento ? formatarDataSP(c.data_agendamento) : '-'}
                          {c.data_hora_inicio ? ` · ${formatarHoraSP(c.data_hora_inicio)}` : ''}
                        </p>
                        <div className="flex justify-between items-center text-xs text-zinc-500">
                          <span>#{c.id}</span>
                          <span className="text-green-400 font-bold">R$ {Number(c.valor||0).toFixed(2)}</span>
                        </div>
                        {c.avaliacao_nota != null && (
                          <p className="text-xs text-yellow-400 font-bold">{'⭐'.repeat(c.avaliacao_nota)} {c.avaliacao_nota}/5</p>
                        )}
                      </div>
                    ))}
                  </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* PERFIL */}
          {tab === 'perfil' && (
            <div className="p-4 space-y-4">
              <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-3">
                <p className="text-[11px] text-zinc-400 uppercase tracking-wide">Status atual</p>
                <p className="text-sm font-bold text-white mt-1">
                  {textoStatusTopo}
                </p>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <button
                  onClick={() => setPerfilSection('dados')}
                  className={`rounded-2xl px-3 py-3 text-center text-xs font-bold ${perfilSection === 'dados' ? 'bg-orange-500 text-white' : 'bg-zinc-950 text-zinc-400 hover:bg-zinc-900'}`}>
                  Dados
                </button>
                <button
                  onClick={() => { setPerfilSection('carteira'); carregarGanhos(); }}
                  className={`rounded-2xl px-3 py-3 text-center text-xs font-bold ${perfilSection === 'carteira' ? 'bg-orange-500 text-white' : 'bg-zinc-950 text-zinc-400 hover:bg-zinc-900'}`}>
                  Carteira
                </button>
                <button
                  onClick={() => setPerfilSection('avaliacoes')}
                  className={`rounded-2xl px-3 py-3 text-center text-xs font-bold ${perfilSection === 'avaliacoes' ? 'bg-orange-500 text-white' : 'bg-zinc-950 text-zinc-400 hover:bg-zinc-900'}`}>
                  Avaliações
                </button>
              </div>

              {perfilSection === 'dados' && (
                <div className="space-y-4">
                  <TelaPerfilUsuario userType="barbeiro" token={token} API_URL={API_URL} onLogout={handleLogout} onNotify={notify} onStatusAtualizado={handleStatusAtualizado} />
                </div>
              )}

              {perfilSection === 'carteira' && (
                <div className="space-y-4">
                  <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-5 text-center">
                    <p className="text-xs uppercase tracking-wide text-zinc-400 mb-1">Saldo da carteira</p>
                    <p className={`text-3xl font-black ${bloqueadoFinanceiro ? 'text-red-400' : Number(ganhos?.saldo_carteira || 0) < 0 ? 'text-amber-300' : 'text-emerald-400'}`}>
                      R$ {Number(ganhos?.saldo_carteira || 0).toFixed(2)}
                    </p>
                    {Number(ganhos?.saldo_carteira || 0) > 0 && <p className="text-xs text-emerald-200 mt-2">Você pode solicitar saque via PIX.</p>}
                    {Number(ganhos?.saldo_carteira || 0) < 0 && !bloqueadoFinanceiro && <p className="text-xs text-amber-200 mt-2">Comissão pendente será ajustada nos próximos atendimentos.</p>}
                    {bloqueadoFinanceiro && <p className="text-xs text-red-200 mt-2">Saldo devedor no limite. Chamados bloqueados até a quitação.</p>}
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4">
                      <p className="text-xs text-zinc-500 uppercase tracking-wide mb-1">Ganhos brutos</p>
                      <p className="text-xl font-black text-white">R$ {Number(ganhos?.ganhos_brutos||0).toFixed(2)}</p>
                    </div>
                    <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4">
                      <p className="text-xs text-zinc-500 uppercase tracking-wide mb-1">Comissões</p>
                      <p className="text-xl font-black text-red-400">R$ {Number(ganhos?.total_comissoes||0).toFixed(2)}</p>
                    </div>
                  </div>
                  <div className="rounded-2xl border border-green-500/30 bg-green-500/10 p-5 text-center">
                    <p className="text-xs text-zinc-400 uppercase tracking-wide mb-1">Ganhos líquidos</p>
                    <p className="text-3xl font-black text-green-400">R$ {Number(ganhos?.ganhos_liquidos||0).toFixed(2)}</p>
                  </div>
                  <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 space-y-2 text-sm">
                    <div className="flex justify-between"><span className="text-zinc-400">Atendimentos</span><span className="font-bold">{ganhos?.total_atendimentos||0}</span></div>
                    <div className="flex justify-between"><span className="text-zinc-400">Via app</span><span className="font-bold">{ganhos?.total_atendimentos_app||0}</span></div>
                    <div className="flex justify-between"><span className="text-zinc-400">Taxa app</span><span className="font-bold text-orange-400">10%</span></div>
                  </div>

                  {Number(ganhos?.saldo_carteira || 0) > 0 && (
                    <button
                      onClick={solicitarSaquePix}
                      disabled={processandoSaque}
                      className="w-full rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:bg-emerald-800/60 py-3 text-sm font-black"
                    >
                      {processandoSaque ? 'Solicitando saque...' : 'Solicitar Saque via Pix'}
                    </button>
                  )}

                  {Boolean(ganhos?.bloqueado_financeiro) && (
                    <div className="rounded-2xl border border-red-500/40 bg-red-500/10 p-4 space-y-3">
                      <button
                        onClick={gerarPixQuitacao}
                        disabled={processandoQuitacao}
                        className="w-full rounded-xl bg-red-600 hover:bg-red-500 disabled:bg-red-800/60 py-3 text-sm font-black"
                      >
                        {processandoQuitacao ? 'Gerando PIX...' : 'Pagar Saldo Devedor para Liberar App'}
                      </button>

                      {pixQuitacao && (
                        <div className="space-y-3">
                          <p className="text-xs text-red-100">Valor devedor: <span className="font-bold">R$ {Number(pixQuitacao.valor_devedor || 0).toFixed(2)}</span></p>
                          {pixQuitacao.qrcode_base64 && (
                            <div className="bg-white p-2 rounded-lg inline-block">
                              <img src={`data:image/png;base64,${pixQuitacao.qrcode_base64}`} alt="QR PIX quitação" className="w-44 h-44" />
                            </div>
                          )}
                          <div className="flex gap-2">
                            <input
                              value={pixQuitacao.pix_copia_cola || ''}
                              readOnly
                              className="flex-1 bg-zinc-950 border border-zinc-700 rounded-lg px-3 py-2 text-[11px] text-zinc-200"
                            />
                            <button
                              onClick={() => copiarTexto(pixQuitacao.pix_copia_cola)}
                              className="px-3 py-2 rounded-lg bg-zinc-800 hover:bg-zinc-700"
                              type="button"
                            >
                              <Copy size={14} />
                            </button>
                          </div>
                          <button
                            onClick={confirmarQuitacao}
                            disabled={processandoQuitacao}
                            className="w-full rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:bg-emerald-800/60 py-2 text-sm font-black"
                          >
                            {processandoQuitacao ? 'Confirmando...' : 'Já paguei, confirmar quitação'}
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {ganhos?.pagamento_diario?.pendentes_proximo_fechamento?.atendimentos?.length > 0 && (
                    <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 space-y-2">
                      <p className="text-xs font-black text-zinc-500 uppercase tracking-widest">Aguardando o próximo fechamento</p>
                      <p className="text-[11px] text-zinc-400">
                        Taxa prevista de R$ {Number(ganhos.pagamento_diario.pendentes_proximo_fechamento.comissao_prevista || 0).toFixed(2)}, cobrada no fechamento de{' '}
                        {new Date(ganhos.pagamento_diario.pendentes_proximo_fechamento.proximo_fechamento).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}.
                      </p>
                      <div className="space-y-2 max-h-72 overflow-y-auto">
                        {ganhos.pagamento_diario.pendentes_proximo_fechamento.atendimentos.map((item) => (
                          <div key={item.chamado_id} className="rounded-xl border border-zinc-800 bg-zinc-950 p-3">
                            <p className="text-xs text-zinc-300 font-bold">Corte #{item.chamado_id} • R$ {Number(item.valor_servico || 0).toFixed(2)}</p>
                            <div className="flex justify-between text-[11px] mt-1">
                              <span className="text-zinc-500">{new Date(item.concluido_em).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' })}</span>
                              <span className="text-amber-400 font-bold">Taxa prevista: R$ {Number(item.comissao_prevista || 0).toFixed(2)}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {Array.isArray(ganhos?.historico_movimentacoes) && ganhos.historico_movimentacoes.length > 0 && (
                    <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-4 space-y-2">
                      <p className="text-xs font-black text-zinc-500 uppercase tracking-widest">Histórico de movimentações</p>
                      <div className="space-y-2 max-h-72 overflow-y-auto">
                        {ganhos.historico_movimentacoes.map((mov) => (
                          <div key={mov.id} className="rounded-xl border border-zinc-800 bg-zinc-950 p-3">
                            <p className="text-xs text-zinc-300 font-bold">{mov.descricao}</p>
                            <div className="flex justify-between text-[11px] mt-1">
                              <span className="text-zinc-500">{mov.criado_em ? formatarDataHoraSP(mov.criado_em) : '-'}</span>
                              <span className={Number(mov.valor) >= 0 ? 'text-emerald-400 font-bold' : 'text-red-400 font-bold'}>
                                {Number(mov.valor) >= 0 ? '+' : '-'}R$ {Math.abs(Number(mov.valor || 0)).toFixed(2)}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <button onClick={carregarGanhos} className="w-full rounded-xl border border-zinc-800 bg-zinc-900 py-3 text-sm font-bold hover:bg-zinc-800 transition-colors">
                    🔄 Atualizar
                  </button>
                </div>
              )}

              {perfilSection === 'avaliacoes' && (
                <div className="p-0 space-y-3">
                  {(() => {
                    const alvo = perfil?.barbearia_atual_id
                      ? { id: perfil.barbearia_atual_id, nome: perfil.barbearia_atual_nome }
                      : barbeariaPresenteRef.current;
                    if (!alvo?.id) return null;
                    if (barbeariaAvaliada(alvo.id)) {
                      return (
                        <p className="w-full rounded-xl border border-zinc-800 bg-zinc-900 text-zinc-500 py-3 text-sm font-bold text-center">
                          ✓ Você já avaliou {alvo.nome || 'esta barbearia'} hoje
                        </p>
                      );
                    }
                    return (
                      <button
                        onClick={() => setBarbeariaParaAvaliar({ id: alvo.id, nome: alvo.nome })}
                        className="w-full rounded-xl border border-orange-600/40 bg-orange-600/10 text-orange-300 py-3 text-sm font-bold hover:bg-orange-600/20 transition-colors"
                      >
                        ⭐ Avaliar {alvo.nome || 'barbearia'}
                      </button>
                    );
                  })()}
                  {perfil ? (
                    <AbaPadronizadaAvaliacoes
                      usuarioId={perfil.id}
                      tipoUsuario="barbeiro"
                      nomeUsuario={perfil.nome}
                      API_URL={API_URL}
                      token={token}
                      notify={notify}
                    />
                  ) : (
                    <p className="text-center text-zinc-500 text-sm py-12">Carregando...</p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* NAVBAR */}
        <div className="fixed bottom-0 left-0 right-0 mx-auto w-full max-w-[430px] h-[calc(4.8rem+env(safe-area-inset-bottom))] pb-[env(safe-area-inset-bottom)] bg-[#121214] border-t border-zinc-900 grid grid-cols-3 gap-1 px-2 items-stretch z-50">
          {[
            { id: 'inicio', icon: <Home size={16}/>, label: 'Início' },
            { id: 'chamados', icon: <ClipboardList size={16}/>, label: 'Chamados' },
            { id: 'perfil', icon: <User size={16}/>, label: 'Perfil' },
          ].map(item => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`flex flex-col items-center justify-center gap-1 h-full text-center rounded-xl transition-colors ${tab === item.id ? 'text-orange-500 bg-orange-500/5' : 'text-zinc-500 hover:text-zinc-200'}`}
            >
              {item.icon}
              <span className="text-[10px] font-bold leading-none">{item.label}</span>
            </button>
          ))}
        </div>

        {chamadoParaFinalizarId && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 px-4">
            <div className="w-full max-w-sm rounded-2xl border border-zinc-800 bg-zinc-900 p-5 space-y-4">
              <p className="text-sm font-bold text-white">Finalizar este atendimento?</p>
              <p className="text-xs text-zinc-400">O cronômetro será encerrado e o atendimento vai para o histórico.</p>
              <div className="flex gap-2">
                <button
                  onClick={() => setChamadoParaFinalizarId(null)}
                  className="flex-1 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 font-bold py-3 text-sm"
                >
                  Cancelar
                </button>
                <button
                  onClick={confirmarFinalizarChamado}
                  className="flex-1 bg-blue-600 hover:bg-blue-700 text-white font-black rounded-xl py-3 text-sm"
                >
                  🏁 Finalizar Serviço
                </button>
              </div>
            </div>
          </div>
        )}

        {barbeariaParaAvaliar && (
          <AvaliacaoModal
            isOpen
            titulo="Avaliar Barbearia"
            subtitulo="Como foi trabalhar nesta barbearia?"
            nomeAlvo={barbeariaParaAvaliar.nome || 'Barbearia'}
            textoBotao="Enviar avaliação"
            onClose={() => setBarbeariaParaAvaliar(null)}
            onSubmit={enviarAvaliacaoBarbearia}
          />
        )}

        {barbeariaPerfilModal && (
          <div className="fixed inset-0 bg-black/80 z-[2200] flex items-center justify-center p-4">
            <div className="bg-zinc-950 border border-zinc-800 rounded-2xl w-full max-w-[420px] max-h-[90vh] overflow-y-auto p-4">
              <div className="flex justify-between items-center mb-3">
                <h3 className="text-sm font-bold text-white truncate">{barbeariaPerfilModal.nome || 'Barbearia'}</h3>
                <button onClick={() => setBarbeariaPerfilModal(null)} className="text-zinc-400 px-2" aria-label="Fechar">✕</button>
              </div>
              <ProfileCard
                usuarioId={barbeariaPerfilModal.usuario_id}
                userType="barbearia"
                token={token}
                onNotify={notify}
              />
            </div>
          </div>
        )}

        {notificacoesAbertas && (
          <div className="fixed inset-0 z-[2300]" onClick={() => setNotificacoesAbertas(false)}>
            <div
              onClick={(e) => e.stopPropagation()}
              className="absolute top-16 right-3 left-3 sm:left-auto sm:w-[380px] max-h-[70vh] overflow-y-auto bg-zinc-950 border border-zinc-800 rounded-2xl shadow-2xl p-3 space-y-2"
            >
              <div className="flex items-center justify-between mb-1">
                <h3 className="text-sm font-bold text-white">Notificações</h3>
                {naoLidasCount > 0 && (
                  <button
                    type="button"
                    onClick={marcarTodasNotificacoesLidas}
                    className="text-[11px] text-orange-400 hover:text-orange-300 font-bold"
                  >
                    Marcar todas como lidas
                  </button>
                )}
              </div>
              {notificacoes.length === 0 ? (
                <p className="text-xs text-zinc-500 py-4 text-center">Nenhuma notificação por aqui.</p>
              ) : (
                notificacoes.map((n) => (
                  <button
                    key={n.id}
                    type="button"
                    onClick={() => {
                      if (!n.lido) marcarNotificacaoLida(n.id);
                      // Offline por taxa pendente: leva ate o anuncio, que so pode ser consultado.
                      if (taxaPendente && n.tipo === 'vaga_disponivel') {
                        setNotificacoesAbertas(false);
                        setTab('chamados');
                      }
                    }}
                    className={`w-full text-left rounded-xl border p-3 space-y-0.5 ${n.lido ? 'bg-black/20 border-zinc-800/60' : 'bg-orange-500/10 border-orange-500/30'}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-bold text-white truncate">{n.titulo}</p>
                      {!n.lido && <span className="shrink-0 h-2 w-2 rounded-full bg-orange-400" />}
                    </div>
                    <p className="text-[11px] text-zinc-400 whitespace-pre-line">{n.mensagem}</p>
                  </button>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
