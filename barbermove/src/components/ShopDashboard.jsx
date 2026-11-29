import { formatarDataHoraSP } from '../utils/dataHora';
import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { getWsBaseUrl, resolveMediaUrl } from '../utils/api';
import { Store, LogOut, CheckCircle, AlertCircle, User, CreditCard, Calendar, Search, Star, TrendingUp, Users, Bell, Pencil, Trash2, X, Check, History, ChevronDown, Armchair, Scissors, Lock } from 'lucide-react';
import PaymentSection from './PaymentSection';
import AbaPadronizadaAvaliacoes from './AbaPadronizadaAvaliacoes';
import AvaliacaoModal from './AvaliacaoModal';
import AvaliacoesDiariaPendentes from './AvaliacoesDiariaPendentes';
import TelaPerfilUsuario from './TelaPerfilUsuario';
import TelaMensalidadeAssinatura from './TelaMensalidadeAssinatura';
import { useBackHandler } from '../utils/useBackHandler';
import BotaoVoltar from './BotaoVoltar';
import { formatarEndereco } from '../utils/address';
import ProfileCard from './ProfileCard';
import CronometroAtendimento, { parseDataServidorUTC } from './CronometroAtendimento';
import DeslocamentoAtendimento from './DeslocamentoAtendimento';
import ChatRoom from './ChatRoom';
import AnunciarVagas from './AnunciarVagas';
import AvisoGratuidadeCadeira from './AvisoGratuidadeCadeira';
import EnviarVagaDireta from './EnviarVagaDireta';
import { textoDistanciaCandidato } from '../utils/vagas';

function AvatarFreelancer({ nome, foto, API_URL, size = 32 }) {
    const url = foto ? resolveMediaUrl(foto, API_URL) : '';
    const iniciais = (nome || '?').trim().split(/\s+/).slice(0, 2).map((p) => p[0]).join('').toUpperCase();
    if (url) {
        return (
            <img
                src={url}
                alt={nome || 'Freelancer'}
                style={{ width: size, height: size }}
                className="rounded-full object-cover border border-zinc-700 shrink-0"
            />
        );
    }
    return (
        <div
            style={{ width: size, height: size }}
            className="rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center text-[10px] font-bold text-zinc-300 shrink-0"
        >
            {iniciais || '?'}
        </div>
    );
}

const confirmarAcao = (mensagem) => {
    if (typeof window === 'undefined') return true;

    try {
        const userAgent = String(window.navigator?.userAgent || '').toLowerCase();
        const ambienteMobile = /android|iphone|ipad|ipod|wv|webview|capacitor/.test(userAgent);

        // Em webviews mobile, dialogos nativos (window.confirm) podem falhar
        // silenciosamente (retornar false sem mostrar nada); segue direto.
        if (ambienteMobile) return true;

        if (typeof window.confirm === 'function') {
            return window.confirm(mensagem);
        }

        return true;
    } catch (_err) {
        return true;
    }
};

// Cadeado do freelancer presente para clientes do app. Mostra o ESTADO atual:
// fechado (🔒) = só presencial; aberto (🔓) = clientes do app podem chamar.
function BotaoCadeadoClientesApp({ liberado, carregando, onClick }) {
    return (
        <button
            type="button"
            onClick={onClick}
            disabled={carregando}
            data-testid="cadeado-clientes-app"
            className={`${liberado ? 'bg-green-700 hover:bg-zinc-700' : 'bg-zinc-700 hover:bg-green-700'} disabled:opacity-50 text-white px-2 py-2 rounded-lg text-sm transition-all`}
            title={liberado ? 'Liberada para clientes do app — toque para fechar' : 'Fechada para clientes do app — toque para liberar'}
            aria-label={liberado ? 'Fechar cadeira para clientes do app' : 'Liberar cadeira para clientes do app'}
        >
            {carregando ? '…' : liberado ? '🔓' : '🔒'}
        </button>
    );
}

// Quantos atendimentos concluídos o histórico da aba Chamadas mostra por vez ao abrir.
const HISTORICO_LOTE = 20;

// Título das seções da aba Chamadas: barrinha laranja + rótulo em caixa alta + contador opcional.
function TituloSecaoChamadas({ id, texto, contador }) {
    return (
        <h2 id={id} className="flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-zinc-200">
            <span className="w-1 h-4 rounded-full bg-orange-500" aria-hidden="true" />
            {texto}
            {contador > 0 && (
                <span className="rounded-full bg-orange-500/15 border border-orange-500/30 px-1.5 py-0.5 text-[10px] font-extrabold text-orange-300 leading-none">
                    {contador}
                </span>
            )}
        </h2>
    );
}

export default function ShopDashboard({ token, logout, notify, API_URL }) {
    const TABS_VALIDAS = ['inicio', 'barbeiros', 'servicos', 'freelancers', 'agenda', 'avaliar', 'assinatura', 'perfil', 'pagamento'];
    const [services, setServices] = useState([]);
    const [newService, setNewService] = useState({ nome: '', valor: '', duracao_minutos: '30', categoria: 'outros', descricao: '' });
    const [editingServiceId, setEditingServiceId] = useState(null);
    const [editServiceForm, setEditServiceForm] = useState({ nome: '', valor: '', duracao_minutos: '' });
    const [savingServiceEdit, setSavingServiceEdit] = useState(false);
    const [user, setUser] = useState(null);
    const [userData, setUserData] = useState(null);
    const [barbeariaInfo, setBarbeariaInfo] = useState(null); // /barbearia/minha (Home: card da barbearia)
    const [fotoBarbearia, setFotoBarbearia] = useState(''); // foto/logo escolhida pelo dono no perfil
    const [barbeariaNome, setBarbeariaNome] = useState('');
    const [tab, setTab] = useState(() => {
        if (typeof window === 'undefined') return 'barbeiros';
        const tabSalva = localStorage.getItem('barbearia_dashboard_tab') || 'inicio';
        return TABS_VALIDAS.includes(tabSalva) ? tabSalva : 'inicio';
    });
    const [freelancerPerfilModal, setFreelancerPerfilModal] = useState(null); // { id, nome } — só abre o perfil, nenhuma outra ação
    const [vagaDiretaPara, setVagaDiretaPara] = useState(null); // { id, nome } — formulário de envio direto de vaga
    const [notificacoes, setNotificacoes] = useState([]); // sino: interesse de clientes, avaliações, etc (fonte única: Notificacao)
    const [notificacoesAbertas, setNotificacoesAbertas] = useState(false);
    const naoLidasCount = notificacoes.filter((n) => !n.lido).length;
    useBackHandler(() => {
        if (notificacoesAbertas) { setNotificacoesAbertas(false); return true; }
        if (vagaDiretaPara) { setVagaDiretaPara(null); return true; }
        if (freelancerPerfilModal) { setFreelancerPerfilModal(null); return true; }
        if (tab === 'freelancers' || tab === 'servicos') { setTab('barbeiros'); return true; }
        if (tab === 'avaliar') { setTab('agenda'); return true; }
        if (tab === 'pagamento') { setTab('perfil'); return true; }
        if (tab === 'assinatura') { setTab('barbeiros'); return true; }
        if (tab !== 'inicio') { setTab('inicio'); return true; }
        return false;
    }, [tab, freelancerPerfilModal, vagaDiretaPara, notificacoesAbertas]);

    const [agendamentos, setAgendamentos] = useState([]);
    const [freelancersPresentes, setFreelancersPresentes] = useState([]);
    const [freelancersDisponiveis, setFreelancersDisponiveis] = useState([]);
    const [freelancersPendentesAprovacao, setFreelancersPendentesAprovacao] = useState([]);
    const [freelancersProximosRegiao, setFreelancersProximosRegiao] = useState([]); // visibilidade: freelancers BarberMove perto da barbearia
    const [totalFreelancersCadastrados, setTotalFreelancersCadastrados] = useState(null); // total real na plataforma, sem filtro de distancia
    const [cadeirasBarbearia, setCadeirasBarbearia] = useState([]);
    const [loadingCadeirasBarbearia, setLoadingCadeirasBarbearia] = useState(false);
    const [ultimaAtualizacaoFreelancers, setUltimaAtualizacaoFreelancers] = useState(null);
    const [freelancerParaAvaliar, setFreelancerParaAvaliar] = useState(null); // { id, nome, foto, chamadoId? }
    const [avaliacoesRecemEnviadas, setAvaliacoesRecemEnviadas] = useState({}); // freelancer_id -> { nota, comentario }
    const [freelancerParaBloquear, setFreelancerParaBloquear] = useState(null); // { id, nome } — bloqueio discreto (perfil/avaliação)
    const [motivoBloqueioInput, setMotivoBloqueioInput] = useState('');
    const [bloqueandoFreelancer, setBloqueandoFreelancer] = useState(false);
    // Histórico de concluídos na aba Chamadas: começa fechado e só monta os cards ao abrir,
    // em lotes (HISTORICO_LOTE) para não renderizar centenas de cards de uma vez.
    const [historicoConcluidosExpandido, setHistoricoConcluidosExpandido] = useState(false);
    const [historicoLimite, setHistoricoLimite] = useState(HISTORICO_LOTE);
    useEffect(() => {
        if (tab === 'agenda') {
            setHistoricoConcluidosExpandido(false);
            setHistoricoLimite(HISTORICO_LOTE);
        }
    }, [tab]);
    // Toque no card do freelancer: abre APENAS o perfil (id real do usuário).
    const abrirPerfilFreelancer = (id, nome) => {
        const idNum = Number(id || 0);
        if (idNum) setFreelancerPerfilModal({ id: idNum, nome: nome || 'Freelancer' });
    };
    const [wsConectado, setWsConectado] = useState(false);
    const [_loading, _setLoading] = useState(false);
    const [barbeariaId, setBarbeariaId] = useState(null);
    const [resumoCadeiras, setResumoCadeiras] = useState(null); // /cadeiras/resumo
    const [vagasRelampago, setVagasRelampago] = useState([]);
    // Candidaturas da vaga de cadeira (freelancer manifesta interesse; o dono escolhe).
    const [candidatosPorVaga, setCandidatosPorVaga] = useState({}); // vaga_id -> [{ id, freelancer_id, nome, foto_perfil, criado_em }]
    const [escolhendoCandidatoId, setEscolhendoCandidatoId] = useState(null); // freelancer_id sendo escolhido agora
    const [acionandoCadeiraId, setAcionandoCadeiraId] = useState(null);
    const [cadeiraAnunciadaSucessoId, setCadeiraAnunciadaSucessoId] = useState(null);
    const [anunciandoProximaCadeira, setAnunciandoProximaCadeira] = useState(false);
    const [proximaCadeiraAnunciada, setProximaCadeiraAnunciada] = useState(false);
    const anuncioSucessoTimeoutRef = useRef(null);
    const anuncioProximaTimeoutRef = useRef(null);
    const freelancersPresentesNaBarbearia = useMemo(
        () => freelancersPresentes.filter((freelancer) =>
            freelancer?.presente_em_local &&
            (!freelancer?.barbearia_atual_id || Number(freelancer.barbearia_atual_id) === Number(barbeariaId))
        ),
        [freelancersPresentes, barbeariaId]
    );

    useEffect(() => {
        fetch(`${API_URL}/api/v1/documentos/status`, {
            headers: {'Authorization': `Bearer ${token}`}
        })
        .then(r => r.json())
        .then(data => {
            setUser(data);
            setUserData(data);
        })
        .catch(() => {});

        // Carregar barbearia do usuário autenticado
        fetch(`${API_URL}/api/v1/barbearia/minha`, {
            headers: {'Authorization': `Bearer ${token}`}
        })
        .then(r => r.ok ? r.json() : null)
        .then(data => {
            if (data && data.id) {
                setBarbeariaId(data.id);
                setBarbeariaInfo(data);
                if (data.nome) setBarbeariaNome(data.nome);
                setUserData(prev => ({ ...(prev || {}), id: data.usuario_id || prev?.id }));
            }
        })
        .catch(() => {});

        fetch(`${API_URL}/api/v1/usuarios/perfil-completo`, {
            headers: {'Authorization': `Bearer ${token}`}
        })
        .then(r => r.ok ? r.json() : null)
        .then(data => { if (data?.foto_perfil) setFotoBarbearia(data.foto_perfil); })
        .catch(() => {});
    }, [API_URL, token]);

    useEffect(() => {
        if (typeof window !== 'undefined') {
            localStorage.setItem('barbearia_dashboard_tab', tab);
        }
    }, [tab]);

    useEffect(() => () => {
        if (anuncioSucessoTimeoutRef.current) {
            clearTimeout(anuncioSucessoTimeoutRef.current);
        }
        if (anuncioProximaTimeoutRef.current) {
            clearTimeout(anuncioProximaTimeoutRef.current);
        }
    }, []);

    // Carregar agendamentos da barbearia (historico: mais recentes primeiro, vem pronto do backend)
    const carregarAgendamentos = useCallback(async () => {
        if (!barbeariaId) return;
        try {
            const res = await fetch(`${API_URL}/api/v1/barbearia/${barbeariaId}/agendamentos`, {
                headers: {
                    'Authorization': `Bearer ${token}`
                }
            });

            if (res.ok) {
                const data = await res.json();
                setAgendamentos(Array.isArray(data) ? data : data.agendamentos || []);
            }
        } catch (_err) {
            // mantém a última lista carregada
        }
    }, [barbeariaId, API_URL, token]);

    useEffect(() => {
        if (!barbeariaId) return;
        carregarAgendamentos();
        const interval = setInterval(carregarAgendamentos, 10000);
        return () => clearInterval(interval);
    }, [barbeariaId, carregarAgendamentos]);

    // Tique do cronômetro exibido nos atendimentos em andamento (mesma lógica do cliente/freelancer)
    const [agoraMsCronometro, setAgoraMsCronometro] = useState(Date.now());
    useEffect(() => {
        const t = setInterval(() => setAgoraMsCronometro(Date.now()), 1000);
        return () => clearInterval(t);
    }, []);

    // Cruza cadeiras com o chamado em_atendimento ativo (por freelancer), usado no destaque
    // "Atendimentos em andamento" da aba Chamadas/Agendamentos.
    const cadeirasComAtendimento = useMemo(() => {
        return cadeirasBarbearia.map((cadeira, index) => {
            const status = String(cadeira.status || cadeira.status_atendimento || '').trim().toLowerCase();
            const chamado = status === 'ocupada' && cadeira.freelancer_id
                ? agendamentos.find((ag) => (
                    String(ag.status || '').toLowerCase() === 'em_atendimento' &&
                    Number(ag.barbeiro_id) === Number(cadeira.freelancer_id)
                ))
                : null;
            return { cadeira, numeroExibido: index + 1, status, chamado };
        });
    }, [cadeirasBarbearia, agendamentos]);

    // Clientes com atendimento futuro (ainda não em_atendimento) com aquele freelancer,
    // exibidos na seção "Fila de espera" da aba Chamadas/Agendamentos.
    const filaDeEspera = useMemo(() => {
        return agendamentos.filter((ag) => (
            ['pendente', 'confirmado'].includes(String(ag.status || '').toLowerCase())
        ));
    }, [agendamentos]);

    // Só chamados confirmados (freelancer já aceitou) têm deslocamento real até a
    // barbearia pra acompanhar no mapa; pendente ainda nem tem freelancer definido.
    const deslocamentosAtivos = useMemo(() => {
        return filaDeEspera.filter((ag) => String(ag.status || '').toLowerCase() === 'confirmado');
    }, [filaDeEspera]);

    // Atendimentos em andamento da aba Chamadas: todo chamado em_atendimento, um card por
    // grupo de serviços (grupo_id) com os nomes de todos os serviços do grupo, e a cadeira
    // ocupada pelo freelancer quando houver. Só leitura dos mesmos `agendamentos`.
    const atendimentosEmAndamento = useMemo(() => {
        const vistos = new Set();
        const resultado = [];
        agendamentos.forEach((ag) => {
            if (String(ag.status || '').toLowerCase() !== 'em_atendimento') return;
            const chave = ag.grupo_id ? `g${ag.grupo_id}` : `c${ag.id}`;
            if (vistos.has(chave)) return;
            vistos.add(chave);
            const membros = ag.grupo_id
                ? agendamentos.filter((c) => c.grupo_id === ag.grupo_id && String(c.status || '').toLowerCase() !== 'cancelado')
                : [ag];
            const servicos = [...new Set(membros.map((c) => c.servico_nome || c.descricao).filter(Boolean))];
            const cadeira = cadeirasComAtendimento.find((c) => (
                c.status === 'ocupada' && ag.barbeiro_id != null && Number(c.cadeira.freelancer_id) === Number(ag.barbeiro_id)
            ));
            resultado.push({ chamado: ag, servicos, numeroCadeira: cadeira ? cadeira.numeroExibido : null });
        });
        return resultado;
    }, [agendamentos, cadeirasComAtendimento]);

    // Contagem da "Situação das cadeiras" da aba Chamadas (mesma fonte dos chips por cadeira).
    const contagemCadeirasChamadas = useMemo(() => {
        const resumo = { livres: 0, ocupadas: 0, bloqueadas: 0 };
        cadeirasComAtendimento.forEach(({ status }) => {
            if (status === 'ocupada') resumo.ocupadas += 1;
            else if (status === 'bloqueada') resumo.bloqueadas += 1;
            else resumo.livres += 1;
        });
        return resumo;
    }, [cadeirasComAtendimento]);

    // Concluídos (histórico recolhível, sem apagar dados) — vem do backend já ordenado do
    // mais recente para o mais antigo.
    const agendamentosHistoricoConcluidos = useMemo(() => (
        agendamentos.filter((ag) => String(ag.status || '').toLowerCase() === 'concluido')
    ), [agendamentos]);

    const totalAvaliacoesPendentes = useMemo(() => (
        agendamentosHistoricoConcluidos.filter((ag) => !(ag.avaliado_por_barbearia ?? ag.avaliado)).length
    ), [agendamentosHistoricoConcluidos]);

    // Freelancers que ja tem ao menos um atendimento concluido nesta barbearia
    // (historico real, nunca proximidade/disponibilidade) — usado para so
    // liberar a opcao "Avaliar" pra quem realmente ja trabalhou aqui.
    const freelancersComAtendimentoConcluido = useMemo(() => {
        const ids = new Set();
        agendamentos.forEach((ag) => {
            if (String(ag.status || '').toLowerCase() === 'concluido' && ag.barbeiro_id != null) {
                ids.add(Number(ag.barbeiro_id));
            }
        });
        return ids;
    }, [agendamentos]);

    // Avaliação profissional pendente (dono -> freelancer) do freelancer cujo perfil está
    // aberto no momento — identificado sempre por freelancer_id (ag.barbeiro_id), nunca por nome.
    const pendenciaAvaliacaoPerfil = useMemo(() => {
        if (!freelancerPerfilModal) return null;
        return agendamentos.find((ag) => (
            Number(ag.barbeiro_id) === Number(freelancerPerfilModal.id) &&
            String(ag.status || '').toLowerCase() === 'concluido' &&
            !(ag.avaliado_por_barbearia ?? ag.avaliado)
        )) || null;
    }, [agendamentos, freelancerPerfilModal]);

    // Abre a avaliação profissional já vinculada a um chamado concluído específico
    // (histórico -> avaliação), sempre pelo freelancer_id do chamado.
    const abrirAvaliacaoPendenteDoChamado = (ag) => {
        setFreelancerParaAvaliar({
            id: ag.barbeiro_id,
            nome: ag.barbeiro_nome || ag.nome_barbeiro,
            foto: null,
            chamadoId: ag.id,
        });
    };

    // Card de um item do histórico de agendamentos (ativo ou concluído). Sem botão de
    // bloqueio aqui (fica discreto no perfil do freelancer) — só aviso de avaliação pendente.
    const renderCardAgendamentoHistorico = (ag) => {
        const pendente = ag.status === 'concluido' && !(ag.avaliado_por_barbearia ?? ag.avaliado);
        return (
            <div key={ag.id} className="bm-card p-3.5 space-y-2.5 overflow-hidden">
                <div className="flex justify-between items-start">
                    <div className="min-w-0 pr-2">
                        <p className="font-bold text-sm truncate">{ag.servico_nome || ag.descricao || 'Serviço'}</p>
                        <p className="text-xs text-zinc-400 truncate">Cliente: {ag.cliente_nome || ag.nome_cliente}</p>
                        <p className="text-xs text-zinc-400 truncate">
                            Freelancer:{' '}
                            {ag.barbeiro_id ? (
                                <button
                                    type="button"
                                    onClick={(e) => { e.stopPropagation(); abrirPerfilFreelancer(ag.barbeiro_id, ag.barbeiro_nome || ag.nome_barbeiro); }}
                                    className="font-semibold text-orange-300 underline underline-offset-2"
                                >
                                    {ag.barbeiro_nome || ag.nome_barbeiro}
                                </button>
                            ) : (ag.barbeiro_nome || ag.nome_barbeiro)}
                        </p>
                        <p className="text-xs text-zinc-300">
                            {ag.data_hora_inicio ? formatarDataHoraSP(ag.data_hora_inicio) : 'Horário não definido'}
                        </p>
                    </div>
                    <div className={`text-xs px-2 py-1 rounded font-bold ${
                        ag.status === 'concluido' ? 'bg-green-600/20 text-green-400' :
                        ag.status === 'em_atendimento' ? 'bg-purple-600/20 text-purple-300' :
                        ag.status === 'confirmado' ? 'bg-blue-600/20 text-blue-400' :
                        ag.status === 'pendente' ? 'bg-yellow-600/20 text-yellow-400' :
                        'bg-red-600/20 text-red-400'
                    }`}>
                        {ag.status.toUpperCase()}
                    </div>
                </div>

                {ag.status === 'em_atendimento' && (
                    <CronometroAtendimento
                        chamado={ag}
                        chamadosGrupo={agendamentos}
                        chamadoAtivoId={ag.id}
                        isPausado={Boolean(ag.pausado)}
                        pausadoEmMs={ag.pausado_em ? parseDataServidorUTC(ag.pausado_em) : null}
                        pausaAcumuladaMs={Math.round((Number(ag.pausa_acumulada_segundos) || 0) * 1000)}
                        agoraMs={agoraMsCronometro}
                        compacto
                    />
                )}

                {/* ✅ APENAS VISUALIZAÇÃO - Dono não pode aceitar/recusar */}
                {ag.status === 'pendente' && (
                    <div className="bg-yellow-900/20 border border-yellow-600/30 p-2 rounded text-xs text-yellow-400">
                        ⏳ Aguardando aceitação do freelancer
                    </div>
                )}

                {/* Avaliação profissional (dono -> freelancer): só o aviso + botão, sem estrelas soltas
                    e sem bloqueio aqui — bloqueio fica discreto no perfil do freelancer. */}
                {pendente && (
                    <div className="pt-2 border-t border-zinc-700 flex items-center justify-between gap-2">
                        <p className="text-xs text-amber-400 font-bold">⚠️ Avaliação pendente</p>
                        <button
                            onClick={() => abrirAvaliacaoPendenteDoChamado(ag)}
                            className="shrink-0 py-1.5 px-3 bg-orange-600/15 hover:bg-orange-600/25 border border-orange-600/40 text-orange-300 rounded text-xs font-bold flex items-center gap-1.5"
                        >
                            <Star size={12} /> Avaliar
                        </button>
                    </div>
                )}
            </div>
        );
    };

    // Mesmos atendimentos em andamento já calculados pra aba Chamadas, reaproveitados
    // no destaque de alta prioridade da Tela Inicial (sem cronômetro/estado paralelo).
    const atendimentosAtivosInicio = useMemo(() => {
        return cadeirasComAtendimento.filter((c) => c.chamado);
    }, [cadeirasComAtendimento]);

    const carregarServicosBarbearia = useCallback(async () => {
        if (!barbeariaId) return;

        try {
            const res = await fetch(`${API_URL}/api/v1/barbearias/${barbeariaId}/servicos`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });

            if (!res.ok) {
                setServices([]);
                return;
            }

            const data = await res.json();
            const lista = Array.isArray(data?.servicos) ? data.servicos : [];
            setServices(lista);
        } catch (_err) {
            setServices([]);
        }
    }, [API_URL, barbeariaId, token]);

    useEffect(() => {
        if (!barbeariaId) return;
        carregarServicosBarbearia();
    }, [barbeariaId, carregarServicosBarbearia]);

    // Bloquear freelancer (somente barbearia <-> freelancer; nao afeta outras barbearias
    // nem o status geral do freelancer no BarberMove).
    const bloquearFreelancer = async (freelancerId, motivo) => {
        if (!barbeariaId) {
            notify('Barbearia não identificada', 'error');
            return false;
        }

        try {
            const res = await fetch(`${API_URL}/api/v1/barbearia/${barbeariaId}/bloquear-freelancer`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    freelancer_id: freelancerId,
                    motivo: motivo
                })
            });

            if (res.ok) {
                notify('Freelancer bloqueado nesta barbearia', 'success');
                carregarFreelancersPresentes();
                return true;
            }
            const error = await res.json().catch(() => ({}));
            notify(error.detail || 'Erro ao bloquear freelancer', 'error');
            return false;
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
            return false;
        }
    };

    // Avaliar freelancer (fonte unica: AvaliacaoFreelancer).
    // chamadoId opcional: quando ausente, e uma avaliacao de relacao (barbearia -> freelancer).
    const avaliarFreelancer = async (freelancerId, chamadoId, nota, comentario) => {
        try {
            const res = await fetch(`${API_URL}/api/v1/avaliacoes/freelancer/${freelancerId}`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    chamado_id: chamadoId || null,
                    nota: nota,
                    comentario: comentario || null
                })
            });

            if (res.ok) {
                notify('Avaliação enviada com sucesso!', 'success');
                return true;
            }
            const error = await res.json().catch(() => ({}));
            notify(error.detail || 'Erro ao enviar avaliação', 'error');
            return false;
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
            return false;
        }
    };

    // Carregar freelancers presentes
    const carregarFreelancersPresentes = useCallback(async () => {
        if (!barbeariaId) return;
        
        try {
            const res = await fetch(`${API_URL}/api/v1/barbearia/${barbeariaId}/barbeiros-presentes`, {
                headers: {'Authorization': `Bearer ${token}`}
            });
            if (res.ok) {
                const data = await res.json();
                setFreelancersPresentes(Array.isArray(data) ? data : []);
                setUltimaAtualizacaoFreelancers(new Date());
            }
        } catch (_err) {
            // Erro ao carregar freelancers
        }
    }, [API_URL, barbeariaId, token]);

    const carregarFreelancersDisponiveis = useCallback(async () => {
        try {
            const res = await fetch(`${API_URL}/api/v1/barbeiros/todos`, {
                headers: {'Authorization': `Bearer ${token}`}
            });
            if (!res.ok) {
                setFreelancersDisponiveis([]);
                return;
            }

            const data = await res.json();
            const lista = Array.isArray(data) ? data : [];

            const pendentes = lista.filter((f) => !f?.perfil_aprovado);
            setFreelancersPendentesAprovacao(pendentes);

            const disponiveis = lista.filter((f) => {
                if (!f?.perfil_aprovado) return false;
                if (!f?.disponivel || f?.offline) return false;
                if (f?.presente_em_local && f?.barbearia_atual_id && f.barbearia_atual_id !== barbeariaId) return false;
                return true;
            });

            setFreelancersDisponiveis(disponiveis);
            setUltimaAtualizacaoFreelancers(new Date());
        } catch (_err) {
            setFreelancersDisponiveis([]);
            setFreelancersPendentesAprovacao([]);
        }
    }, [API_URL, barbeariaId, token]);

    // Visibilidade (somente leitura): freelancers do BarberMove disponiveis perto
    // da barbearia. Centro = endereco fixo da loja; distancia so aproximada.
    const carregarFreelancersProximosRegiao = useCallback(async () => {
        if (!barbeariaId) return;
        try {
            const res = await fetch(`${API_URL}/api/v1/visibilidade/freelancers-proximos?raio_km=5`, {
                headers: {'Authorization': `Bearer ${token}`}
            });
            if (!res.ok) {
                setFreelancersProximosRegiao([]);
                return;
            }
            const data = await res.json();
            setFreelancersProximosRegiao(Array.isArray(data?.freelancers) ? data.freelancers : []);
        } catch (_err) {
            setFreelancersProximosRegiao([]);
        }
    }, [API_URL, barbeariaId, token]);

    // Sino de notificações (fonte única: Notificacao) — interesse de clientes,
    // avaliações recebidas e qualquer outra notificação já existente no sistema.
    const carregarNotificacoes = useCallback(async () => {
        if (!token) return;
        try {
            const res = await fetch(`${API_URL}/api/v1/notificacoes/?limite=20`, {
                headers: { 'Authorization': `Bearer ${token}` },
            });
            if (!res.ok) return;
            const data = await res.json();
            setNotificacoes(Array.isArray(data) ? data : []);
        } catch (_err) {
            // Notificações são um extra; falha silenciosa não deve travar o painel.
        }
    }, [API_URL, token]);

    const marcarNotificacaoLida = async (id) => {
        setNotificacoes((prev) => prev.map((n) => (n.id === id ? { ...n, lido: true } : n)));
        try {
            await fetch(`${API_URL}/api/v1/notificacoes/${id}/marcar-lida`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` },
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
                headers: { 'Authorization': `Bearer ${token}` },
            });
        } catch (_err) {
            // idem
        }
    };

    // Total real de freelancers cadastrados no BarberMove, independente de distancia
    // (mesma lista que a aba Freelancers ja usa, so que sem separar por status).
    const carregarTotalFreelancersCadastrados = useCallback(async () => {
        try {
            const res = await fetch(`${API_URL}/api/v1/barbeiros/todos`, {
                headers: {'Authorization': `Bearer ${token}`}
            });
            if (!res.ok) return;
            const data = await res.json();
            if (Array.isArray(data)) setTotalFreelancersCadastrados(data.length);
        } catch (_err) {
            // mantem o ultimo valor conhecido
        }
    }, [API_URL, token]);

    const carregarCadeirasBarbearia = useCallback(async () => {
        if (!barbeariaId) return;

        fetch(`${API_URL}/api/v1/cadeiras/resumo`, { headers: {'Authorization': `Bearer ${token}`} })
            .then((r) => (r.ok ? r.json() : null))
            .then((dados) => setResumoCadeiras(dados))
            .catch(() => setResumoCadeiras(null));

        try {
            setLoadingCadeirasBarbearia(true);
            const res = await fetch(`${API_URL}/api/v1/cadeiras/barbearia/${barbeariaId}`, {
                headers: {'Authorization': `Bearer ${token}`}
            });

            if (!res.ok) {
                setCadeirasBarbearia([]);
                return;
            }

            const data = await res.json();
            setCadeirasBarbearia(Array.isArray(data) ? data : []);
        } catch (_err) {
            setCadeirasBarbearia([]);
        } finally {
            setLoadingCadeirasBarbearia(false);
        }
    }, [API_URL, barbeariaId, token]);

    const carregarVagasRelampago = useCallback(async () => {
        if (!token) return;
        try {
            const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/minhas?limite=30`, {
                headers: {'Authorization': `Bearer ${token}`}
            });
            if (!res.ok) {
                setVagasRelampago([]);
                return;
            }

            const data = await res.json();
            setVagasRelampago(Array.isArray(data) ? data : []);
        } catch (_err) {
            setVagasRelampago([]);
        }
    }, [API_URL, token]);

    // Candidaturas da vaga de cadeira: freelancer manifesta interesse, o dono
    // escolhe. Carrega os candidatos de cada vaga ainda disponivel pra exibir
    // a lista "Freelancers candidatos para vaga de cadeira".
    const carregarCandidatosVaga = useCallback(async (vagaId) => {
        if (!token || !vagaId) return;
        try {
            const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/${vagaId}/candidatos`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            if (!res.ok) return;
            const data = await res.json();
            setCandidatosPorVaga((prev) => ({ ...prev, [vagaId]: Array.isArray(data) ? data : [] }));
        } catch (_err) {
            // mantem a ultima lista carregada
        }
    }, [API_URL, token]);

    const escolherFreelancerVaga = async (vagaId, freelancerId) => {
        if (!vagaId || !freelancerId) return;
        try {
            setEscolhendoCandidatoId(freelancerId);
            const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/${vagaId}/escolher-freelancer`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ barbeiro_id: freelancerId })
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data?.detail || 'Não foi possível escolher este freelancer');
            }
            notify('Freelancer escolhido! O chat privado da vaga foi liberado.', 'success');
            setCandidatosPorVaga((prev) => {
                const proximo = { ...prev };
                delete proximo[vagaId];
                return proximo;
            });
            carregarVagasRelampago();
            carregarCadeirasBarbearia();
            carregarFreelancersPresentes();
        } catch (err) {
            notify(err?.message || 'Erro ao escolher freelancer', 'error');
        } finally {
            setEscolhendoCandidatoId(null);
        }
    };

    const acionarCadeira = async (cadeiraId) => {
        if (!barbeariaId || !cadeiraId) {
            notify('Barbearia não identificada', 'error');
            return false;
        }

        try {
            setAcionandoCadeiraId(cadeiraId);
            const res = await fetch(`${API_URL}/api/v1/on-demand/cadeiras-acionadas/acionar`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    cadeira_id: cadeiraId,
                    raio_km: 5,
                    expira_em_minutos: 10
                })
            });

            if (res.ok) {
                const data = await res.json();
                notify(data.message || 'Cadeira acionada com sucesso', 'success');
                setCadeiraAnunciadaSucessoId(cadeiraId);
                if (anuncioSucessoTimeoutRef.current) {
                    clearTimeout(anuncioSucessoTimeoutRef.current);
                }
                anuncioSucessoTimeoutRef.current = setTimeout(() => {
                    setCadeiraAnunciadaSucessoId((atual) => (atual === cadeiraId ? null : atual));
                }, 1800);
                carregarCadeirasBarbearia();
                carregarFreelancersDisponiveis();
                carregarVagasRelampago();
                if (data?.cadeira_id) {
                    setVagasRelampago((prev) => {
                        const novaVaga = {
                            id: data.id || Date.now(),
                            cadeira_id: data.cadeira_id,
                            numero: data.numero,
                            barbearia_nome: barbeariaNome || data?.barbearia_nome || 'Barbearia',
                            barbearia_endereco: userData?.endereco || '',
                            status: 'disponivel',
                        };
                        const semDuplicata = prev.filter((vaga) => Number(vaga.cadeira_id) !== Number(novaVaga.cadeira_id));
                        return [novaVaga, ...semDuplicata];
                    });
                }
                return true;
            } else {
                const error = await res.json().catch(() => ({}));
                notify(error.detail || 'Erro ao acionar cadeira', 'error');
                return false;
            }
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
            return false;
        } finally {
            setAcionandoCadeiraId(null);
        }
    };

    const acionarPrimeiraCadeiraDisponivel = async () => {
        const primeiraDisponivel = cadeirasBarbearia.find((cadeira) => isCadeiraDisponivel(cadeira));
        if (!primeiraDisponivel) {
            notify('Nenhuma cadeira disponível para acionar', 'info');
            return;
        }
        setAnunciandoProximaCadeira(true);
        setProximaCadeiraAnunciada(false);
        const sucesso = await acionarCadeira(primeiraDisponivel.id);
        if (sucesso) {
            setProximaCadeiraAnunciada(true);
            if (anuncioProximaTimeoutRef.current) {
                clearTimeout(anuncioProximaTimeoutRef.current);
            }
            anuncioProximaTimeoutRef.current = setTimeout(() => {
                setProximaCadeiraAnunciada(false);
            }, 1800);
        }
        setAnunciandoProximaCadeira(false);
    };

    const isCadeiraDisponivel = (cadeira) => {
        const status = String(cadeira?.status || cadeira?.status_atendimento || '').trim().toLowerCase();
        return status === 'disponivel' || status === 'livre' || status === 'ativo';
    };

    const bloquearCadeira = async (cadeiraId) => {
        if (!barbeariaId) {
            notify('Barbearia não identificada', 'error');
            return;
        }

        try {
            const res = await fetch(`${API_URL}/api/v1/cadeiras/${cadeiraId}/bloquear`, {
                method: 'PUT',
                headers: {'Authorization': `Bearer ${token}`}
            });

            if (res.ok) {
                const data = await res.json();
                notify(data.message || 'Cadeira bloqueada com sucesso', 'success');
                carregarCadeirasBarbearia();
            } else {
                const error = await res.json().catch(() => ({}));
                notify(error.detail || 'Erro ao bloquear cadeira', 'error');
            }
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
        }
    };

    // Cadeado do freelancer PRESENTE: libera/fecha para clientes do app. Não mexe na
    // presença, no status online/offline nem nos atendimentos que já existem.
    const [alterandoCadeadoId, setAlterandoCadeadoId] = useState(null);
    const alterarCadeadoClientesApp = async (freelancerId, liberado) => {
        if (!freelancerId) return;
        setAlterandoCadeadoId(Number(freelancerId));
        try {
            const res = await fetch(`${API_URL}/api/v1/cadeiras/clientes-app/${freelancerId}`, {
                method: 'PUT',
                headers: {'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json'},
                body: JSON.stringify({ liberado }),
            });
            const data = await res.json().catch(() => ({}));
            if (res.ok) {
                notify(data.message || (liberado ? 'Cadeira liberada para clientes do app' : 'Cadeira fechada para clientes do app'), 'success');
            } else {
                notify(data.detail || 'Erro ao alterar o cadeado', 'error');
            }
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
        } finally {
            setAlterandoCadeadoId(null);
            carregarCadeirasBarbearia();
            carregarFreelancersPresentes();
        }
    };

    const desbloquearCadeira = async (cadeiraId) => {
        if (!barbeariaId) {
            notify('Barbearia não identificada', 'error');
            return;
        }

        try {
            const res = await fetch(`${API_URL}/api/v1/cadeiras/${cadeiraId}/desbloquear`, {
                method: 'PUT',
                headers: {'Authorization': `Bearer ${token}`}
            });

            if (res.ok) {
                const data = await res.json();
                notify(data.message || 'Cadeira desbloqueada com sucesso', 'success');
                carregarCadeirasBarbearia();
            } else {
                const error = await res.json().catch(() => ({}));
                notify(error.detail || 'Erro ao desbloquear cadeira', 'error');
            }
        } catch (_err) {
            notify('Erro ao conectar com servidor', 'error');
        }
    };

    useEffect(() => {
        if (!barbeariaId || tab !== 'barbeiros') return;

        // Sincronização inicial sempre ocorre.
        carregarFreelancersPresentes();
        carregarFreelancersDisponiveis();
        carregarCadeirasBarbearia();
        carregarVagasRelampago();

        // Se o WebSocket estiver conectado, não precisamos de polling.
        if (wsConectado) return;

        const interval = setInterval(() => {
            carregarFreelancersPresentes();
            carregarFreelancersDisponiveis();
            carregarCadeirasBarbearia();
            carregarVagasRelampago();
        }, 5000);
        return () => clearInterval(interval);
    }, [barbeariaId, tab, wsConectado, carregarFreelancersDisponiveis, carregarFreelancersPresentes, carregarCadeirasBarbearia, carregarVagasRelampago]);

    // Mantem a lista de candidatos de cada vaga ainda disponivel em dia (novo
    // freelancer se candidatando, etc.) sem exigir que o dono reabra a tela.
    useEffect(() => {
        const vagasAbertas = vagasRelampago.filter((vaga) => String(vaga?.status || '').toLowerCase() === 'disponivel');
        vagasAbertas.forEach((vaga) => carregarCandidatosVaga(vaga.id));
    }, [vagasRelampago, carregarCandidatosVaga]);

    useEffect(() => {
        // Home também mostra "Freelancers BarberMove perto de você" (mesmos dados
        // e mesma consulta de proximidade da aba "Freelancers", sem duplicar lógica).
        if (!barbeariaId || (tab !== 'freelancers' && tab !== 'inicio')) return;

        carregarFreelancersProximosRegiao();
        const interval = setInterval(carregarFreelancersProximosRegiao, 15000);
        return () => clearInterval(interval);
    }, [barbeariaId, tab, carregarFreelancersProximosRegiao]);

    useEffect(() => {
        if (!token) return;
        carregarNotificacoes();
        const interval = setInterval(carregarNotificacoes, 20000);
        return () => clearInterval(interval);
    }, [token, carregarNotificacoes]);

    useEffect(() => {
        if (tab !== 'inicio') return;
        carregarTotalFreelancersCadastrados();
        const interval = setInterval(carregarTotalFreelancersCadastrados, 60000);
        return () => clearInterval(interval);
    }, [tab, carregarTotalFreelancersCadastrados]);

    useEffect(() => {
        if (!barbeariaId || tab !== 'barbeiros') return;

        const WS_URL = import.meta.env.VITE_WS_URL?.trim() || getWsBaseUrl();
        const ws = new WebSocket(WS_URL);

        ws.onopen = () => {
            setWsConectado(true);
        };

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                const eventoBarbeariaId = data?.barbearia_id;
                if (eventoBarbeariaId && Number(eventoBarbeariaId) !== Number(barbeariaId)) {
                    return;
                }

                if (['freelancer_status_changed', 'cadeira_status_changed', 'cadeira_acionada', 'cadeira_liberada', 'cadeira_acionada_aberta', 'cadeira_acionada_fechada', 'cadeira_acionada_candidatura'].includes(data?.type)) {
                    carregarFreelancersPresentes();
                    carregarFreelancersDisponiveis();
                    carregarCadeirasBarbearia();
                    carregarVagasRelampago();
                }
            } catch {
                // Ignora mensagens não JSON como ping/pong
            }
        };

        ws.onclose = () => {
            setWsConectado(false);
        };

        ws.onerror = () => {
            setWsConectado(false);
        };

        return () => {
            setWsConectado(false);
            ws.close();
        };
    }, [API_URL, barbeariaId, tab, carregarFreelancersDisponiveis, carregarFreelancersPresentes, carregarCadeirasBarbearia, carregarVagasRelampago]);

    // Carrega o estado das cadeiras também na aba Chamadas/Agendamentos e na Tela
    // Inicial, para alimentar o destaque "Atendimento em andamento" sem exigir
    // atualização manual da tela nem que o dono clique em Chamados primeiro.
    useEffect(() => {
        if (!barbeariaId || (tab !== 'agenda' && tab !== 'inicio')) return;

        carregarCadeirasBarbearia();
        const interval = setInterval(carregarCadeirasBarbearia, 10000);
        return () => clearInterval(interval);
    }, [barbeariaId, tab, carregarCadeirasBarbearia]);

    const addService = async (e) => {
        e.preventDefault();
        if (!newService.nome || !newService.valor) {
            notify("Preencha nome e valor", "error");
            return;
        }

        if (!barbeariaId) {
            notify("Barbearia não identificada", "error");
            return;
        }

        try {
            const res = await fetch(`${API_URL}/api/v1/barbearias/${barbeariaId}/servicos`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    nome: newService.nome.trim(),
                    categoria: newService.categoria || 'outros',
                    descricao: newService.descricao?.trim() || newService.nome.trim(),
                    valor: Number(newService.valor),
                    duracao_minutos: Number(newService.duracao_minutos) || 30,
                })
            });

            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data.detail || 'Não foi possível salvar o serviço');
            }

            setNewService({ nome: '', valor: '', duracao_minutos: '30', categoria: 'outros', descricao: '' });
            await carregarServicosBarbearia();
            notify(data.mensagem || 'Serviço adicionado!', 'success');
        } catch (err) {
            notify(err.message || 'Erro ao salvar serviço', 'error');
        }
    };

    const iniciarEdicaoServico = (servico) => {
        setEditingServiceId(servico.id);
        setEditServiceForm({
            nome: servico.nome || '',
            valor: String(servico.valor ?? ''),
            duracao_minutos: String(servico.duracao_minutos ?? '30'),
        });
    };

    const cancelarEdicaoServico = () => {
        setEditingServiceId(null);
        setEditServiceForm({ nome: '', valor: '', duracao_minutos: '' });
    };

    const salvarEdicaoServico = async (servicoId) => {
        if (!editServiceForm.nome.trim() || !editServiceForm.valor) {
            notify('Preencha nome e valor', 'error');
            return;
        }

        setSavingServiceEdit(true);
        try {
            const res = await fetch(`${API_URL}/api/v1/servicos/${servicoId}`, {
                method: 'PUT',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({
                    nome: editServiceForm.nome.trim(),
                    valor: Number(editServiceForm.valor),
                    duracao_minutos: Number(editServiceForm.duracao_minutos) || 30,
                })
            });

            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data.detail || 'Não foi possível atualizar o serviço');
            }

            cancelarEdicaoServico();
            await carregarServicosBarbearia();
            notify(data.mensagem || 'Serviço atualizado!', 'success');
        } catch (err) {
            notify(err.message || 'Erro ao atualizar serviço', 'error');
        } finally {
            setSavingServiceEdit(false);
        }
    };

    const excluirServico = async (servico) => {
        if (!confirmarAcao(`Excluir o serviço "${servico.nome}"? Essa ação não pode ser desfeita.`)) {
            return;
        }

        try {
            const res = await fetch(`${API_URL}/api/v1/servicos/${servico.id}`, {
                method: 'DELETE',
                headers: { 'Authorization': `Bearer ${token}` }
            });

            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || 'Não foi possível excluir o serviço');
            }

            await carregarServicosBarbearia();
            notify('Serviço excluído!', 'success');
        } catch (err) {
            notify(err.message || 'Erro ao excluir serviço', 'error');
        }
    };

    return (
        <div className="min-h-[100dvh] w-full bg-[#050505] text-white font-sans flex justify-center overflow-x-hidden">
            <div className="app-container w-full min-h-[100dvh] max-w-[430px] flex flex-col overflow-x-hidden bg-[#050505] shadow-[0_0_0_1px_rgba(255,255,255,0.04)]">
            <div className="sticky top-0 z-20 px-3 pt-3 pb-2 bg-[#050505]/95 backdrop-blur-xl flex-shrink-0">
                <div className="flex justify-between items-center rounded-[1.5rem] border border-zinc-800/80 bg-zinc-950/90 px-4 py-3 shadow-xl shadow-black/25">
                    {tab === 'inicio' ? (
                    <div className="flex items-center gap-3 min-w-0">
                        <AvatarFreelancer nome={barbeariaNome || 'Barbearia'} foto={fotoBarbearia} API_URL={API_URL} size={40} />
                        <h1 className="text-base font-black tracking-tight truncate">{barbeariaNome || 'Minha barbearia'}</h1>
                        {user?.documento_verificado && (
                            <CheckCircle size={14} className="text-blue-500 fill-blue-500 shrink-0" />
                        )}
                    </div>
                    ) : (
                    <div className="flex items-center gap-2 min-w-0">
                        <BotaoVoltar />
                        <h1 className="text-lg font-black tracking-tight flex items-center gap-2 truncate">
                            <Store size={18} className="text-orange-500"/> Loja
                        </h1>
                        {user?.documento_verificado && (
                            <CheckCircle size={14} className="text-blue-500 fill-blue-500" />
                        )}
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
                        <button onClick={logout} className="h-10 w-10 rounded-full bg-zinc-900 border border-zinc-800 flex items-center justify-center text-zinc-400 hover:text-white hover:bg-zinc-800 transition-colors"><LogOut size={18}/></button>
                        )}
                    </div>
                </div>
            </div>

            <div className="flex-1 overflow-visible pb-[calc(6rem+env(safe-area-inset-bottom))]">

                {/* ABA: INÍCIO — Minha barbearia -> Freelancers BarberMove perto de mim -> Total */}
                {tab === 'inicio' && (
                    <div className="p-4 space-y-4 max-w-3xl mx-auto w-full">
                        {/* 30 dias grátis da 1ª cadeira (some quando a cadeira vira assinatura paga). */}
                        <AvisoGratuidadeCadeira
                            API_URL={API_URL}
                            token={token}
                            notify={notify}
                            onAbrirAssinatura={() => setTab('assinatura')}
                        />
                        {/* AVALIAR FREELANCER: liberada na confirmação final da diária (1 por diária). */}
                        <AvaliacoesDiariaPendentes API_URL={API_URL} token={token} notify={notify} />
                        <div className="bm-card bg-zinc-900 rounded-2xl px-3 py-2.5 border border-zinc-800/60 flex items-center gap-3">
                            <AvatarFreelancer nome={barbeariaNome || 'Barbearia'} foto={fotoBarbearia} API_URL={API_URL} size={40} />
                            <div className="min-w-0 flex-1">
                                <p className="text-sm font-bold text-white truncate">{barbeariaNome || 'Minha barbearia'}</p>
                                {barbeariaInfo?.endereco && (
                                    <p className="text-[11px] text-zinc-400 truncate">📍 {formatarEndereco(barbeariaInfo.endereco) || barbeariaInfo.endereco}</p>
                                )}
                            </div>
                            {barbeariaInfo?.status_online && !barbeariaInfo?.bloqueada && (
                                <span className="shrink-0 rounded-full border border-green-500/40 bg-green-500/10 px-2 py-0.5 text-[10px] font-black text-green-400">ABERTA</span>
                            )}
                        </div>

                        {/* Freelancers BarberMove perto de você: mesma consulta de proximidade
                            da aba "Freelancers" (visibilidade). Toque abre o perfil do freelancer. */}
                        <div className="space-y-3">
                            <h3 className="text-base font-black text-white leading-tight uppercase tracking-wide">
                                Freelancers BarberMove<br /><span className="text-orange-500">perto de você</span>
                            </h3>
                            {freelancersProximosRegiao.length === 0 ? (
                                <p className="text-xs text-zinc-500">Nenhum freelancer perto de você agora.</p>
                            ) : (
                                <div className="space-y-2">
                                    {freelancersProximosRegiao.map((f) => {
                                        const presente = f.status === 'presente';
                                        return (
                                            <div
                                                key={f.usuario_id}
                                                onClick={() => abrirPerfilFreelancer(f.usuario_id, f.nome)}
                                                role="button"
                                                tabIndex={0}
                                                className="bm-card bg-zinc-900 border border-zinc-800/60 rounded-2xl p-3 flex items-center gap-3 cursor-pointer hover:border-orange-500 transition-colors"
                                            >
                                                <div className="relative shrink-0">
                                                    <AvatarFreelancer nome={f.nome} foto={f.foto_perfil} API_URL={API_URL} size={52} />
                                                    <span className={`absolute bottom-0 right-0 w-3.5 h-3.5 rounded-full border-2 border-zinc-900 ${presente ? 'bg-orange-500' : 'bg-green-500'}`} />
                                                </div>
                                                <div className="min-w-0 flex-1">
                                                    <p className="text-sm font-bold text-white truncate">{f.nome}</p>
                                                    <p className={`text-xs ${presente ? 'text-orange-300' : 'text-green-400'}`}>
                                                        {presente ? '💈 Presente na barbearia' : '🟢 Disponível na região'}
                                                    </p>
                                                </div>
                                                <span className="shrink-0 text-xs text-zinc-400 font-semibold">📍 {f.distancia_aproximada}</span>
                                            </div>
                                        );
                                    })}
                                </div>
                            )}
                        </div>

                        <AnunciarVagas
                            API_URL={API_URL}
                            token={token}
                            notify={notify}
                            onVerPerfil={abrirPerfilFreelancer}
                            onAbrirAssinatura={() => setTab('assinatura')}
                        />

                        {totalFreelancersCadastrados != null && (
                            <div className="bm-card bg-zinc-900 rounded-2xl p-3 border border-zinc-800/60 flex items-center justify-between gap-3">
                                <p className="text-[11px] font-bold text-zinc-400 uppercase tracking-wide">Total de freelancers cadastrados</p>
                                <p className="text-lg font-black text-orange-500">{totalFreelancersCadastrados}</p>
                            </div>
                        )}

                        {atendimentosAtivosInicio.length > 0 && (
                            <button
                                type="button"
                                onClick={() => setTab('agenda')}
                                className="w-full text-left bm-card bg-red-950/20 border border-red-600/40 rounded-2xl p-4 space-y-3 hover:border-red-500 transition-colors"
                            >
                                <div className="flex items-center gap-2">
                                    <span className="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
                                    <h3 className="text-sm font-black text-red-300 uppercase tracking-wide">
                                        {atendimentosAtivosInicio.length > 1 ? 'Atendimentos em andamento' : 'Atendimento em andamento'}
                                    </h3>
                                </div>
                                <div className="space-y-2">
                                    {atendimentosAtivosInicio.map(({ cadeira, numeroExibido, chamado }) => (
                                        <div key={cadeira.id} className="rounded-xl border border-zinc-800 bg-black/30 p-3 space-y-1.5">
                                            <p className="font-bold text-sm text-white">Cadeira {numeroExibido} — Ocupada</p>
                                            <p className="text-xs text-zinc-300 truncate">Freelancer: <span className="font-semibold text-white">{chamado.barbeiro_nome || chamado.nome_barbeiro}</span></p>
                                            <p className="text-xs text-zinc-300 truncate">Cliente: <span className="font-semibold text-white">{chamado.cliente_nome || chamado.nome_cliente}</span></p>
                                            <p className="text-xs text-zinc-300 truncate">Serviço: <span className="font-semibold text-white">{chamado.servico_nome || chamado.descricao || 'Serviço'}</span></p>
                                            <CronometroAtendimento
                                                chamado={chamado}
                                                chamadosGrupo={agendamentos}
                                                chamadoAtivoId={chamado.id}
                                                isPausado={Boolean(chamado.pausado)}
                                                pausadoEmMs={chamado.pausado_em ? parseDataServidorUTC(chamado.pausado_em) : null}
                                                pausaAcumuladaMs={Math.round((Number(chamado.pausa_acumulada_segundos) || 0) * 1000)}
                                                agoraMs={agoraMsCronometro}
                                                variante="dono"
                                                compacto
                                            />
                                        </div>
                                    ))}
                                </div>
                            </button>
                        )}

                    </div>
                )}

                {tab === 'barbeiros' && (
                    <div className="p-2 sm:p-4 space-y-3 pb-20 max-w-3xl mx-auto w-full">
                        <div className="grid grid-cols-3 gap-2">
                            <button type="button" onClick={() => setTab('barbeiros')} className="rounded-xl px-2 py-2 text-xs font-bold bg-orange-500 text-white">Cadeiras</button>
                            <button type="button" onClick={() => setTab('servicos')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Serviços</button>
                            <button type="button" onClick={() => setTab('freelancers')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Freelancers</button>
                        </div>
                        {user && !user.documento_verificado && (
                            <div className="bg-yellow-600/10 border border-yellow-600/30 p-2 rounded-lg flex items-center gap-2">
                                <AlertCircle size={14} className="text-yellow-500"/>
                                <span className="text-yellow-400 text-xs">Verificação pendente</span>
                            </div>
                        )}
                        
                        <h2 className="text-sm font-bold text-zinc-300 uppercase tracking-wide">Bem-vindo à Barbearia</h2>
                        <div className="bm-card p-3 text-xs text-zinc-400">
                            <p>Selecione uma aba abaixo para gerenciar sua barbearia.</p>
                        </div>

                        <div className="bg-purple-600/10 border border-purple-600/30 p-5 rounded-2xl mb-6">
                          <div className="flex items-center justify-between mb-4">
                                                        <div>
                                                            <h3 className="text-purple-400 font-bold text-sm flex items-center gap-2">💺 Cadeiras da barbearia</h3>
                                                            {resumoCadeiras && (
                                                                <p className="mt-1 text-[11px] font-bold text-zinc-200" data-testid="resumo-cadeiras">
                                                                    {resumoCadeiras.cadastradas} cadastradas · {resumoCadeiras.pagas} pagas · {resumoCadeiras.desbloqueadas} desbloqueadas · {resumoCadeiras.bloqueadas} bloqueadas
                                                                </p>
                                                            )}
                                                            <p className="mt-1 text-[11px] text-zinc-400">A ordem aqui é a ordem paga no plano. Se você tem 1 cadeira, só deve ver a Cadeira 1.</p>
                                                        </div>
                                                        <button
                                                            onClick={() => setTab('assinatura')}
                                                            className="bg-gradient-to-r from-orange-600 to-red-600 text-white px-3 py-1.5 rounded-2xl text-xs font-extrabold flex items-center gap-1 transition-all"
                                                        >
                                                            <span className="text-lg leading-none">+</span> Assinatura
                                                        </button>
                          </div>

                          {loadingCadeirasBarbearia ? (
                            <div className="flex items-center justify-center gap-2 py-6">
                              <div className="w-4 h-4 border-2 border-orange-500 border-t-transparent rounded-full animate-spin"></div>
                              <span className="text-xs text-zinc-400">Carregando cadeiras...</span>
                            </div>
                          ) : cadeirasBarbearia.length === 0 ? (
                            <div className="bg-zinc-900/80 p-4 rounded-xl border border-zinc-800 text-sm text-zinc-300">
                              <p className="mb-3">Nenhuma cadeira cadastrada ainda.</p>
                            </div>
                          ) : (
                            <div className="space-y-2">
                                                            {cadeirasBarbearia.map((cadeira, index) => {
                                                                const status = String(cadeira.status || cadeira.status_atendimento || '').trim().toLowerCase();
                                                                const disponivel = isCadeiraDisponivel(cadeira);
                                                                const vagaAbertaDaCadeira = vagasRelampago.find((vaga) => (
                                                                    Number(vaga?.cadeira_id) === Number(cadeira.id) &&
                                                                    String(vaga?.status || '').toLowerCase() === 'disponivel'
                                                                ));
                                                                const cadeiraComVagaAberta = Boolean(vagaAbertaDaCadeira);
                                                                const candidatosDaVaga = vagaAbertaDaCadeira ? (candidatosPorVaga[vagaAbertaDaCadeira.id] || []) : [];
                                const statusConfig = {
                                  disponivel: { bg: 'bg-black/40', border: 'border-green-600/30', label: '🟢 Disponível', labelColor: 'text-green-400', labelBg: 'bg-green-600/20' },
                                  ocupada: { bg: 'bg-black/40', border: 'border-orange-600/30', label: '🔴 Ocupada', labelColor: 'text-orange-300', labelBg: 'bg-orange-600/20' },
                                  bloqueada: { bg: 'bg-black/40', border: 'border-red-600/30', label: '🔒 Bloqueada', labelColor: 'text-red-400', labelBg: 'bg-red-600/20' }
                                };
                                const config = statusConfig[status] || (disponivel ? statusConfig.disponivel : statusConfig.ocupada);
                                const numeroExibido = index + 1;
                                const badgeText = disponivel
                                  ? '● Disponível agora'
                                  : status === 'ocupada' && cadeira.freelancer_nome
                                    ? `🔴 Ocupada por ${cadeira.freelancer_nome}`
                                    : config.label;
                                const chamadoDaCadeira = status === 'ocupada' && cadeira.freelancer_id
                                    ? agendamentos.find((ag) => (
                                        String(ag.status || '').toLowerCase() === 'em_atendimento' &&
                                        Number(ag.barbeiro_id) === Number(cadeira.freelancer_id)
                                    ))
                                    : null;

                                return (
                                  <div key={cadeira.id} className={`${config.bg} border ${config.border} p-3 rounded-lg transition-all hover:border-purple-600/50`}>
                                    <div className="flex items-center justify-between">
                                      <div className="flex-1">
                                                                                <p className="font-bold text-sm text-white">Cadeira {numeroExibido}</p>
                                                                                <div className="mt-1 flex flex-wrap items-center gap-2">
                                                                                    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] font-extrabold border ${disponivel ? 'bg-green-500/15 text-green-300 border-green-500/30' : config.labelBg + ' ' + config.labelColor + ' border-transparent'}`}>
                                                                                        {badgeText}
                                                                                    </span>
                                                                                </div>
                                                                                {status === 'ocupada' && cadeira.clientes_app_liberado != null && (
                                                                                    <p className={`text-[11px] mt-1 font-bold ${cadeira.clientes_app_liberado ? 'text-green-400' : 'text-zinc-400'}`}>
                                                                                        {cadeira.clientes_app_liberado
                                                                                            ? '🔓 Liberada para clientes do app'
                                                                                            : '🔒 Fechada para clientes do app (só presencial)'}
                                                                                    </p>
                                                                                )}
                                                                                <p className="text-[11px] text-zinc-500 mt-1">Essa é a cadeira paga do plano. O número interno do banco não muda a ordem exibida.</p>
                                      </div>
                                      <div className="flex gap-2">
                                                                                {disponivel && (
                                          <>
                                                                                        <button 
                                                                                            onClick={() => acionarCadeira(cadeira.id)}
                                                                                            disabled={acionandoCadeiraId === cadeira.id || cadeiraComVagaAberta}
                                                                                            className={`${cadeiraComVagaAberta ? 'bg-emerald-700 text-emerald-100 cursor-not-allowed' : 'bg-orange-600 hover:bg-orange-700 disabled:bg-orange-800/50 text-white'} px-3 py-2 rounded-lg text-xs font-bold transition-all`}
                                                                                            title={cadeiraComVagaAberta ? 'Esta cadeira já está anunciada como vaga relâmpago' : 'Usar quando quiser anunciar esta cadeira para barbeiros disponíveis'}
                                                                                        >
                                                                                            {acionandoCadeiraId === cadeira.id ? 'Anunciando...' : cadeiraComVagaAberta ? 'Vaga acionada' : cadeiraAnunciadaSucessoId === cadeira.id ? 'Anunciada' : 'Anunciar vaga'}
                                            </button>
                                            <button 
                                              onClick={() => bloquearCadeira(cadeira.id)}
                                              className="bg-zinc-700 hover:bg-red-700 text-white px-2 py-2 rounded-lg text-sm transition-all"
                                              title="Bloquear cadeira"
                                            >
                                              🔒
                                            </button>
                                          </>
                                        )}
                                                                                {/* O proprietário não finaliza o atendimento do freelancer (só ele, no
                                                                                    painel dele). O que o dono controla aqui é o cadeado: se esse
                                                                                    freelancer presente recebe ou não clientes do app. */}
                                                                                {status === 'ocupada' && cadeira.freelancer_id && cadeira.clientes_app_liberado != null && (
                                                                                    <BotaoCadeadoClientesApp
                                                                                        liberado={cadeira.clientes_app_liberado === true}
                                                                                        carregando={alterandoCadeadoId === Number(cadeira.freelancer_id)}
                                                                                        onClick={() => alterarCadeadoClientesApp(cadeira.freelancer_id, cadeira.clientes_app_liberado !== true)}
                                                                                    />
                                                                                )}
                                                                                {status === 'bloqueada' && (
                                          <button 
                                            onClick={() => desbloquearCadeira(cadeira.id)}
                                            className="bg-purple-600 hover:bg-purple-700 text-white px-2 py-2 rounded-lg text-sm transition-all"
                                            title="Desbloquear cadeira"
                                          >
                                            🔓
                                          </button>
                                        )}
                                      </div>
                                    </div>
                                    {chamadoDaCadeira && (
                                        <div className="mt-2">
                                            <CronometroAtendimento
                                                chamado={chamadoDaCadeira}
                                                chamadosGrupo={agendamentos}
                                                chamadoAtivoId={chamadoDaCadeira.id}
                                                isPausado={Boolean(chamadoDaCadeira.pausado)}
                                                pausadoEmMs={chamadoDaCadeira.pausado_em ? parseDataServidorUTC(chamadoDaCadeira.pausado_em) : null}
                                                pausaAcumuladaMs={Math.round((Number(chamadoDaCadeira.pausa_acumulada_segundos) || 0) * 1000)}
                                                agoraMs={agoraMsCronometro}
                                                compacto
                                            />
                                        </div>
                                    )}
                                    {cadeiraComVagaAberta && (
                                        <div className="mt-3 rounded-lg border border-emerald-700/40 bg-black/30 p-3 space-y-2">
                                            <p className="text-[11px] font-black uppercase tracking-wide text-emerald-300">
                                                Freelancers candidatos para vaga de cadeira {candidatosDaVaga.length > 0 ? `(${candidatosDaVaga.length})` : ''}
                                            </p>
                                            {candidatosDaVaga.length === 0 ? (
                                                <p className="text-xs text-zinc-500">Nenhum freelancer se candidatou ainda.</p>
                                            ) : (
                                                <div className="space-y-2">
                                                    {candidatosDaVaga.map((candidato) => (
                                                        <div key={candidato.id} className="flex items-center justify-between gap-2 rounded-md border border-zinc-800 bg-zinc-950/60 p-2">
                                                            <button
                                                                type="button"
                                                                onClick={() => abrirPerfilFreelancer(candidato.freelancer_id, candidato.nome)}
                                                                className="min-w-0 flex-1 text-left"
                                                                title="Ver perfil do candidato"
                                                            >
                                                                <p className="text-xs font-bold text-white truncate underline decoration-dotted underline-offset-2">{candidato.nome}</p>
                                                                {textoDistanciaCandidato(candidato.distancia_km) && (
                                                                    <p className="text-[11px] text-zinc-400">{textoDistanciaCandidato(candidato.distancia_km)}</p>
                                                                )}
                                                            </button>
                                                            <button
                                                                type="button"
                                                                onClick={() => escolherFreelancerVaga(vagaAbertaDaCadeira.id, candidato.freelancer_id)}
                                                                disabled={escolhendoCandidatoId === candidato.freelancer_id}
                                                                className="shrink-0 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:bg-emerald-800/50 text-white px-2.5 py-1.5 text-[11px] font-bold"
                                                            >
                                                                {escolhendoCandidatoId === candidato.freelancer_id ? 'Escolhendo...' : 'Escolher freelancer'}
                                                            </button>
                                                        </div>
                                                    ))}
                                                </div>
                                            )}
                                        </div>
                                    )}
                                  </div>
                                );
                              })}
                                                            <button
                                                                onClick={acionarPrimeiraCadeiraDisponivel}
                                                                disabled={anunciandoProximaCadeira}
                                                                className={`w-full px-4 py-3 rounded-lg font-bold text-sm mt-3 transition-all duration-200 inline-flex items-center justify-center gap-2 transform ${proximaCadeiraAnunciada ? 'bg-emerald-600 hover:bg-emerald-600 ring-1 ring-emerald-300/40 shadow-lg shadow-emerald-500/20 scale-[1.02]' : 'bg-purple-600 hover:bg-purple-700 scale-100'} disabled:bg-purple-800/50 text-white`}
                              >
                                                                                                                                {anunciandoProximaCadeira ? (
                                                                                                                                    'Anunciando vaga...'
                                                                                                                                ) : proximaCadeiraAnunciada ? (
                                                                                                                                    <>
                                                                                                                                        <CheckCircle size={16} className="animate-pulse" />
                                                                                                                                        Vaga anunciada
                                                                                                                                    </>
                                                                                                                                ) : (
                                                                                                                                    '⚡ Anunciar próxima cadeira disponível'
                                                                                                                                )}
                              </button>
                            </div>
                          )}

                                                    <div className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950/50 p-3 text-xs text-zinc-300">
                                                        <p className="font-bold text-orange-300 mb-1">Como funciona</p>
                                                        <p className="text-zinc-400 leading-relaxed">
                                                            Você paga pelas cadeiras ativas do plano. Quando uma cadeira está <strong>disponível</strong>, o botão <strong>Anunciar vaga</strong> avisa os barbeiros que aquele posto pode ser usado.
                                                            Se você tem apenas 1 cadeira contratada, a tela deve mostrar só a <strong>Cadeira 1</strong>.
                                                        </p>
                                                    </div>

                          <div className="bg-zinc-900/50 p-3 rounded-lg mt-4 border border-zinc-800">
                            <p className="text-zinc-400 text-xs mb-2">💡 <strong>Dicas:</strong></p>
                            <ul className="text-zinc-500 text-[10px] space-y-1 ml-4">
                              <li>• Use <strong>"Anunciar vaga"</strong> quando quiser que barbeiros encontrem sua cadeira disponível</li>
                              <li>• <strong>Bloqueie</strong> cadeiras em manutenção ou reservadas</li>
                              <li>• O sistema libera automaticamente clientes quando faltam 15 min</li>
                            </ul>
                          </div>
                        </div>

                    </div>
                )}

                {/* ABA: CADASTRAR SERVIÇO */}
                {tab === 'servicos' && (
                    <div className="p-2 sm:p-4 space-y-3 pb-20 max-w-3xl mx-auto w-full">
                        <div className="grid grid-cols-3 gap-2">
                            <button type="button" onClick={() => setTab('barbeiros')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Cadeiras</button>
                            <button type="button" onClick={() => setTab('servicos')} className="rounded-xl px-2 py-2 text-xs font-bold bg-orange-500 text-white">Serviços</button>
                            <button type="button" onClick={() => setTab('freelancers')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Freelancers</button>
                        </div>

                        <div className="bg-zinc-900/60 p-5 rounded-2xl border border-purple-600/30">
                            <h3 className="font-bold mb-4 text-sm flex items-center gap-2 text-purple-400">⚙️ Cadastrar Serviço</h3>
                            <form onSubmit={addService} className="space-y-3 mb-4">
                              <input
                                className="w-full bg-black rounded-lg p-3 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                placeholder="Nome do serviço (ex: Corte Degradê)"
                                value={newService.nome}
                                onChange={e => setNewService({...newService, nome: e.target.value})}
                                required
                              />
                              <div className="grid grid-cols-2 gap-3">
                                <input
                                  className="bg-black rounded-lg p-3 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                  type="number"
                                  placeholder="Valor R$"
                                  value={newService.valor}
                                  onChange={e => setNewService({...newService, valor: e.target.value})}
                                  required
                                />
                                <input
                                  className="bg-black rounded-lg p-3 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                  type="number"
                                  placeholder="Duração (min)"
                                                                value={newService.duracao_minutos}
                                                                onChange={e => setNewService({...newService, duracao_minutos: e.target.value})}
                                  required
                                />
                              </div>
                              <button type="submit" className="w-full bg-orange-600 hover:bg-orange-700 text-white px-4 py-3 rounded-lg font-bold text-sm transition-all">+ Adicionar Serviço</button>
                            </form>
                            <div className="space-y-2">
                                {services.length > 0 ? (
                                  services.map(s => (
                                    editingServiceId === s.id ? (
                                      <div key={s.id} className="bg-black/60 p-3 rounded-lg border border-purple-500 space-y-2">
                                        <input
                                          className="w-full bg-black rounded-lg p-2 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                          placeholder="Nome do serviço"
                                          value={editServiceForm.nome}
                                          onChange={e => setEditServiceForm({ ...editServiceForm, nome: e.target.value })}
                                        />
                                        <div className="grid grid-cols-2 gap-2">
                                          <input
                                            className="bg-black rounded-lg p-2 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                            type="number"
                                            placeholder="Valor R$"
                                            value={editServiceForm.valor}
                                            onChange={e => setEditServiceForm({ ...editServiceForm, valor: e.target.value })}
                                          />
                                          <input
                                            className="bg-black rounded-lg p-2 border border-zinc-800 text-sm outline-none focus:border-purple-500 text-white"
                                            type="number"
                                            placeholder="Duração (min)"
                                            value={editServiceForm.duracao_minutos}
                                            onChange={e => setEditServiceForm({ ...editServiceForm, duracao_minutos: e.target.value })}
                                          />
                                        </div>
                                        <div className="flex gap-2">
                                          <button
                                            type="button"
                                            disabled={savingServiceEdit}
                                            onClick={() => salvarEdicaoServico(s.id)}
                                            className="flex-1 flex items-center justify-center gap-1 bg-green-600 hover:bg-green-700 disabled:opacity-60 text-white px-3 py-2 rounded-lg text-xs font-bold"
                                          >
                                            <Check size={14} /> Salvar
                                          </button>
                                          <button
                                            type="button"
                                            disabled={savingServiceEdit}
                                            onClick={cancelarEdicaoServico}
                                            className="flex-1 flex items-center justify-center gap-1 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-60 text-white px-3 py-2 rounded-lg text-xs font-bold"
                                          >
                                            <X size={14} /> Cancelar
                                          </button>
                                        </div>
                                      </div>
                                    ) : (
                                      <div key={s.id} className="flex justify-between items-center bg-black/60 p-3 rounded-lg border border-purple-600/20 hover:border-purple-600/40 transition-colors">
                                        <span className="text-sm font-medium text-white truncate mr-2">{s.nome}</span>
                                        <div className="text-right flex items-center gap-3 shrink-0">
                                          <span className="text-green-400 font-bold text-sm">R$ {parseFloat(s.valor).toFixed(2)}</span>
                                          <span className="text-purple-400 font-bold text-sm">{Number(s.duracao_minutos) || 30} min</span>
                                          <button
                                            type="button"
                                            onClick={() => iniciarEdicaoServico(s)}
                                            aria-label="Editar serviço"
                                            className="h-8 w-8 flex items-center justify-center rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-300 hover:text-white"
                                          >
                                            <Pencil size={14} />
                                          </button>
                                          <button
                                            type="button"
                                            onClick={() => excluirServico(s)}
                                            aria-label="Excluir serviço"
                                            className="h-8 w-8 flex items-center justify-center rounded-lg bg-red-900/40 hover:bg-red-700 text-red-300 hover:text-white"
                                          >
                                            <Trash2 size={14} />
                                          </button>
                                        </div>
                                      </div>
                                    )
                                  ))
                                ) : (
                                  <div className="text-center text-zinc-500 text-xs py-4">Nenhum serviço cadastrado ainda</div>
                                )}
                            </div>
                        </div>
                    </div>
                )}

                {/* ABA: FREELANCERS */}
                {tab === 'freelancers' && (
                    <div className="p-2 sm:p-4 space-y-3 pb-20 max-w-3xl mx-auto w-full">
                        <div className="grid grid-cols-3 gap-2">
                            <button type="button" onClick={() => setTab('barbeiros')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Cadeiras</button>
                            <button type="button" onClick={() => setTab('servicos')} className="rounded-xl px-2 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Serviços</button>
                            <button type="button" onClick={() => setTab('freelancers')} className="rounded-xl px-2 py-2 text-xs font-bold bg-orange-500 text-white">Freelancers</button>
                        </div>
                        <h2 className="text-sm font-bold text-zinc-300 uppercase tracking-wide">Controle de Freelancers</h2>

                        <div className="bg-green-900/20 border border-green-700 rounded-lg p-2.5 flex items-center justify-between">
                            <div className="flex items-center gap-2">
                                <span className="h-2.5 w-2.5 rounded-full bg-green-400 animate-pulse"></span>
                                <span className="text-xs font-bold text-green-300">EM TEMPO REAL</span>
                            </div>
                            <span className="text-[11px] text-zinc-300">
                                {ultimaAtualizacaoFreelancers
                                    ? `Atualizado às ${ultimaAtualizacaoFreelancers.toLocaleTimeString('pt-BR')}`
                                    : 'Sincronizando...'}
                            </span>
                        </div>

                        <button
                            onClick={() => {
                                carregarFreelancersPresentes();
                                carregarFreelancersDisponiveis();
                            }}
                            className="w-full py-2 bg-zinc-800 hover:bg-zinc-700 rounded text-xs font-bold"
                        >
                            🔄 Atualizar Lista
                        </button>

                        {/* PRESENTES */}
                        <div className="bm-card p-3 space-y-2">
                            <h3 className="text-xs font-bold text-zinc-400 uppercase tracking-wide">Freelancers Presentes</h3>
                            {freelancersPresentesNaBarbearia.length === 0 ? (
                                <p className="text-zinc-600 text-xs">Nenhum freelancer presente no momento</p>
                            ) : (
                                <div className="space-y-2">
                                    {freelancersPresentesNaBarbearia.map(freelancer => (
                                        <div
                                            key={freelancer.id}
                                            onClick={() => abrirPerfilFreelancer(freelancer.id, freelancer.nome)}
                                            role="button"
                                            tabIndex={0}
                                            className="bg-black/40 border border-zinc-700 rounded p-3 overflow-hidden cursor-pointer hover:border-zinc-500"
                                        >
                                            <div className="flex justify-between items-start mb-2">
                                                <div className="min-w-0 pr-2">
                                                    <p className="font-bold text-sm truncate">{freelancer.nome}</p>
                                                </div>
                                                <div className="flex items-center gap-1.5 shrink-0">
                                                    <span className="h-2 w-2 bg-green-500 rounded-full animate-pulse"></span>
                                                    <span className="text-[11px] font-bold text-green-400">Presente</span>
                                                </div>
                                            </div>
                                            {/* Mesmo cadeado da seção de cadeiras — aqui também para quem está
                                                presente sem uma cadeira vinculada no momento. */}
                                            {freelancer.clientes_app_liberado != null && (
                                                <div className="flex items-center justify-between gap-2">
                                                    <span className={`text-[11px] font-bold ${freelancer.clientes_app_liberado ? 'text-green-400' : 'text-zinc-400'}`}>
                                                        {freelancer.clientes_app_liberado ? 'Liberado para clientes do app' : 'Só presencial (app fechado)'}
                                                    </span>
                                                    <BotaoCadeadoClientesApp
                                                        liberado={freelancer.clientes_app_liberado === true}
                                                        carregando={alterandoCadeadoId === Number(freelancer.id)}
                                                        onClick={(e) => { e.stopPropagation(); alterarCadeadoClientesApp(freelancer.id, freelancer.clientes_app_liberado !== true); }}
                                                    />
                                                </div>
                                            )}
                                            {/* O proprietário é apenas observador do status. Só o próprio
                                                freelancer altera o status dele, no painel do freelancer. */}
                                            {/* Estar presente não dá direito à avaliação — só libera após
                                                um atendimento concluído de fato nesta barbearia. */}
                                            {freelancersComAtendimentoConcluido.has(Number(freelancer.id)) && (
                                                <button
                                                    onClick={(e) => { e.stopPropagation(); setFreelancerParaAvaliar({ id: freelancer.id, nome: freelancer.nome, foto: freelancer.foto_perfil }); }}
                                                    className="mt-2 w-full py-2 bg-orange-600/15 hover:bg-orange-600/25 border border-orange-600/40 text-orange-300 rounded text-xs font-bold flex items-center justify-center gap-1.5"
                                                >
                                                    <Star size={12} /> Avaliar freelancer
                                                </button>
                                            )}
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>

                        {/* DISPONÍVEIS */}
                        <div className="bm-card p-3 space-y-2">
                            <div className="flex items-center justify-between">
                                <h3 className="text-xs font-bold text-zinc-400 uppercase tracking-wide">Disponíveis para sua Barbearia</h3>
                                <span className="text-[11px] text-green-400 font-bold">{freelancersDisponiveis.length}</span>
                            </div>
                            {freelancersDisponiveis.length === 0 ? (
                                <p className="text-zinc-600 text-xs">Nenhum barbeiro disponível agora.</p>
                            ) : (
                                <div className="space-y-2">
                                    {freelancersDisponiveis.map((f) => (
                                        <div
                                            key={f.id ?? f.usuario_id}
                                            onClick={() => abrirPerfilFreelancer(f.id ?? f.usuario_id, f.nome)}
                                            role="button"
                                            tabIndex={0}
                                            className="bg-black/40 border border-zinc-700 rounded p-2 flex items-center justify-between gap-2 cursor-pointer hover:border-zinc-500"
                                        >
                                            <div className="min-w-0">
                                                <p className="text-sm font-bold text-white truncate">{f.nome}</p>
                                                <p className="text-[11px] text-zinc-400">{f.presente_em_local ? 'Disponível no local' : 'Disponível na região'}</p>
                                            </div>
                                            {freelancersComAtendimentoConcluido.has(Number(f.id ?? f.usuario_id)) && (
                                                <button
                                                    onClick={(e) => { e.stopPropagation(); setFreelancerParaAvaliar({ id: f.id ?? f.usuario_id, nome: f.nome, foto: f.foto_perfil }); }}
                                                    className="shrink-0 p-2 bg-orange-600/15 hover:bg-orange-600/25 border border-orange-600/40 text-orange-300 rounded"
                                                    title="Avaliar freelancer"
                                                >
                                                    <Star size={14} />
                                                </button>
                                            )}
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>

                        {/* FREELANCERS DO BARBERMOVE NA REGIÃO (camada de visibilidade) */}
                        <div className="bm-card p-3 space-y-2">
                            <div className="flex items-center justify-between">
                                <h3 className="text-xs font-bold text-zinc-400 uppercase tracking-wide">Freelancers do BarberMove perto daqui</h3>
                                <span className="text-[11px] text-green-400 font-bold">{freelancersProximosRegiao.length}</span>
                            </div>
                            <p className="text-[11px] text-zinc-500">Profissionais na sua região. Para chamar, use “Anunciar vaga” numa cadeira.</p>
                            {freelancersProximosRegiao.length === 0 ? (
                                <p className="text-zinc-600 text-xs">Nenhum freelancer do BarberMove disponível na região agora.</p>
                            ) : (
                                <div className="space-y-2">
                                    {freelancersProximosRegiao.map((f) => (
                                        <div
                                            key={f.usuario_id}
                                            onClick={() => abrirPerfilFreelancer(f.usuario_id, f.nome)}
                                            role="button"
                                            tabIndex={0}
                                            className="bg-black/40 border border-zinc-700 rounded p-2 flex items-center justify-between gap-2 cursor-pointer hover:border-zinc-500"
                                        >
                                            <div className="min-w-0">
                                                <p className="text-sm font-bold text-white truncate">{f.nome}</p>
                                                <p className="text-[11px] text-zinc-400">
                                                    {f.status === 'presente' ? '💈 Presente na barbearia' : '🟢 Disponível na região'}
                                                </p>
                                            </div>
                                            <span className="shrink-0 text-[11px] text-zinc-400 font-semibold">📍 {f.distancia_aproximada}</span>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>

                        {/* AGUARDANDO APROVAÇÃO */}
                        <div className="bm-card p-3 space-y-2">
                            <div className="flex items-center justify-between">
                                <h3 className="text-xs font-bold text-zinc-400 uppercase tracking-wide">Aguardando Aprovação</h3>
                                <span className="text-[11px] text-yellow-400 font-bold">{freelancersPendentesAprovacao.length}</span>
                            </div>
                            {freelancersPendentesAprovacao.length === 0 ? (
                                <p className="text-zinc-600 text-xs">Nenhum barbeiro pendente no momento.</p>
                            ) : (
                                <div className="space-y-2">
                                    {freelancersPendentesAprovacao.map((f) => (
                                        <div
                                            key={f.id ?? f.usuario_id}
                                            onClick={() => abrirPerfilFreelancer(f.id ?? f.usuario_id, f.nome)}
                                            role="button"
                                            tabIndex={0}
                                            className="bg-black/40 border border-zinc-700 rounded p-2 cursor-pointer hover:border-zinc-500"
                                        >
                                            <p className="text-sm font-bold text-white">{f.nome}</p>
                                            <p className="text-[11px] text-zinc-400">Perfil em análise</p>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>
                    </div>
                )}

                {tab === 'agenda' && (
                    <div className="p-2 sm:p-4 space-y-3 pb-20 max-w-3xl mx-auto w-full">
                        <div className="grid grid-cols-2 gap-2">
                            <button type="button" onClick={() => setTab('agenda')} className="rounded-xl px-3 py-2 text-xs font-bold bg-orange-500 text-white">Chamadas</button>
                            <button type="button" onClick={() => setTab('avaliar')} className="rounded-xl px-3 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Avaliar</button>
                        </div>
                        <section className="space-y-2.5" aria-labelledby="secao-em-andamento">
                            <TituloSecaoChamadas id="secao-em-andamento" texto="Atendimentos em andamento" contador={atendimentosEmAndamento.length} />

                            {atendimentosEmAndamento.length > 0 ? (
                                <div className="space-y-2">
                                    {atendimentosEmAndamento.map(({ chamado, servicos, numeroCadeira }) => (
                                        <div key={chamado.id} className="rounded-2xl border border-zinc-800 border-l-4 border-l-emerald-500 bg-zinc-900 p-3.5 space-y-2.5 overflow-hidden">
                                            <div className="flex items-start justify-between gap-2">
                                                <div className="min-w-0">
                                                    <p className="text-[10px] font-bold uppercase tracking-wide text-zinc-500">Cliente</p>
                                                    <p className="font-bold text-sm text-white truncate">{chamado.cliente_nome || chamado.nome_cliente}</p>
                                                </div>
                                                <span className="shrink-0 inline-flex items-center gap-1.5 text-[11px] font-extrabold text-emerald-300 bg-emerald-600/15 border border-emerald-600/30 px-2 py-1 rounded-full whitespace-nowrap">
                                                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" /> Em andamento
                                                </span>
                                            </div>
                                            <div className="space-y-1.5 text-xs text-zinc-300">
                                                <p className="flex items-center gap-2 min-w-0">
                                                    <Scissors size={13} className="shrink-0 text-orange-400" />
                                                    <span className="truncate font-semibold text-white">{servicos.length > 0 ? servicos.join(' + ') : 'Serviço'}</span>
                                                </p>
                                                <p className="flex items-center gap-2 min-w-0">
                                                    <User size={13} className="shrink-0 text-orange-400" />
                                                    <span className="truncate">
                                                        Freelancer:{' '}
                                                        {chamado.barbeiro_id ? (
                                                            <button
                                                                type="button"
                                                                onClick={() => abrirPerfilFreelancer(chamado.barbeiro_id, chamado.barbeiro_nome || chamado.nome_barbeiro)}
                                                                className="font-semibold text-white underline decoration-dotted underline-offset-2"
                                                            >
                                                                {chamado.barbeiro_nome || chamado.nome_barbeiro}
                                                            </button>
                                                        ) : (
                                                            <span className="font-semibold text-white">{chamado.barbeiro_nome || chamado.nome_barbeiro}</span>
                                                        )}
                                                    </span>
                                                </p>
                                                {numeroCadeira && (
                                                    <p className="flex items-center gap-2">
                                                        <Armchair size={13} className="shrink-0 text-orange-400" />
                                                        <span>Cadeira {numeroCadeira}</span>
                                                    </p>
                                                )}
                                            </div>
                                            <CronometroAtendimento
                                                    chamado={chamado}
                                                    chamadosGrupo={agendamentos}
                                                    chamadoAtivoId={chamado.id}
                                                    isPausado={Boolean(chamado.pausado)}
                                                    pausadoEmMs={chamado.pausado_em ? parseDataServidorUTC(chamado.pausado_em) : null}
                                                    pausaAcumuladaMs={Math.round((Number(chamado.pausa_acumulada_segundos) || 0) * 1000)}
                                                    agoraMs={agoraMsCronometro}
                                                variante="dono"
                                                compacto
                                            />
                                            <ChatRoom chamadoId={chamado.id} token={token} API_URL={API_URL} compact />
                                        </div>
                                    ))}
                                </div>
                            ) : (
                                <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-900/50 px-4 py-6 text-center">
                                    <p className="text-xs text-zinc-500">Nenhum atendimento em andamento no momento.</p>
                                </div>
                            )}
                        </section>

                        <section className="rounded-2xl border border-zinc-800 bg-zinc-900 p-3.5 space-y-3" aria-labelledby="secao-cadeiras">
                            <TituloSecaoChamadas id="secao-cadeiras" texto="Situação das cadeiras" />
                            {cadeirasComAtendimento.length === 0 ? (
                                <p className="text-xs text-zinc-500">Nenhuma cadeira cadastrada.</p>
                            ) : (
                                <>
                                    <div className="grid grid-cols-3 gap-2">
                                        <div className="rounded-xl border border-zinc-700 bg-zinc-800/60 px-2 py-2 text-center">
                                            <p className="text-lg font-black text-zinc-100 leading-none">{contagemCadeirasChamadas.livres}</p>
                                            <p className="mt-1 text-[10px] font-bold uppercase tracking-wide text-zinc-400">Livres</p>
                                        </div>
                                        <div className="rounded-xl border border-emerald-600/30 bg-emerald-600/10 px-2 py-2 text-center">
                                            <p className="text-lg font-black text-emerald-300 leading-none">{contagemCadeirasChamadas.ocupadas}</p>
                                            <p className="mt-1 text-[10px] font-bold uppercase tracking-wide text-emerald-400/80">Ocupadas</p>
                                        </div>
                                        <div className="rounded-xl border border-red-600/30 bg-red-600/10 px-2 py-2 text-center">
                                            <p className="text-lg font-black text-red-300 leading-none">{contagemCadeirasChamadas.bloqueadas}</p>
                                            <p className="mt-1 text-[10px] font-bold uppercase tracking-wide text-red-400/80">Bloqueadas</p>
                                        </div>
                                    </div>
                                    <div className="flex flex-wrap gap-2">
                                        {cadeirasComAtendimento.map(({ cadeira, numeroExibido, status }) => (
                                            <span
                                                key={cadeira.id}
                                                className={`inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full border ${
                                                    status === 'ocupada' ? 'bg-emerald-600/15 text-emerald-300 border-emerald-600/30' :
                                                    status === 'bloqueada' ? 'bg-red-600/15 text-red-300 border-red-600/30' :
                                                    'bg-zinc-800 text-zinc-400 border-zinc-700'
                                                }`}
                                            >
                                                {status === 'bloqueada' ? <Lock size={11} /> : <span className={`w-1.5 h-1.5 rounded-full ${status === 'ocupada' ? 'bg-emerald-400' : 'bg-zinc-500'}`} />}
                                                Cadeira {numeroExibido} — {status === 'ocupada' ? 'Ocupada' : status === 'bloqueada' ? 'Bloqueada' : 'Livre'}
                                            </span>
                                        ))}
                                    </div>
                                </>
                            )}
                        </section>

                        {filaDeEspera.length > 0 && (
                            <div className="space-y-2.5">
                                <TituloSecaoChamadas texto="Fila de espera" contador={filaDeEspera.length} />
                                <div className="space-y-2">
                                    {filaDeEspera.map((ag) => {
                                        const emAndamento = String(ag.status || '').toLowerCase() === 'confirmado';
                                        return (
                                            <div key={ag.id} className="bm-card p-3.5 space-y-1.5">
                                                <p className="font-bold text-sm text-white truncate">Cliente {ag.cliente_nome || ag.nome_cliente}</p>
                                                <p className="text-xs text-zinc-300 truncate">Freelancer: <span className="font-semibold text-white">{ag.barbeiro_nome || ag.nome_barbeiro}</span></p>
                                                <p className="text-xs text-zinc-300 truncate">Serviço: <span className="font-semibold text-white">{ag.servico_nome || ag.descricao || 'Serviço'}</span></p>
                                                <p className="text-xs text-zinc-300">
                                                    Status: {emAndamento ? (
                                                        <span className="font-semibold text-yellow-400">🟡 A caminho</span>
                                                    ) : (
                                                        <span className="font-semibold text-orange-400">🟠 Aguardando</span>
                                                    )}
                                                </p>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>
                        )}

                        {deslocamentosAtivos.length > 0 && (
                            <div className="space-y-2.5">
                                <TituloSecaoChamadas texto="Deslocamento" />
                                <div className="space-y-2">
                                    {deslocamentosAtivos.map((ag) => (
                                        <DeslocamentoAtendimento key={ag.id} chamado={ag} token={token} API_URL={API_URL} />
                                    ))}
                                </div>
                            </div>
                        )}

                        {/* Histórico de concluídos: começa fechado; os cards só são montados ao abrir,
                            em lotes. Os dados são os mesmos `agendamentos` (nenhuma consulta extra). */}
                        <section className="rounded-2xl border border-zinc-800 bg-zinc-900 overflow-hidden">
                            <button
                                type="button"
                                onClick={() => {
                                    setHistoricoConcluidosExpandido((v) => !v);
                                    setHistoricoLimite(HISTORICO_LOTE);
                                }}
                                aria-expanded={historicoConcluidosExpandido}
                                aria-controls="lista-historico-chamadas"
                                className="w-full flex items-start gap-3 p-3.5 text-left hover:bg-zinc-800/40 transition-colors"
                            >
                                <span className="shrink-0 w-10 h-10 rounded-xl bg-orange-500/15 text-orange-400 flex items-center justify-center">
                                    <History size={20} />
                                </span>
                                <span className="flex-1 min-w-0">
                                    <span className="flex items-center gap-2">
                                        <span className="font-bold text-sm text-white truncate">Histórico de atendimentos</span>
                                        <span className="shrink-0 rounded-full bg-zinc-800 border border-zinc-700 px-2 py-0.5 text-[11px] font-extrabold text-zinc-200">
                                            {agendamentosHistoricoConcluidos.length}
                                        </span>
                                    </span>
                                    <span className="block mt-0.5 text-[11px] text-zinc-400">Consulte atendimentos concluídos e avaliações pendentes.</span>
                                    {totalAvaliacoesPendentes > 0 && (
                                        <span className="block mt-1 text-[11px] font-bold text-amber-400">
                                            ⚠️ {totalAvaliacoesPendentes} {totalAvaliacoesPendentes === 1 ? 'avaliação pendente' : 'avaliações pendentes'}
                                        </span>
                                    )}
                                    <span className="mt-2 inline-flex items-center rounded-lg bg-orange-500 px-3 py-1.5 text-xs font-bold text-white">
                                        {historicoConcluidosExpandido ? 'Recolher histórico' : 'Ver histórico de chamadas'}
                                    </span>
                                </span>
                                <ChevronDown
                                    size={20}
                                    className={`shrink-0 self-center text-zinc-400 transition-transform duration-200 ${historicoConcluidosExpandido ? 'rotate-180' : ''}`}
                                />
                            </button>

                            {historicoConcluidosExpandido && (
                                <div id="lista-historico-chamadas" className="border-t border-zinc-800 p-2.5 space-y-2">
                                    {agendamentosHistoricoConcluidos.length === 0 ? (
                                        <p className="text-xs text-zinc-500 text-center py-4">Nenhum atendimento concluído ainda.</p>
                                    ) : (
                                        <>
                                            {agendamentosHistoricoConcluidos.slice(0, historicoLimite).map(renderCardAgendamentoHistorico)}
                                            {agendamentosHistoricoConcluidos.length > historicoLimite && (
                                                <button
                                                    type="button"
                                                    onClick={() => setHistoricoLimite((n) => n + HISTORICO_LOTE)}
                                                    className="w-full rounded-xl border border-zinc-700 bg-zinc-800/60 hover:bg-zinc-800 px-3 py-2 text-xs font-bold text-zinc-200"
                                                >
                                                    Mostrar mais ({agendamentosHistoricoConcluidos.length - historicoLimite} restantes)
                                                </button>
                                            )}
                                        </>
                                    )}
                                </div>
                            )}
                        </section>
                    </div>
                )}

                {tab === 'avaliar' && (
                    <div className="p-2 sm:p-4 pb-20 max-w-3xl mx-auto w-full space-y-3">
                        <div className="grid grid-cols-2 gap-2">
                            <button type="button" onClick={() => setTab('agenda')} className="rounded-xl px-3 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Chamadas</button>
                            <button type="button" onClick={() => setTab('avaliar')} className="rounded-xl px-3 py-2 text-xs font-bold bg-orange-500 text-white">Avaliar</button>
                        </div>
                        {userData ? (
                            <AbaPadronizadaAvaliacoes
                                usuarioId={userData.id}
                                tipoUsuario="barbearia"
                                nomeUsuario={userData.nome}
                                API_URL={API_URL}
                                token={token}
                                notify={notify}
                            />
                        ) : (
                            <div className="text-center py-10">
                                <div className="w-6 h-6 border-3 border-orange-500 border-t-transparent rounded-full animate-spin mx-auto mb-2"></div>
                                <p className="text-zinc-500 text-xs">Carregando...</p>
                            </div>
                        )}
                    </div>
                )}

                {tab === 'perfil' && (
                    <div className="p-2 sm:p-4 pb-24 max-w-3xl mx-auto w-full space-y-4">
                        <div className="grid grid-cols-2 gap-2">
                            <button type="button" onClick={() => setTab('perfil')} className="rounded-xl px-3 py-2 text-xs font-bold bg-orange-500 text-white">Dados</button>
                            <button type="button" onClick={() => setTab('pagamento')} className="rounded-xl px-3 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Carteira</button>
                        </div>
                        <TelaPerfilUsuario
                            userType="barbearia"
                            token={token}
                            API_URL={API_URL}
                            onLogout={logout}
                            onNotify={notify}
                            mostrarFinanceiroBarbearia={false}
                            mostrarCabecalho={false}
                        />
                    </div>
                )}

                {tab === 'assinatura' && barbeariaId && (
                    <div className="p-2 sm:p-4 pb-24 max-w-3xl mx-auto w-full">
                        <TelaMensalidadeAssinatura
                            token={token}
                            barbeariaId={barbeariaId}
                            API_URL={API_URL}
                            onNotify={notify}
                        />
                    </div>
                )}

                {tab === 'pagamento' && (
                    <div className="p-2 sm:p-4 pb-20 max-w-3xl mx-auto w-full space-y-3">
                        <div className="grid grid-cols-2 gap-2">
                            <button type="button" onClick={() => setTab('perfil')} className="rounded-xl px-3 py-2 text-xs font-bold bg-zinc-800 text-zinc-300 hover:bg-zinc-700">Dados</button>
                            <button type="button" onClick={() => setTab('pagamento')} className="rounded-xl px-3 py-2 text-xs font-bold bg-orange-500 text-white">Carteira</button>
                        </div>
                        <PaymentSection userType="barbearia" token={token} onNotify={notify} />
                    </div>
                )}
            </div>

            <div className="bm-bottom-nav sticky bottom-0 left-0 w-full h-[calc(5.1rem+env(safe-area-inset-bottom))] pb-[env(safe-area-inset-bottom)] grid grid-cols-4 gap-1 items-stretch z-40 px-2 sm:px-3">
                <button data-active={tab === 'inicio'} onClick={() => setTab('inicio')} className={`bm-bottom-nav-btn flex flex-col items-center justify-center gap-0.5 h-full text-center rounded-xl ${tab === 'inicio' ? 'text-orange-500 bg-orange-500/5' : 'text-zinc-400 hover:text-zinc-200'}`}><span className="text-sm">🏠</span><span className="text-[10px] leading-none">Início</span></button>
                <button data-active={tab === 'barbeiros' || tab === 'servicos' || tab === 'freelancers'} onClick={() => setTab('barbeiros')} className={`bm-bottom-nav-btn flex flex-col items-center justify-center gap-0.5 h-full text-center rounded-xl ${tab === 'barbeiros' || tab === 'servicos' || tab === 'freelancers' ? 'text-orange-500 bg-orange-500/5' : 'text-zinc-400 hover:text-zinc-200'}`}><Store size={14} /><span className="text-[10px] leading-none">Loja</span></button>
                <button data-active={tab === 'agenda' || tab === 'avaliar'} onClick={() => setTab('agenda')} className={`bm-bottom-nav-btn flex flex-col items-center justify-center gap-0.5 h-full text-center rounded-xl ${tab === 'agenda' || tab === 'avaliar' ? 'text-orange-500 bg-orange-500/5' : 'text-zinc-400 hover:text-zinc-200'}`}><Calendar size={14} /><span className="text-[10px] leading-none">Chamadas</span></button>
                <button data-active={tab === 'perfil' || tab === 'pagamento'} onClick={() => setTab('perfil')} className={`bm-bottom-nav-btn flex flex-col items-center justify-center gap-0.5 h-full text-center rounded-xl ${tab === 'perfil' || tab === 'pagamento' ? 'text-orange-500 bg-orange-500/5' : 'text-zinc-400 hover:text-zinc-200'}`}><User size={14} /><span className="text-[10px] leading-none">Perfil</span></button>
            </div>
            </div>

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
                                    onClick={() => !n.lido && marcarNotificacaoLida(n.id)}
                                    className={`w-full text-left rounded-xl border p-3 space-y-0.5 ${n.lido ? 'bg-black/20 border-zinc-800/60' : 'bg-orange-500/10 border-orange-500/30'}`}
                                >
                                    <div className="flex items-center justify-between gap-2">
                                        <p className="text-xs font-bold text-white truncate">{n.titulo}</p>
                                        {!n.lido && <span className="shrink-0 h-2 w-2 rounded-full bg-orange-400" />}
                                    </div>
                                    <p className="text-[11px] text-zinc-400">{n.mensagem}</p>
                                </button>
                            ))
                        )}
                    </div>
                </div>
            )}

            {freelancerPerfilModal && (
                <div className="fixed inset-0 bg-black/80 z-[2200] flex items-center justify-center p-4">
                    <div className="bg-zinc-950 border border-zinc-800 rounded-2xl w-full max-w-[420px] max-h-[90vh] overflow-y-auto p-4">
                        <div className="flex justify-between items-center mb-3">
                            <h3 className="text-sm font-bold text-white truncate">{freelancerPerfilModal.nome || 'Freelancer'}</h3>
                            <button onClick={() => setFreelancerPerfilModal(null)} className="text-zinc-400 px-2" aria-label="Fechar">✕</button>
                        </div>

                        {/* Envio direto: mesma vaga de diária do anúncio, só para este freelancer. */}
                        <button
                            type="button"
                            onClick={() => setVagaDiretaPara({ id: freelancerPerfilModal.id, nome: freelancerPerfilModal.nome || 'Freelancer' })}
                            data-testid="enviar-vaga"
                            className="mb-3 w-full rounded-xl bg-orange-500 px-3 py-2.5 text-sm font-black uppercase tracking-wide text-white hover:bg-orange-600"
                        >
                            Enviar vaga
                        </button>

                        {/* Avaliação profissional (dono -> freelancer) + bloqueio discreto */}
                        <div className="mb-3 rounded-xl border border-zinc-800 bg-black/30 p-3 space-y-2">
                            {avaliacoesRecemEnviadas[freelancerPerfilModal.id] ? (
                                <div>
                                    <p className="text-xs font-bold text-emerald-400 mb-1">✅ Avaliação registrada</p>
                                    <div className="flex items-center gap-1 mb-1">
                                        {[1, 2, 3, 4, 5].map((n) => (
                                            <Star
                                                key={n}
                                                size={13}
                                                className={n <= avaliacoesRecemEnviadas[freelancerPerfilModal.id].nota ? 'text-yellow-400 fill-yellow-400' : 'text-zinc-700'}
                                            />
                                        ))}
                                    </div>
                                    {avaliacoesRecemEnviadas[freelancerPerfilModal.id].comentario && (
                                        <p className="text-xs text-zinc-400">{avaliacoesRecemEnviadas[freelancerPerfilModal.id].comentario}</p>
                                    )}
                                </div>
                            ) : pendenciaAvaliacaoPerfil ? (
                                <div className="flex items-center justify-between gap-2">
                                    <p className="text-xs text-amber-400 font-bold">⚠️ Avaliação pendente</p>
                                    <button
                                        onClick={() => abrirAvaliacaoPendenteDoChamado(pendenciaAvaliacaoPerfil)}
                                        className="shrink-0 py-1.5 px-3 bg-orange-600/15 hover:bg-orange-600/25 border border-orange-600/40 text-orange-300 rounded text-xs font-bold flex items-center gap-1.5"
                                    >
                                        <Star size={12} /> Avaliar
                                    </button>
                                </div>
                            ) : freelancersComAtendimentoConcluido.has(Number(freelancerPerfilModal.id)) ? (
                                <button
                                    onClick={() => setFreelancerParaAvaliar({ id: freelancerPerfilModal.id, nome: freelancerPerfilModal.nome, foto: null, chamadoId: null })}
                                    className="w-full py-2 bg-orange-600/15 hover:bg-orange-600/25 border border-orange-600/40 text-orange-300 rounded text-xs font-bold flex items-center justify-center gap-1.5"
                                >
                                    <Star size={12} /> Avaliar freelancer
                                </button>
                            ) : (
                                <p className="text-xs text-zinc-500">Avaliação disponível após o primeiro atendimento concluído nesta barbearia.</p>
                            )}

                            {/* Bloqueio: discreto, só nesta barbearia. Não afeta o status do freelancer no resto do BarberMove. */}
                            <button
                                type="button"
                                onClick={() => { setMotivoBloqueioInput(''); setFreelancerParaBloquear({ id: freelancerPerfilModal.id, nome: freelancerPerfilModal.nome }); }}
                                className="text-[11px] text-zinc-500 hover:text-red-400 underline underline-offset-2"
                            >
                                Bloquear freelancer nesta barbearia
                            </button>
                        </div>

                        <ProfileCard
                            usuarioId={freelancerPerfilModal.id}
                            userType="barbeiro"
                            token={token}
                            onNotify={notify}
                        />
                    </div>
                </div>
            )}

            {vagaDiretaPara && (
                <EnviarVagaDireta
                    API_URL={API_URL}
                    token={token}
                    notify={notify}
                    freelancer={vagaDiretaPara}
                    onFechar={() => setVagaDiretaPara(null)}
                    onEnviada={() => setFreelancerPerfilModal(null)}
                    onAbrirAssinatura={() => { setFreelancerPerfilModal(null); setTab('assinatura'); }}
                />
            )}

            {freelancerParaAvaliar && (
                <AvaliacaoModal
                    isOpen
                    titulo="Avaliar freelancer"
                    subtitulo="Avaliacao vinculada a sua barbearia"
                    nomeAlvo={freelancerParaAvaliar.nome}
                    avatarUrl={freelancerParaAvaliar.foto}
                    textoBotao="Enviar avaliação"
                    onClose={() => setFreelancerParaAvaliar(null)}
                    onSubmit={async ({ nota, comentario }) => {
                        const ok = await avaliarFreelancer(freelancerParaAvaliar.id, freelancerParaAvaliar.chamadoId || null, nota, comentario);
                        if (ok) {
                            setAvaliacoesRecemEnviadas((prev) => ({ ...prev, [freelancerParaAvaliar.id]: { nota, comentario } }));
                            carregarAgendamentos();
                            setFreelancerParaAvaliar(null);
                        }
                        return ok;
                    }}
                />
            )}

            {freelancerParaBloquear && (
                <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-[9999] p-4">
                    <div className="bg-zinc-900 rounded-2xl w-full max-w-sm border border-zinc-800 p-5 space-y-4">
                        <div>
                            <h3 className="text-base font-bold text-white">Bloquear freelancer</h3>
                            <p className="text-xs text-zinc-400 mt-1">
                                {freelancerParaBloquear.nome} deixa de receber chamados desta barbearia. Ele continua ativo no BarberMove e pode atender outras barbearias normalmente.
                            </p>
                        </div>
                        <div>
                            <label className="text-xs font-bold text-zinc-400 block mb-1">Motivo do bloqueio (obrigatório)</label>
                            <textarea
                                value={motivoBloqueioInput}
                                onChange={(e) => setMotivoBloqueioInput(e.target.value)}
                                rows={3}
                                maxLength={300}
                                placeholder="Ex.: atraso recorrente, comportamento inadequado..."
                                className="w-full bg-zinc-800 border border-zinc-700 rounded-lg p-2.5 text-sm text-white placeholder-zinc-500 outline-none focus:border-red-500 resize-none"
                            />
                            <p className="text-[11px] text-zinc-500 mt-1">Visível apenas para o ADM.</p>
                        </div>
                        <div className="flex gap-2">
                            <button
                                onClick={() => { setFreelancerParaBloquear(null); setMotivoBloqueioInput(''); }}
                                disabled={bloqueandoFreelancer}
                                className="flex-1 bg-zinc-800 hover:bg-zinc-700 text-white py-2.5 rounded-lg text-sm font-bold disabled:opacity-50"
                            >
                                Cancelar
                            </button>
                            <button
                                onClick={async () => {
                                    const motivo = motivoBloqueioInput.trim();
                                    if (!motivo) {
                                        notify('Informe o motivo do bloqueio', 'error');
                                        return;
                                    }
                                    setBloqueandoFreelancer(true);
                                    const ok = await bloquearFreelancer(freelancerParaBloquear.id, motivo);
                                    setBloqueandoFreelancer(false);
                                    if (ok) {
                                        setFreelancerParaBloquear(null);
                                        setMotivoBloqueioInput('');
                                    }
                                }}
                                disabled={bloqueandoFreelancer || !motivoBloqueioInput.trim()}
                                className="flex-1 bg-red-600 hover:bg-red-700 disabled:bg-zinc-700 text-white py-2.5 rounded-lg text-sm font-bold disabled:opacity-50"
                            >
                                {bloqueandoFreelancer ? 'Bloqueando...' : 'Bloquear'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}