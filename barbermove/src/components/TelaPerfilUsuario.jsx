import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Camera, ChevronRight, LogOut, MessageCircle, Upload, Trash2, Loader } from 'lucide-react';
import ScreenWrapper from './ScreenWrapper';
import AppCard from './AppCard';
import Header from './Header';
import styles from './TelaPerfilUsuario.module.css';
import { getApiBaseUrl, resolveMediaUrl } from '../utils/api';
import { formatarEndereco } from '../utils/address';
import { useBackHandler } from '../utils/useBackHandler';
import BotaoVoltar from './BotaoVoltar';
import ChatSuporte from './ChatSuporte';
import DocumentosLegaisPerfil from './DocumentosLegaisPerfil';
import ExcluirConta from './ExcluirConta';
import { useSuporteNaoLidas } from '../utils/suporte';
import { TEMPOS_EXPERIENCIA_PERFIL } from '../utils/cadastroFreelancer';
import { AVISO_KIT_FREELANCER, ITENS_CONDICOES_ESTRUTURA, TEXTOS_CONDICOES_ESTRUTURA } from './EstruturaBarbearia';
import { gerarQrDataUrl, salvarMetodoPreferidoCliente, validarCartaoBasico } from './checkout/core';
import PagamentoPix, { usePixDisponivel } from './PagamentoPix';
import { criarPixAssinaturaCadeiras, orcarCadeiras } from '../utils/cobrancasPix';
import { precoCadeiraPorPosicao, mensalidadePorQuantidade } from '../utils/precosCadeiras';

const PERFIL_META = {
  cliente: { badge: 'Cliente Premium', titulo: 'Meu Perfil' },
  barbeiro: { badge: 'Barbeiro Profissional', titulo: 'Meu Perfil' },
  freelancer: { badge: 'Barbeiro Profissional', titulo: 'Meu Perfil' },
  barbearia: { badge: 'Barbearia Parceira', titulo: 'Meu Perfil' },
};

const calcularPrecoCadeira = precoCadeiraPorPosicao;
const calcularMensalidadeTotal = mensalidadePorQuantidade;

function moneyBRL(value) {
  return Number(value || 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function pareceQrEmImagem(valor) {
  if (!valor || typeof valor !== 'string') return false;
  const conteudo = valor.trim();
  if (!conteudo) return false;
  if (conteudo.startsWith('data:image')) return true;
  if (conteudo.startsWith('http://') || conteudo.startsWith('https://')) return true;
  if (conteudo.startsWith('iVBORw0KGgo')) return true;
  if (conteudo.startsWith('/9j/')) return true;
  if (conteudo.startsWith('R0lGOD')) return true;
  if (conteudo.startsWith('PHN2Zy')) return true;
  if (conteudo.startsWith('000201')) return false;
  if (conteudo.includes('BR.GOV.BCB.PIX')) return false;
  return conteudo.length > 80 && /^[A-Za-z0-9+/=\s]+$/.test(conteudo);
}

function pareceCodigoPix(valor) {
  if (!valor || typeof valor !== 'string') return false;
  const conteudo = valor.trim();
  if (!conteudo) return false;
  if (conteudo.startsWith('000201')) return true;
  return conteudo.includes('BR.GOV.BCB.PIX');
}

function normalizarPixPerfil(data) {
  const payload = data?.pix || data?.dados_pix || data?.data || data || {};
  const transactionData = payload?.point_of_interaction?.transaction_data || {};
  const nested = payload?.data || {};
  const cobr = payload?.cob || data?.cob || {};
  const loc = payload?.loc || data?.loc || {};

  const candidatosImagem = [
    payload.qrcode_base64,
    payload.qr_code_base64,
    payload.qrCodeBase64,
    payload.qrcode,
    payload.qr_code,
    payload.imagem_qr,
    transactionData.qr_code_base64,
    transactionData.qr_code,
    nested.qrcode_base64,
    nested.qr_code_base64,
    nested.qrcode,
    nested.qr_code,
    cobr.qrcode_base64,
    cobr.qr_code_base64,
    cobr.qrcode,
    cobr.qr_code,
    loc.qrcode_base64,
    loc.qr_code_base64,
    loc.qrcode,
    loc.qr_code,
  ];

  const candidatosTexto = [
    payload.pix_copia_cola,
    payload.codigo_pix,
    payload.copia_cola,
    payload.emv,
    payload.payload,
    payload.payload_pix,
    transactionData.qr_code,
    transactionData.payload,
    nested.pix_copia_cola,
    nested.codigo_pix,
    nested.copia_cola,
    nested.emv,
    nested.payload,
    nested.payload_pix,
    cobr.pix_copia_cola,
    cobr.codigo_pix,
    cobr.emv,
    loc.qrcode,
    loc.qr_code,
    data?.pix_copia_cola,
    data?.codigo_pix,
    data?.copia_cola,
    data?.emv,
    data?.payload,
    data?.payload_pix,
  ];

  let qrcodeBase64 = null;
  for (const item of candidatosImagem) {
    if (pareceQrEmImagem(item)) {
      qrcodeBase64 = item;
      break;
    }
  }

  let pixCopiaCola = '';
  for (const item of candidatosTexto) {
    if (pareceCodigoPix(item)) {
      pixCopiaCola = item;
      break;
    }
  }

  if (!pixCopiaCola) {
    pixCopiaCola = candidatosTexto.find((item) => typeof item === 'string' && item.trim()) || '';
  }

  return {
    ...payload,
    qrcode_base64: qrcodeBase64,
    pix_copia_cola: pixCopiaCola,
    valor: payload.valor ?? payload.amount ?? nested.valor ?? nested.amount ?? data?.valor_mensalidade ?? 0,
  };
}

function montarPixFinalPerfil(pixRaw) {
  const pixNormalizado = normalizarPixPerfil(pixRaw);
  const payloadBruto = pixRaw?.pix || pixRaw?.dados_pix || pixRaw?.data || pixRaw || {};
  const payloadData = payloadBruto?.data || {};
  const payloadCobr = payloadBruto?.cob || {};

  return {
    ...payloadBruto,
    ...pixNormalizado,
    qrcode_base64:
      pixNormalizado.qrcode_base64 ||
      payloadBruto.qrcode_base64 ||
      payloadBruto.qr_code_base64 ||
      payloadBruto.qrCodeBase64 ||
      payloadData.qrcode_base64 ||
      payloadData.qr_code_base64 ||
      payloadCobr.qrcode_base64 ||
      payloadCobr.qr_code_base64 ||
      null,
    pix_copia_cola:
      pixNormalizado.pix_copia_cola ||
      payloadBruto.pix_copia_cola ||
      payloadBruto.codigo_pix ||
      payloadBruto.copia_cola ||
      payloadBruto.emv ||
      payloadBruto.qrcode ||
      payloadBruto.qr_code ||
      payloadBruto.payload ||
      payloadData.pix_copia_cola ||
      payloadData.codigo_pix ||
      payloadData.copia_cola ||
      payloadData.emv ||
      payloadData.payload ||
      payloadCobr.pix_copia_cola ||
      payloadCobr.codigo_pix ||
      payloadCobr.emv ||
      '',
    valor:
      pixNormalizado.valor ??
      payloadBruto.valor ??
      payloadBruto.amount ??
      payloadData.valor ??
      payloadData.amount ??
      payloadCobr.valor_original ??
      payloadBruto.valor_mensalidade ??
      0,
  };
}

function getPixQrSrcPerfil(qrcodeBase64) {
  if (!qrcodeBase64) return '';
  const conteudo = String(qrcodeBase64).trim();
  if (!conteudo) return '';
  if (conteudo.startsWith('data:image')) return conteudo;
  if (conteudo.startsWith('http://') || conteudo.startsWith('https://')) return conteudo;

  const conteudoLimpo = conteudo.replace(/\s/g, '');
  if (!conteudoLimpo) return '';

  let mime = 'image/png';
  if (conteudoLimpo.startsWith('/9j/')) mime = 'image/jpeg';
  if (conteudoLimpo.startsWith('R0lGOD')) mime = 'image/gif';
  if (conteudoLimpo.startsWith('PHN2Zy')) mime = 'image/svg+xml';
  return `data:${mime};base64,${conteudoLimpo}`;
}

async function safeReadJson(response, fallback = null) {
  if (!response) return fallback;
  const contentType = response.headers?.get?.('content-type') || '';
  if (!contentType.includes('application/json')) return fallback;

  try {
    return await response.json();
  } catch (_err) {
    return fallback;
  }
}

async function cropSquareImage(file, options = {}) {
  const { outSize = 720, quality = 0.88, zoom = 1, panX = 0, panY = 0 } = options;

  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });

  const img = await new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = reject;
    image.src = dataUrl;
  });

  const baseSide = Math.min(img.width, img.height);
  const clampedZoom = Math.max(1, Math.min(2.5, Number(zoom || 1)));
  const cropSide = Math.max(1, Math.round(baseSide / clampedZoom));

  const maxShiftX = Math.max(0, Math.floor((img.width - cropSide) / 2));
  const maxShiftY = Math.max(0, Math.floor((img.height - cropSide) / 2));
  const clampedPanX = Math.max(-1, Math.min(1, Number(panX || 0)));
  const clampedPanY = Math.max(-1, Math.min(1, Number(panY || 0)));
  const sx = Math.max(0, Math.min(img.width - cropSide, Math.floor((img.width - cropSide) / 2 + (clampedPanX * maxShiftX))));
  const sy = Math.max(0, Math.min(img.height - cropSide, Math.floor((img.height - cropSide) / 2 + (clampedPanY * maxShiftY))));
  const finalSize = Math.max(1, Math.min(outSize, cropSide));

  const canvas = document.createElement('canvas');
  canvas.width = finalSize;
  canvas.height = finalSize;
  const ctx = canvas.getContext('2d');
  if (!ctx) return file;

  ctx.drawImage(img, sx, sy, cropSide, cropSide, 0, 0, finalSize, finalSize);

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
  if (!blob) return file;

  return new File([blob], `${Date.now()}-avatar.jpg`, { type: 'image/jpeg' });
}

async function compressImage(file, maxSize = 1080, quality = 0.82) {
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });

  const img = await new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = reject;
    image.src = dataUrl;
  });

  const ratio = Math.min(1, maxSize / Math.max(img.width, img.height));
  const width = Math.max(1, Math.round(img.width * ratio));
  const height = Math.max(1, Math.round(img.height * ratio));

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext('2d');
  if (!ctx) return file;

  ctx.drawImage(img, 0, 0, width, height);

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
  if (!blob) return file;

  return new File([blob], `${Date.now()}-${file.name.replace(/\.[^.]+$/, '')}.jpg`, { type: 'image/jpeg' });
}

export function TelaPerfilUsuario({
  userType = 'cliente',
  usuario,
  token,
  API_URL,
  aoSalvar,
  onLogout,
  onNotify: onNotifyProp,
  mostrarCabecalho = true,
  permitirEdicaoFoto = true,
  onStatusAtualizado,
}) {
  const onNotify = useCallback((mensagem, tipo = 'info') => {
    if (typeof onNotifyProp !== 'function') return;
    try {
      onNotifyProp(mensagem, tipo);
    } catch (err) {
      console.error('[perfil-cliente] falha ao notificar UI:', err);
    }
  }, [onNotifyProp]);

  const apiBase = useMemo(() => (API_URL || getApiBaseUrl() || '').replace(/\/$/, ''), [API_URL]);
  const perfilTipo = useMemo(() => {
    const tipoBruto = String(userType || usuario?.tipo || 'cliente').toLowerCase();
    return tipoBruto === 'freelancer' ? 'barbeiro' : tipoBruto;
  }, [userType, usuario?.tipo]);
  const meta = PERFIL_META[perfilTipo] || PERFIL_META.cliente;

  const [userId, setUserId] = useState(usuario?.id || null);
  const [nome, setNome] = useState(usuario?.nome || 'Usuario');
  const [email, setEmail] = useState(usuario?.email || '');
  const [telefone, setTelefone] = useState(usuario?.telefone || '');
  const [fotoPerfil, setFotoPerfil] = useState(usuario?.foto_perfil || '');
  const [portfolioFotos, setPortfolioFotos] = useState([]);
  const fotoPerfilResolvida = useMemo(() => resolveMediaUrl(fotoPerfil, apiBase), [fotoPerfil, apiBase]);
  const [fotoPerfilFalhou, setFotoPerfilFalhou] = useState(false);

  const [barbeariaId, setBarbeariaId] = useState(null);
  const [nomeBarbearia, setNomeBarbearia] = useState('');
  const [horarioFuncionamento, setHorarioFuncionamento] = useState('');
  // Perfil da barbearia: abre em modo visualizacao (limpo); o formulario so
  // aparece ao tocar "Editar perfil".
  const [editMode, setEditMode] = useState(false);
  const [chatSuporteAberto, setChatSuporteAberto] = useState(false);
  const [suporteNaoLidas, atualizarSuporteNaoLidas] = useSuporteNaoLidas(apiBase, token);
  const fecharChatSuporte = useCallback(() => {
    setChatSuporteAberto(false);
    atualizarSuporteNaoLidas();
  }, [atualizarSuporteNaoLidas]);
  const [mediaAvaliacao, setMediaAvaliacao] = useState(null); // { media, total } | null (avaliação de clientes)
  const [mediaAvaliacaoFreelancer, setMediaAvaliacaoFreelancer] = useState(null); // { media, total } | null (avaliação de freelancers)
  const [fotoMenuId, setFotoMenuId] = useState(null); // portfólio da barbearia: foto com menu aberto
  const substituirFotoInputRef = useRef(null);
  const fotoParaSubstituirRef = useRef(null);
  const [enderecoBarbearia, setEnderecoBarbearia] = useState('');
  const [cepBarbearia, setCepBarbearia] = useState('');
  const [numeroBarbearia, setNumeroBarbearia] = useState('');
  const [loadingCepBarbearia, setLoadingCepBarbearia] = useState(false);
  const [latitudeBarbearia, setLatitudeBarbearia] = useState(null);
  const [longitudeBarbearia, setLongitudeBarbearia] = useState(null);
  const [perfilBarbeariaTeste, setPerfilBarbeariaTeste] = useState(false);
  const [cadeirasPlano, setCadeirasPlano] = useState(1);
  const [cadeirasPlanoSalvas, setCadeirasPlanoSalvas] = useState(1);
  const [resumoCadeiras, setResumoCadeiras] = useState(null);
  const [metodoPagamentoPlano, setMetodoPagamentoPlano] = useState('pix');
  const [tipoCartaoPlano, setTipoCartaoPlano] = useState('cartao_credito');
  const [cartaoPlano, setCartaoPlano] = useState({ numero_cartao: '', titular: '', validade: '', cvv: '' });
  const [pixPlano, setPixPlano] = useState(null);
  const [pixPlanoQrFallback, setPixPlanoQrFallback] = useState('');
  const [pixPlanoImagemInvalida, setPixPlanoImagemInvalida] = useState(false);
  const [copiouPixPlano, setCopiouPixPlano] = useState(false);
  // Pix real (Mercado Pago): a cadeira nova só entra depois da aprovação, e a contagem
  // vem da assinatura nova (/assinaturas/minha-assinatura), que é a que limita as cadeiras.
  const pixReal = usePixDisponivel(apiBase, token);
  const pixRealRef = useRef(pixReal);
  pixRealRef.current = pixReal;
  const [cobrancaPlano, setCobrancaPlano] = useState(null);
  const carregarCadeirasAssinaturaNova = useCallback(async () => {
    try {
      const res = await fetch(`${apiBase}/api/v1/assinaturas/minha-assinatura`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return false;
      const assinatura = await res.json().catch(() => ({}));
      const qtd = Number(assinatura?.cadeiras_ativas);
      if (Number.isFinite(qtd) && qtd >= 1) {
        setCadeirasPlano(Math.min(50, qtd));
        setCadeirasPlanoSalvas(Math.min(50, qtd));
        return true;
      }
    } catch (_e) {
      // mantém a contagem atual
    }
    return false;
  }, [apiBase, token]);

  const [barberStatus, setBarberStatus] = useState('offline');
  // Etapa 7: freelancer presente pediu para sair mas ainda tem atendimentos pendentes.
  const [saidaPendente, setSaidaPendente] = useState(null); // 'online' | 'offline' | null
  const [tempoExperiencia, setTempoExperiencia] = useState('');
  const [tempoSelecionado, setTempoSelecionado] = useState('');
  const [salvandoTempo, setSalvandoTempo] = useState(false);
  const [perfilEmAnalise, setPerfilEmAnalise] = useState(false);
  const [perfilRecusado, setPerfilRecusado] = useState(false);
  const [atendimentosPendentes, setAtendimentosPendentes] = useState(0);
  const [barbeariaPresencaId, setBarbeariaPresencaId] = useState('');
  const [barbeariasDisponiveis, setBarbeariasDisponiveis] = useState([]);
  const [barbeariaAtualNome, setBarbeariaAtualNome] = useState('');
  const [barbeariaAtualEndereco, setBarbeariaAtualEndereco] = useState('');
  const barbeariaAtualEnderecoFormatado = formatarEndereco(barbeariaAtualEndereco);
  // Pagamento diário vencido (22:00, horário de SP) sem confirmação do ADM: status travado em OFFLINE.
  const [bloqueioPagamento, setBloqueioPagamento] = useState(null); // mensagem | null

  useEffect(() => {
    if (perfilTipo !== 'barbeiro' || !token || !apiBase) return undefined;
    let ativo = true;
    const carregar = () => {
      fetch(`${apiBase}/api/v1/freelancer/carteira/resumo`, { headers: { Authorization: `Bearer ${token}` } })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (!ativo || !d) return;
          const pd = d.pagamento_diario;
          setBloqueioPagamento(pd?.bloqueado ? (pd.mensagem_bloqueio || 'Status bloqueado por pagamento pendente.') : null);
        })
        .catch(() => {});
    };
    carregar();
    const t = setInterval(carregar, 30000);
    return () => { ativo = false; clearInterval(t); };
  }, [perfilTipo, token, apiBase]);

  // Condições e estrutura para freelancer: checklist fixo SIM/NÃO, editado
  // pelo dono aqui e exibido só para freelancers no perfil da barbearia.
  const [condicoesEstrutura, setCondicoesEstrutura] = useState({});
  const [salvandoCondicaoEstrutura, setSalvandoCondicaoEstrutura] = useState(null); // chave em salvamento

  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [portfolioFalhas, setPortfolioFalhas] = useState({});

  const [avatarSourceFile, setAvatarSourceFile] = useState(null);
  const [avatarDraftPreview, setAvatarDraftPreview] = useState('');
  const [avatarZoom, setAvatarZoom] = useState(1);
  const [avatarPanX, setAvatarPanX] = useState(0);
  const [avatarPanY, setAvatarPanY] = useState(0);
  const [avatarEditorOpen, setAvatarEditorOpen] = useState(false);
  const [avatarDragging, setAvatarDragging] = useState(false);
  const avatarDragRef = useRef({
    active: false,
    startX: 0,
    startY: 0,
    startPanX: 0,
    startPanY: 0,
  });
  const avatarPointersRef = useRef(new Map());
  const avatarPinchRef = useRef({ active: false, startDistance: 0, startZoom: 1 });
  const saveSuccessTimeoutRef = useRef(null);

  useEffect(() => {
    setFotoPerfilFalhou(false);
  }, [fotoPerfilResolvida]);

  // Back (app + Android): dentro do "Editar perfil" da barbearia, volta para o
  // perfil limpo antes de deixar a tela.
  useBackHandler(() => {
    if (perfilTipo === 'barbearia' && editMode) {
      setEditMode(false);
      return true;
    }
    return false;
  }, [perfilTipo, editMode]);

  const initial = (nome || '?').charAt(0).toUpperCase();

  const mensalidadeTotal = useMemo(() => calcularMensalidadeTotal(cadeirasPlano), [cadeirasPlano]);
  const mensalidadeAnterior = useMemo(() => calcularMensalidadeTotal(cadeirasPlanoSalvas), [cadeirasPlanoSalvas]);
  const precoCadeiraAtual = useMemo(() => calcularPrecoCadeira(cadeirasPlano), [cadeirasPlano]);
  const aumentoCadeirasPendente = useMemo(() => perfilTipo === 'barbearia' && cadeirasPlano > cadeirasPlanoSalvas, [perfilTipo, cadeirasPlano, cadeirasPlanoSalvas]);
  const exigirPagamentoMudancaCadeiras = useMemo(
    () => aumentoCadeirasPendente && !perfilBarbeariaTeste,
    [aumentoCadeirasPendente, perfilBarbeariaTeste]
  );
  const acrescimoMensalPlano = useMemo(() => Number(Math.max(0, mensalidadeTotal - mensalidadeAnterior).toFixed(2)), [mensalidadeTotal, mensalidadeAnterior]);
  // Com Pix real, o valor exibido é o calculado pelo servidor (o mesmo que vai para o Pix).
  const [orcamentoPlano, setOrcamentoPlano] = useState(null);
  useEffect(() => {
    if (!pixReal || !exigirPagamentoMudancaCadeiras || !token || !apiBase) {
      setOrcamentoPlano(null);
      return undefined;
    }
    let ativo = true;
    const t = setTimeout(() => {
      orcarCadeiras(apiBase, token, cadeirasPlano)
        .then((orc) => { if (ativo) setOrcamentoPlano(orc); })
        .catch(() => { if (ativo) setOrcamentoPlano(null); });
    }, 250);
    return () => { ativo = false; clearTimeout(t); };
  }, [pixReal, exigirPagamentoMudancaCadeiras, cadeirasPlano, token, apiBase]);

  const carregarPerfil = useCallback(async () => {
    if (!token || !apiBase) return;

    try {
      const res = await fetch(`${apiBase}/api/v1/usuarios/perfil-completo`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await safeReadJson(res, {});
        setUserId(data?.id || null);
        setNome(data?.nome || 'Usuario');
        setEmail(data?.email || '');
        setTelefone(data?.telefone || '');
        setFotoPerfil(data?.foto_perfil || '');

        if (perfilTipo === 'barbearia' && data?.nome_barbearia) {
          setNomeBarbearia(data.nome_barbearia);
        }
        if (perfilTipo === 'barbearia') {
          setHorarioFuncionamento(data?.horario_funcionamento || '');
        }

        if (perfilTipo === 'barbeiro') {
          setBarbeariaAtualNome(data?.barbearia_atual_nome || '');
          setBarbeariaAtualEndereco(data?.barbearia_atual_endereco || '');
          setSaidaPendente(data?.saida_pendente || null);
          setTempoExperiencia(data?.tempo_experiencia || '');
          setTempoSelecionado(data?.tempo_experiencia || '');
          setPerfilEmAnalise(data?.perfil_aprovado === false);
          setPerfilRecusado(data?.perfil_aprovado === false && data?.status_analise === 'RECUSADO');
          if (data?.presente_em_local && data?.barbearia_atual_id) {
            setBarberStatus('presente');
            setBarbeariaPresencaId(String(data.barbearia_atual_id));
          } else if (data?.online_regiao || data?.disponivel) {
            setBarberStatus('online');
          } else {
            setBarberStatus('offline');
          }
        } else {
          setBarbeariaAtualNome('');
          setBarbeariaAtualEndereco('');
        }
      }
    } catch (_e) {
      // manter estado atual
    }

    if (perfilTipo === 'barbeiro') {
      try {
        const resPortfolio = await fetch(`${apiBase}/api/v1/barbeiro/portfolio`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (resPortfolio.ok) {
          const lista = await safeReadJson(resPortfolio, []);
          setPortfolioFotos(Array.isArray(lista) ? lista : []);
        }
      } catch (_e) {
        setPortfolioFotos([]);
      }

      try {
        const resBarbearias = await fetch(`${apiBase}/api/v1/barbearias/todas-aprovadas`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (resBarbearias.ok) {
          const data = await safeReadJson(resBarbearias, {});
          const lista = Array.isArray(data?.barbearias) ? data.barbearias : [];
          setBarbeariasDisponiveis(lista);
        }
      } catch (_e) {
        setBarbeariasDisponiveis([]);
      }
    }

    if (perfilTipo === 'barbearia') {
      try {
        const barbeariaRes = await fetch(`${apiBase}/api/v1/barbearia/minha`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (barbeariaRes.ok) {
          const barbearia = await safeReadJson(barbeariaRes, {});
          const id = Number(barbearia?.id || 0);
          if (id) {
            setBarbeariaId(id);
            if (barbearia?.nome) setNomeBarbearia(String(barbearia.nome));
            setEnderecoBarbearia(String(barbearia?.endereco || ''));

            try {
              const condicoesRes = await fetch(`${apiBase}/api/v1/barbearia/${id}/condicoes-estrutura`, {
                headers: { Authorization: `Bearer ${token}` },
              });
              if (condicoesRes.ok) {
                setCondicoesEstrutura(await safeReadJson(condicoesRes, {}));
              }
            } catch (_e) {
              // manter estado atual
            }

            setLatitudeBarbearia(
              Number.isFinite(Number(barbearia?.latitude)) ? Number(barbearia.latitude) : null
            );
            setLongitudeBarbearia(
              Number.isFinite(Number(barbearia?.longitude)) ? Number(barbearia.longitude) : null
            );
            // A assinatura atual é a fonte. A tabela antiga só vale sem Pix real (ela é gravada
            // sem pagamento), e nunca pode preencher a tela enquanto o Pix ainda está carregando.
            const temAssinaturaNova = await carregarCadeirasAssinaturaNova();
            if (!temAssinaturaNova && pixRealRef.current === false) {
              const assinaturaRes = await fetch(`${apiBase}/api/v1/assinatura/barbearia/${id}`, {
                headers: { Authorization: `Bearer ${token}` },
              });
              if (assinaturaRes.ok) {
                const assinatura = await safeReadJson(assinaturaRes, {});
                const qtd = Number(assinatura?.quantidade_cadeiras || 1);
                setCadeirasPlano(Math.max(1, Math.min(50, qtd)));
                setCadeirasPlanoSalvas(Math.max(1, Math.min(50, qtd)));
              }
            }
            try {
              const resumoRes = await fetch(`${apiBase}/api/v1/cadeiras/resumo`, {
                headers: { Authorization: `Bearer ${token}` },
              });
              if (resumoRes.ok) setResumoCadeiras(await safeReadJson(resumoRes, null));
            } catch (_e) {
              // sem resumo, a linha de contagem não aparece
            }

            const limiteRes = await fetch(`${apiBase}/api/v1/assinaturas/verificar-limite-cadeiras`, {
              headers: { Authorization: `Bearer ${token}` },
            });
            if (limiteRes.ok) {
              const limiteData = await safeReadJson(limiteRes, {});
              setPerfilBarbeariaTeste(Boolean(limiteData?.perfil_teste));
            }

            // Nota de clientes e de freelancers nao se misturam: usa o resumo
            // por barbearia (com o token do dono, que libera as duas notas).
            try {
              const mediaRes = await fetch(`${apiBase}/api/v1/avaliacoes/barbearia/${id}/resumo`, {
                headers: { Authorization: `Bearer ${token}` },
              });
              if (mediaRes.ok) {
                const m = await safeReadJson(mediaRes, {});
                const total = Number(m?.total ?? 0);
                const media = Number(m?.media ?? 0);
                setMediaAvaliacao(total > 0 ? { media, total } : null);

                const totalFreelancer = Number(m?.total_freelancer ?? 0);
                const mediaFreelancer = Number(m?.media_freelancer ?? 0);
                setMediaAvaliacaoFreelancer(
                  m?.media_freelancer != null && totalFreelancer > 0
                    ? { media: mediaFreelancer, total: totalFreelancer }
                    : null
                );
              }
            } catch (_e) {
              setMediaAvaliacao(null);
              setMediaAvaliacaoFreelancer(null);
            }
          }
        }
      } catch (_e) {
        // ignora erro de assinatura
        setPerfilBarbeariaTeste(false);
      }

      try {
        const portRes = await fetch(`${apiBase}/api/v1/barbearia/portfolio`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (portRes.ok) {
          const lista = await safeReadJson(portRes, []);
          setPortfolioFotos(Array.isArray(lista) ? lista : []);
        }
      } catch (_e) {
        setPortfolioFotos([]);
      }
    }
  }, [apiBase, token, perfilTipo, carregarCadeirasAssinaturaNova]);

  useEffect(() => {
    // /config pode responder depois do carregamento do perfil.
    if (pixReal && perfilTipo === 'barbearia') carregarCadeirasAssinaturaNova();
    // Com o Mercado Pago ativo só existe Pix (o cartão daqui não cobrava de verdade).
    if (pixReal) setMetodoPagamentoPlano('pix');
  }, [pixReal, perfilTipo, carregarCadeirasAssinaturaNova]);

  useEffect(() => {
    let ativo = true;

    const carregarComSeguranca = async () => {
      try {
        await carregarPerfil();
      } catch (err) {
        console.error('[perfil-cliente] erro na inicializacao do perfil:', err);
        if (ativo) {
          onNotify('Nao foi possivel carregar seu perfil agora', 'error');
        }
      }
    };

    carregarComSeguranca();

    return () => {
      ativo = false;
    };
  }, [carregarPerfil, onNotify]);

  useEffect(() => {
    let ativo = true;

    const gerarPreviewPix = async () => {
      if (!pixPlano?.pix_copia_cola) {
        setPixPlanoQrFallback('');
        setPixPlanoImagemInvalida(false);
        return;
      }

      setPixPlanoImagemInvalida(false);

      try {
        const dataUrl = await gerarQrDataUrl(pixPlano.pix_copia_cola);
        if (ativo) setPixPlanoQrFallback(dataUrl);
      } catch (_err) {
        if (ativo) setPixPlanoQrFallback('');
      }
    };

    gerarPreviewPix();

    return () => {
      ativo = false;
    };
  }, [pixPlano]);

  useEffect(() => {
    let revoked = false;

    const gerarPreview = async () => {
      if (!avatarSourceFile) {
        if (avatarDraftPreview) {
          URL.revokeObjectURL(avatarDraftPreview);
        }
        setAvatarDraftPreview('');
        return;
      }

      try {
        const arquivoCrop = await cropSquareImage(avatarSourceFile, {
          zoom: avatarZoom,
          panX: avatarPanX,
          panY: avatarPanY,
          outSize: 720,
        });
        const previewUrl = URL.createObjectURL(arquivoCrop);

        if (revoked) {
          URL.revokeObjectURL(previewUrl);
          return;
        }

        if (avatarDraftPreview) {
          URL.revokeObjectURL(avatarDraftPreview);
        }
        setAvatarDraftPreview(previewUrl);
      } catch (_e) {
        onNotify?.('Nao foi possivel gerar preview da foto', 'error');
      }
    };

    gerarPreview();

    return () => {
      revoked = true;
    };
  }, [avatarSourceFile, avatarZoom, avatarPanX, avatarPanY]);

  const uploadImagem = async (file, pasta) => {
    const comprimido = await compressImage(file);
    const formData = new FormData();
    formData.append('file', comprimido);

    const res = await fetch(`${apiBase}/api/v1/upload/imagem?pasta=${encodeURIComponent(pasta)}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: formData,
    });

    if (!res.ok) throw new Error('Falha no upload');
    const data = await res.json();
    const mediaPath = String(data?.path || data?.url || '').trim();
    if (!mediaPath) throw new Error('Upload sem URL');
    return mediaPath;
  };

  const handleFotoPerfil = async (event) => {
    const file = event.target.files?.[0];
    if (!file || !token || !apiBase) return;

    setAvatarSourceFile(file);
    setAvatarZoom(1);
    setAvatarPanX(0);
    setAvatarPanY(0);
    setAvatarEditorOpen(true);
    onNotify?.('Ajuste a foto no editor e clique em Aplicar foto.', 'info');
    event.target.value = '';
  };

  const cancelarDraftAvatar = () => {
    if (avatarDraftPreview) {
      URL.revokeObjectURL(avatarDraftPreview);
    }
    setAvatarSourceFile(null);
    setAvatarDraftPreview('');
    setAvatarZoom(1);
    setAvatarPanX(0);
    setAvatarPanY(0);
    setAvatarEditorOpen(false);
    setAvatarDragging(false);
    avatarDragRef.current.active = false;
    avatarPointersRef.current.clear();
    avatarPinchRef.current = { active: false, startDistance: 0, startZoom: 1 };
  };

  const clampPan = (value) => Math.max(-1, Math.min(1, Number(value || 0)));
  const clampZoom = (value) => Math.max(1, Math.min(2.5, Number(value || 1)));
  const distanciaEntrePontos = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  const iniciarArrasteAvatar = (event) => {
    if (!avatarSourceFile) return;

    avatarPointersRef.current.set(event.pointerId, { x: event.clientX, y: event.clientY });

    if (avatarPointersRef.current.size >= 2) {
      const [p1, p2] = Array.from(avatarPointersRef.current.values());
      avatarPinchRef.current = {
        active: true,
        startDistance: distanciaEntrePontos(p1, p2),
        startZoom: avatarZoom,
      };
      avatarDragRef.current.active = false;
      setAvatarDragging(false);
      event.currentTarget.setPointerCapture?.(event.pointerId);
      return;
    }

    avatarDragRef.current = {
      active: true,
      startX: event.clientX,
      startY: event.clientY,
      startPanX: avatarPanX,
      startPanY: avatarPanY,
    };
    setAvatarDragging(true);
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const moverArrasteAvatar = (event) => {
    if (avatarPointersRef.current.has(event.pointerId)) {
      avatarPointersRef.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    }

    if (avatarPointersRef.current.size >= 2) {
      const [p1, p2] = Array.from(avatarPointersRef.current.values());
      const currentDistance = distanciaEntrePontos(p1, p2);
      const baseDistance = avatarPinchRef.current.startDistance || currentDistance;
      const factor = baseDistance > 0 ? currentDistance / baseDistance : 1;
      setAvatarZoom(clampZoom(avatarPinchRef.current.startZoom * factor));
      return;
    }

    if (!avatarDragRef.current.active) return;

    const bounds = event.currentTarget.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;

    const deltaX = (event.clientX - avatarDragRef.current.startX) / bounds.width;
    const deltaY = (event.clientY - avatarDragRef.current.startY) / bounds.height;

    setAvatarPanX(clampPan(avatarDragRef.current.startPanX + (deltaX * 2)));
    setAvatarPanY(clampPan(avatarDragRef.current.startPanY + (deltaY * 2)));
  };

  const finalizarArrasteAvatar = (event) => {
    event.currentTarget.releasePointerCapture?.(event.pointerId);

    avatarPointersRef.current.delete(event.pointerId);

    if (avatarPointersRef.current.size < 2) {
      avatarPinchRef.current.active = false;
    }

    if (!avatarDragRef.current.active) return;

    avatarDragRef.current.active = false;
    setAvatarDragging(false);
  };

  const aplicarDraftAvatar = async () => {
    if (!avatarSourceFile || !token || !apiBase) return;

    try {
      setUploading(true);
      const avatarCortado = await cropSquareImage(avatarSourceFile, {
        zoom: avatarZoom,
        panX: avatarPanX,
        panY: avatarPanY,
        outSize: 720,
      });
      const url = await uploadImagem(avatarCortado, 'perfil');

      const res = await fetch(`${apiBase}/api/v1/usuarios/foto-perfil`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ url }),
      });

      if (!res.ok) throw new Error('Falha ao atualizar foto');

      const payload = await safeReadJson(res, {});
      const persistedUrl = String(payload?.foto_perfil || payload?.path || payload?.url || url || '').trim();
      setFotoPerfil(persistedUrl);
      setFotoPerfilFalhou(false);
      cancelarDraftAvatar();
      onNotify?.('Foto de perfil atualizada', 'success');
    } catch (_e) {
      onNotify?.('Nao foi possivel atualizar a foto', 'error');
    } finally {
      setUploading(false);
    }
  };

  const handlePortfolio = async (event) => {
    const files = Array.from(event.target.files || []).slice(0, 8);
    if (files.length === 0 || !token || !apiBase || perfilTipo !== 'barbeiro') return;

    try {
      setUploading(true);
      for (const file of files) {
        const url = await uploadImagem(file, 'portfolio');
        const res = await fetch(`${apiBase}/api/v1/barbeiro/portfolio`, {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            url_imagem: url,
            tipo_servico: 'corte',
            descricao: 'Trabalho do barbeiro',
          }),
        });

        if (res.ok) {
          const novaFoto = await res.json();
          setPortfolioFotos((prev) => [novaFoto, ...prev]);
        }
      }

      onNotify?.('Fotos do portfolio adicionadas', 'success');
    } catch (_e) {
      onNotify?.('Erro ao enviar fotos do portfolio', 'error');
    } finally {
      setUploading(false);
      event.target.value = '';
    }
  };

  const removerPortfolio = async (fotoId) => {
    if (!fotoId || !token || !apiBase) return;

    try {
      const res = await fetch(`${apiBase}/api/v1/barbeiro/portfolio/${fotoId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Falha ao remover foto');

      setPortfolioFotos((prev) => prev.filter((item) => item.id !== fotoId));
      onNotify?.('Foto removida do portfolio', 'success');
    } catch (_e) {
      onNotify?.('Nao foi possivel remover a foto', 'error');
    }
  };

  const marcarFalhaPortfolio = useCallback((fotoId) => {
    if (!fotoId) return;
    setPortfolioFalhas((prev) => (prev[fotoId] ? prev : { ...prev, [fotoId]: true }));
  }, []);

  // ---- Portfólio da barbearia (só o dono; reaproveita a tabela de fotos) ----
  const adicionarFotosBarbearia = async (event) => {
    const files = Array.from(event.target.files || []).slice(0, 8);
    event.target.value = '';
    if (files.length === 0 || !token || !apiBase || perfilTipo !== 'barbearia') return;

    try {
      setUploading(true);
      for (const file of files) {
        const url = await uploadImagem(file, 'portfolio');
        const res = await fetch(`${apiBase}/api/v1/barbearia/portfolio`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({ url_imagem: url }),
        });
        if (res.ok) {
          const novaFoto = await res.json();
          setPortfolioFotos((prev) => [novaFoto, ...prev]);
        }
      }
      onNotify?.('Fotos adicionadas ao portfólio', 'success');
    } catch (_e) {
      onNotify?.('Erro ao enviar as fotos', 'error');
    } finally {
      setUploading(false);
    }
  };

  const pedirSubstituicaoFotoBarbearia = (fotoId) => {
    fotoParaSubstituirRef.current = fotoId;
    substituirFotoInputRef.current?.click();
  };

  const substituirFotoBarbearia = async (event) => {
    const file = (event.target.files || [])[0];
    event.target.value = '';
    const fotoId = fotoParaSubstituirRef.current;
    fotoParaSubstituirRef.current = null;
    if (!file || !fotoId || !token || !apiBase || perfilTipo !== 'barbearia') return;

    try {
      setUploading(true);
      const url = await uploadImagem(file, 'portfolio');
      const res = await fetch(`${apiBase}/api/v1/barbearia/portfolio/${fotoId}`, {
        method: 'PUT',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ url_imagem: url }),
      });
      if (!res.ok) throw new Error('falha');
      const atualizada = await res.json();
      setPortfolioFotos((prev) => prev.map((item) => (item.id === fotoId ? atualizada : item)));
      setPortfolioFalhas((prev) => {
        if (!prev[fotoId]) return prev;
        const proximo = { ...prev };
        delete proximo[fotoId];
        return proximo;
      });
      onNotify?.('Foto substituída', 'success');
    } catch (_e) {
      onNotify?.('Não foi possível substituir a foto', 'error');
    } finally {
      setUploading(false);
    }
  };

  const excluirFotoBarbearia = async (fotoId) => {
    if (!fotoId || !token || !apiBase || perfilTipo !== 'barbearia') return;
    try {
      const res = await fetch(`${apiBase}/api/v1/barbearia/portfolio/${fotoId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('falha');
      setPortfolioFotos((prev) => prev.filter((item) => item.id !== fotoId));
      onNotify?.('Foto excluída', 'success');
    } catch (_e) {
      onNotify?.('Não foi possível excluir a foto', 'error');
    }
  };

  const definirCondicaoEstrutura = async (chave, valor) => {
    if (!token || !apiBase || perfilTipo !== 'barbearia') return;
    const anterior = condicoesEstrutura[chave];
    setCondicoesEstrutura((prev) => ({ ...prev, [chave]: valor }));
    setSalvandoCondicaoEstrutura(chave);
    try {
      const res = await fetch(`${apiBase}/api/v1/barbearia/condicoes-estrutura`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ [chave]: valor }),
      });
      if (!res.ok) throw new Error('falha');
    } catch (_e) {
      setCondicoesEstrutura((prev) => ({ ...prev, [chave]: anterior }));
      onNotify?.('Não foi possível salvar', 'error');
    } finally {
      setSalvandoCondicaoEstrutura(null);
    }
  };

  // Textos livres da estrutura: editados no estado e salvos ao sair do campo.
  const salvarTextoEstrutura = async (chave) => {
    if (!token || !apiBase || perfilTipo !== 'barbearia') return;
    setSalvandoCondicaoEstrutura(chave);
    try {
      const res = await fetch(`${apiBase}/api/v1/barbearia/condicoes-estrutura`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ [chave]: condicoesEstrutura[chave] || '' }),
      });
      const data = await safeReadJson(res, {});
      if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : 'Não foi possível salvar');
      setCondicoesEstrutura((prev) => ({ ...prev, [chave]: data?.[chave] ?? null, atualizado_em: data?.atualizado_em }));
    } catch (e) {
      onNotify?.(e?.message || 'Não foi possível salvar', 'error');
    } finally {
      setSalvandoCondicaoEstrutura(null);
    }
  };

  const salvarTempoExperiencia = async () => {
    if (!token || !apiBase || perfilTipo !== 'barbeiro') return;
    setSalvandoTempo(true);
    try {
      const res = await fetch(`${apiBase}/api/v1/usuarios/me`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ tempo_experiencia: tempoSelecionado }),
      });
      const data = await safeReadJson(res, {});
      if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : 'Não foi possível salvar');
      setTempoExperiencia(data?.tempo_experiencia || '');
      setTempoSelecionado(data?.tempo_experiencia || '');
      onNotify?.('Tempo de experiência atualizado', 'success');
    } catch (e) {
      onNotify?.(e?.message || 'Não foi possível salvar', 'error');
    } finally {
      setSalvandoTempo(false);
    }
  };

  const statusAtualTexto = useMemo(() => {
    if (barberStatus === 'presente') {
      const base = barbeariaAtualNome
        ? `Presente na ${barbeariaAtualNome}`
        : 'Presente na barbearia selecionada';
      if (saidaPendente) {
        const destino = saidaPendente === 'offline' ? 'offline' : 'disponível na região';
        return `${base} — saindo para ${destino} após ${atendimentosPendentes} atendimento(s)`;
      }
      return base;
    }

    if (barberStatus === 'online') return 'Disponível na região';
    return 'Offline';
  }, [barberStatus, barbeariaAtualNome, saidaPendente, atendimentosPendentes]);

  const selecionarBarbeariaPresenca = useCallback((value) => {
    const proximaBarbeariaId = String(value || '');
    setBarbeariaPresencaId(proximaBarbeariaId);

    if (proximaBarbeariaId) {
      atualizarStatusBarbeiro('presente', proximaBarbeariaId);
      return;
    }

    if (barberStatus === 'presente') {
      setBarberStatus('online');
      setBarbeariaAtualNome('');
      setBarbeariaAtualEndereco('');
    }
  }, [barberStatus]);

  const atualizarStatusBarbeiro = async (statusDesejado, barbeariaIdForcada = null) => {
    if (perfilTipo !== 'barbeiro' || !token || !apiBase || !userId) return;

    try {
      setSaving(true);
      const payload = { status: statusDesejado };

      if (statusDesejado === 'presente') {
        const selecionada = Number(barbeariaIdForcada || barbeariaPresencaId || 0);
        if (!selecionada) {
          onNotify?.('Selecione uma barbearia para marcar como presente', 'info');
          return;
        }
        payload.barbearia_id = selecionada;
      }

      const res = await fetch(`${apiBase}/api/v1/freelancer/${userId}/alterar-status`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || 'Nao foi possivel atualizar status');
      }

      // Etapa 7: pediu para sair mas ainda tem atendimentos -> continua PRESENTE
      const saidaRegistrada = Boolean(data?.saida_pendente) && data?.status_atual === 'presente';
      const statusEfetivo = saidaRegistrada ? 'presente' : statusDesejado;
      setSaidaPendente(data?.saida_pendente || null);
      setAtendimentosPendentes(Number(data?.atendimentos_pendentes || 0));

      setBarberStatus(statusEfetivo);
      if (statusEfetivo === 'presente') {
        const nomePresenca = String(data?.barbearia_atual_nome || '').trim();
        if (data?.barbearia_atual_id) {
          setBarbeariaPresencaId(String(data.barbearia_atual_id));
        }
        if (nomePresenca) {
          setBarbeariaAtualNome(nomePresenca);
        }
      } else {
        setBarbeariaPresencaId('');
        setBarbeariaAtualNome('');
        setBarbeariaAtualEndereco('');
      }

      if (typeof onStatusAtualizado === 'function') {
        onStatusAtualizado({
          status_atual: statusEfetivo,
          presente_em_local: statusEfetivo === 'presente',
          online_regiao: statusEfetivo === 'online',
          disponivel: statusEfetivo !== 'offline',
          saida_pendente: data?.saida_pendente || null,
          barbearia_atual_id: data?.barbearia_atual_id || (statusEfetivo === 'presente' ? Number(barbeariaIdForcada || barbeariaPresencaId || 0) : null),
          barbearia_atual_nome: data?.barbearia_atual_nome || (statusEfetivo === 'presente' ? barbeariaAtualNome : null),
        });
      }

      if (saidaRegistrada) {
        onNotify?.(data?.message || `Você tem ${data?.atendimentos_pendentes} atendimento(s) pendente(s). O status muda sozinho ao terminar.`, 'info');
      } else {
        onNotify?.(`Status atualizado para ${statusEfetivo.toUpperCase()}`, 'success');
      }
      await carregarPerfil();
    } catch (e) {
      onNotify?.(e?.message || 'Erro ao atualizar status', 'error');
    } finally {
      setSaving(false);
    }
  };

  const salvar = async () => {
    if (!token || !apiBase) return;

    try {
      setSaving(true);

      const perfilRes = await fetch(`${apiBase}/api/v1/usuarios/me`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          nome: String(nome || '').trim(),
          email: String(email || '').trim(),
          telefone: String(telefone || '').trim(),
          ...(perfilTipo === 'barbearia'
            ? {
                nome_barbearia: String(nomeBarbearia || '').trim(),
                horario_funcionamento: String(horarioFuncionamento || '').trim(),
              }
            : {}),
        }),
      });

      if (!perfilRes.ok) {
        const errData = await perfilRes.json().catch(() => ({}));
        throw new Error(errData?.detail || 'Falha ao salvar perfil');
      }

      if (perfilTipo === 'barbearia' && String(enderecoBarbearia || '').trim()) {
        const enderecoRes = await fetch(`${apiBase}/api/v1/barbearia/minha/configurar-endereco`, {
          method: 'PATCH',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ endereco_texto: String(enderecoBarbearia || '').trim() }),
        });

        if (!enderecoRes.ok) {
          const errEndereco = await enderecoRes.json().catch(() => ({}));
          throw new Error(errEndereco?.detail || 'Falha ao salvar endereco da barbearia');
        }

        const enderecoPayload = await safeReadJson(enderecoRes, {});
        setEnderecoBarbearia(String(enderecoPayload?.endereco || enderecoBarbearia || '').trim());
        setLatitudeBarbearia(
          Number.isFinite(Number(enderecoPayload?.latitude)) ? Number(enderecoPayload.latitude) : latitudeBarbearia
        );
        setLongitudeBarbearia(
          Number.isFinite(Number(enderecoPayload?.longitude)) ? Number(enderecoPayload.longitude) : longitudeBarbearia
        );
      }

      if (perfilTipo === 'barbearia' && barbeariaId) {
        if (pixReal && !perfilBarbeariaTeste) {
          if (cadeirasPlano > cadeirasPlanoSalvas) {
            // Só gera a cobrança das cadeiras novas; elas entram quando o Pix for aprovado.
            const nova = await criarPixAssinaturaCadeiras(apiBase, token, cadeirasPlano);
            setCobrancaPlano({ ...nova, cadeirasAlvo: cadeirasPlano });
          } else if (cadeirasPlano < cadeirasPlanoSalvas) {
            const reduzirRes = await fetch(`${apiBase}/api/v1/assinaturas/criar`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
              body: JSON.stringify({ cadeiras_ativas: cadeirasPlano, metodo_pagamento: 'pix' }),
            });
            const reduzirData = await reduzirRes.json().catch(() => ({}));
            if (!reduzirRes.ok) {
              throw new Error(reduzirData?.detail || 'Falha ao reduzir cadeiras');
            }
            setCadeirasPlanoSalvas(cadeirasPlano);
          }
        } else if (perfilBarbeariaTeste) {
          const criarRes = await fetch(`${apiBase}/api/v1/assinaturas/teste/definir-cadeiras`, {
            method: 'POST',
            headers: {
              Authorization: `Bearer ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              cadeiras_ativas: cadeirasPlano,
              metodo_pagamento: 'pix',
            }),
          });

          const criarData = await criarRes.json().catch(() => ({}));
          if (!criarRes.ok) {
            throw new Error(criarData?.detail || 'Falha ao atualizar cadeiras no perfil de teste');
          }

          setPixPlano(null);
          setCadeirasPlanoSalvas(cadeirasPlano);
        } else if (exigirPagamentoMudancaCadeiras) {
          const metodoPlano = metodoPagamentoPlano === 'cartao' ? tipoCartaoPlano : 'pix';

          const criarRes = await fetch(`${apiBase}/api/v1/assinaturas/criar`, {
            method: 'POST',
            headers: {
              Authorization: `Bearer ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              cadeiras_ativas: cadeirasPlano,
              metodo_pagamento: metodoPlano,
            }),
          });

          const criarData = await criarRes.json().catch(() => ({}));
          if (!criarRes.ok) {
            throw new Error(criarData?.detail || 'Falha ao preparar cobranca das cadeiras');
          }

          if (metodoPagamentoPlano === 'cartao') {
            const errosCartao = validarCartaoBasico({
              numero: cartaoPlano.numero_cartao,
              titular: cartaoPlano.titular,
              validade: cartaoPlano.validade,
              cvv: cartaoPlano.cvv,
            });
            if (Object.keys(errosCartao).length > 0) {
              throw new Error('Preencha todos os dados do cartao corretamente');
            }

            const pagamentoCartaoRes = await fetch(`${apiBase}/api/v1/assinaturas/pagar-mensalidade`, {
              method: 'POST',
              headers: {
                Authorization: `Bearer ${token}`,
                'Content-Type': 'application/json',
              },
              body: JSON.stringify({
                metodo_pagamento: tipoCartaoPlano,
                numero_cartao: cartaoPlano.numero_cartao,
                titular: cartaoPlano.titular,
                validade: cartaoPlano.validade,
                cvv: cartaoPlano.cvv,
              }),
            });

            const pagamentoCartaoData = await pagamentoCartaoRes.json().catch(() => ({}));
            if (!pagamentoCartaoRes.ok) {
              throw new Error(pagamentoCartaoData?.detail || 'Falha ao processar pagamento com cartao');
            }

            setPixPlano(null);
            setCartaoPlano({ numero_cartao: '', titular: '', validade: '', cvv: '' });
            setCadeirasPlanoSalvas(cadeirasPlano);
          } else {
            const pixRes = await fetch(`${apiBase}/api/v1/assinaturas/pagar-mensalidade/pix`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}` },
            });

            const pixRaw = await pixRes.json().catch(() => ({}));
            if (!pixRes.ok) {
              throw new Error(pixRaw?.detail || 'Falha ao gerar PIX para novas cadeiras');
            }

            const pixFinal = montarPixFinalPerfil(pixRaw);
            if (!pixFinal.qrcode_base64 && !pixFinal.pix_copia_cola) {
              throw new Error('PIX gerado sem QR Code e sem codigo copia e cola');
            }
            setPixPlano(pixFinal);
          }
        } else {
          const assinaturaRes = await fetch(
            `${apiBase}/api/v1/assinatura/ativar?barbearia_id=${barbeariaId}&quantidade_cadeiras=${cadeirasPlano}`,
            {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}` },
            }
          );

          if (!assinaturaRes.ok) {
            const errData = await assinaturaRes.json().catch(() => ({}));
            throw new Error(errData?.detail || 'Falha ao atualizar mensalidade por cadeiras');
          }
          setCadeirasPlanoSalvas(cadeirasPlano);
        }
      }

      await carregarPerfil();

      const payload = { nome, email, telefone, fotoPerfil, cadeirasPlano, mensalidadeTotal, userType: perfilTipo };
      if (typeof aoSalvar === 'function') aoSalvar(payload);
      const gerouPixPlano = exigirPagamentoMudancaCadeiras && (pixReal || metodoPagamentoPlano === 'pix');
      if (!gerouPixPlano) {
        setSaveSuccess(true);
        if (saveSuccessTimeoutRef.current) {
          clearTimeout(saveSuccessTimeoutRef.current);
        }
        saveSuccessTimeoutRef.current = setTimeout(() => {
          setSaveSuccess(false);
        }, 1800);
        // Barbearia: volta para o perfil limpo depois de salvar.
        if (perfilTipo === 'barbearia') setEditMode(false);
      }
      onNotify?.(
        perfilBarbeariaTeste
          ? 'Perfil de teste atualizado. Você pode alterar cadeiras livremente.'
          : (gerouPixPlano
            ? 'Perfil salvo e PIX gerado para liberar as novas cadeiras'
            : 'Perfil salvo com sucesso'),
        'success'
      );
    } catch (e) {
      onNotify?.(e?.message || 'Nao foi possivel salvar o perfil', 'error');
    } finally {
      setSaving(false);
    }
  };

  const confirmarPagamentoPixPlano = async () => {
    if (!token || !apiBase) return;

    try {
      setSaving(true);
      const res = await fetch(`${apiBase}/api/v1/assinaturas/pagar-mensalidade`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          metodo_pagamento: 'pix',
          confirmar_pix: true,
        }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || 'Falha ao confirmar pagamento PIX');
      }

      setPixPlano(null);
      setCadeirasPlanoSalvas(cadeirasPlano);
      setSaveSuccess(true);
      if (saveSuccessTimeoutRef.current) {
        clearTimeout(saveSuccessTimeoutRef.current);
      }
      saveSuccessTimeoutRef.current = setTimeout(() => {
        setSaveSuccess(false);
      }, 1800);
      if (perfilTipo === 'barbearia') setEditMode(false);
      onNotify?.(data?.message || 'Pagamento PIX confirmado com sucesso', 'success');
    } catch (e) {
      onNotify?.(e?.message || 'Nao foi possivel confirmar o PIX', 'error');
    } finally {
      setSaving(false);
    }
  };

  const copiarPixPlano = async () => {
    if (!pixPlano?.pix_copia_cola) return;
    await navigator.clipboard.writeText(pixPlano.pix_copia_cola);
    setCopiouPixPlano(true);
    window.setTimeout(() => setCopiouPixPlano(false), 1500);
    onNotify?.('Codigo PIX copiado', 'success');
  };

  const pixPlanoQrSrc = getPixQrSrcPerfil(pixPlano?.qrcode_base64);



  const buscarCepBarbearia = async () => {
    if (!token || !apiBase || perfilTipo !== 'barbearia') return;

    const cepLimpo = String(cepBarbearia || '').replace(/\D/g, '');
    if (cepLimpo.length !== 8) {
      setEnderecoBarbearia('');
      onNotify?.('CEP deve ter 8 dígitos', 'error');
      return;
    }

    try {
      setLoadingCepBarbearia(true);
      const viaCepRes = await fetch(`https://viacep.com.br/ws/${cepLimpo}/json/`);
      const viaCepData = await viaCepRes.json();
      if (!viaCepRes.ok || viaCepData.erro) {
        throw new Error('CEP não encontrado');
      }

      const logradouro = String(viaCepData.logradouro || '').trim();
      const bairro = String(viaCepData.bairro || '').trim();
      const localidade = String(viaCepData.localidade || '').trim();
      const uf = String(viaCepData.uf || '').trim();
      if (!logradouro || !localidade || !uf) {
        throw new Error('CEP não encontrado');
      }

      const numeroLimpo = String(numeroBarbearia || '').trim();
      const logradouroComNumero = numeroLimpo ? `${logradouro}, ${numeroLimpo}` : logradouro;
      const enderecoCompleto = `${logradouroComNumero}${bairro ? `, ${bairro}` : ''}, ${localidade}/${uf}`;
      const cepFormatado = String(viaCepData.cep || cepLimpo).replace(/^(\d{5})(\d{3})$/, '$1-$2');

      const res = await fetch(`${apiBase}/api/v1/barbearia/minha/configurar-endereco`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ cep_texto: cepFormatado, numero: numeroLimpo || undefined }),
      });

      const data = await safeReadJson(res, {});
      if (!res.ok) {
        throw new Error(data?.detail || 'Falha ao atualizar endereco pelo CEP');
      }

      setCepBarbearia(cepFormatado);
      setEnderecoBarbearia(String(data?.endereco || enderecoCompleto).trim());

      const coordenadas = Array.isArray(data?.coordenadas) ? data.coordenadas : [];
      const latitude = Number.isFinite(Number(data?.latitude ?? coordenadas[0]))
        ? Number(data?.latitude ?? coordenadas[0])
        : null;
      const longitude = Number.isFinite(Number(data?.longitude ?? coordenadas[1]))
        ? Number(data?.longitude ?? coordenadas[1])
        : null;

      setLatitudeBarbearia(latitude);
      setLongitudeBarbearia(longitude);

      onNotify?.('Endereço atualizado a partir do CEP', 'success');
    } catch (err) {
      setEnderecoBarbearia('');
      setLatitudeBarbearia(null);
      setLongitudeBarbearia(null);
      onNotify?.(err?.message || 'Não foi possível buscar o CEP', 'error');
    } finally {
      setLoadingCepBarbearia(false);
    }
  };


  return (
    <ScreenWrapper>
      {mostrarCabecalho && (
        // Freelancer ja tem sino de notificacoes funcional e botao Sair no
        // cabecalho principal do painel (PainelBarberMovePremium) - aqui so
        // duplicaria os dois, um deles nem funcional.
        <Header
          title={meta.titulo}
          mostrarSino={perfilTipo !== 'barbeiro'}
          actionButton={perfilTipo === 'barbeiro' ? undefined : { icon: <LogOut size={14} />, label: 'Sair', onClick: onLogout }}
        />
      )}

      {perfilTipo === 'barbearia' && (
        <div className="flex items-center justify-between px-1 pb-1">
          {editMode ? (
            <>
              <BotaoVoltar onClick={() => setEditMode(false)} />
              <span className="text-sm font-bold text-zinc-300">Editar perfil</span>
              <span className="w-9" />
            </>
          ) : (
            <>
              <span />
              <button
                type="button"
                onClick={() => setEditMode(true)}
                className="text-xs font-bold text-orange-400 hover:text-orange-300"
              >
                Editar perfil
              </button>
            </>
          )}
        </div>
      )}

      <AppCard className="large">
        <div className={styles.profileHeader}>
          <div className={styles.profileAvatar}>
            {avatarDraftPreview ? (
              <img src={avatarDraftPreview} alt="Preview da foto" className={styles.avatarPhoto} />
            ) : fotoPerfilResolvida && !fotoPerfilFalhou ? (
              <img
                src={fotoPerfilResolvida}
                alt="Foto de perfil"
                className={styles.avatarPhoto}
                onError={() => setFotoPerfilFalhou(true)}
              />
            ) : (
              <div className={styles.avatarInner}>{initial}</div>
            )}
          </div>
          <div className={styles.profileInfo}>
            <h2 className="card-title text-ui-lg tracking-wide">
              {perfilTipo === 'barbearia' ? (nomeBarbearia || nome || 'Barbearia') : (nome || 'Usuario')}
            </h2>
            <div>
              <span className={styles.badge}>{meta.badge}</span>
            </div>
            {perfilTipo === 'barbeiro' && tempoExperiencia && (
              <p className="text-xs text-zinc-400 mt-1">{tempoExperiencia} de experiência</p>
            )}
            {perfilTipo === 'barbeiro' && perfilRecusado && (
              <p className="text-xs font-bold text-red-400 mt-1">
                🔴 Cadastro não aprovado neste momento. Atualize seu perfil e fotos e peça uma nova análise no Início.
              </p>
            )}
            {perfilTipo === 'barbeiro' && perfilEmAnalise && !perfilRecusado && (
              <p className="text-xs font-bold text-orange-400 mt-1">
                🟠 Cadastro em análise. Você aparece para clientes e barbearias depois da aprovação do ADM.
              </p>
            )}
            {perfilTipo === 'barbearia' && !editMode && (
              <p className="text-xs text-zinc-400 mt-1">
                {mediaAvaliacao
                  ? `⭐ Avaliação de clientes: ${mediaAvaliacao.media.toFixed(1)} · ${mediaAvaliacao.total} avaliação${mediaAvaliacao.total === 1 ? '' : 'es'}`
                  : 'Sem avaliações de clientes ainda'}
              </p>
            )}
            {perfilTipo === 'barbearia' && !editMode && mediaAvaliacaoFreelancer && (
              <p className="text-xs text-zinc-400 mt-1">
                ⭐ Avaliação de freelancers: {mediaAvaliacaoFreelancer.media.toFixed(1)} · {mediaAvaliacaoFreelancer.total} avaliação{mediaAvaliacaoFreelancer.total === 1 ? '' : 'es'}
              </p>
            )}
            {perfilTipo === 'barbearia' && !editMode && formatarEndereco(enderecoBarbearia) && (
              <p className="text-xs text-zinc-400 mt-1">📍 {formatarEndereco(enderecoBarbearia)}</p>
            )}
            {perfilTipo === 'barbearia' && !editMode && String(horarioFuncionamento || '').trim() && (
              <p className="text-xs text-zinc-400 mt-1">🕒 {String(horarioFuncionamento).trim()}</p>
            )}
            {permitirEdicaoFoto && (perfilTipo !== 'barbearia' || editMode) && (
              <label className={styles.fileBtn}>
                <Camera size={14} />
                {uploading ? 'Enviando...' : 'Trocar foto'}
                <input type="file" accept="image/*" onChange={handleFotoPerfil} className={styles.hiddenInput} disabled={uploading} />
              </label>
            )}
            {permitirEdicaoFoto && avatarSourceFile && (perfilTipo !== 'barbearia' || editMode) && (
              <button
                type="button"
                className={styles.fileBtn}
                onClick={() => setAvatarEditorOpen(true)}
                disabled={uploading}
              >
                Abrir editor de recorte
              </button>
            )}
          </div>
        </div>
      </AppCard>

      {!editMode && (
        <button
          type="button"
          onClick={() => setChatSuporteAberto(true)}
          data-testid="abrir-chat-suporte"
          className="flex w-full items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900/70 px-4 py-3 text-left hover:border-orange-500/60"
        >
          <MessageCircle size={20} className="flex-shrink-0 text-orange-400" />
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-black text-white">Falar com o ADM</span>
            <span className="block text-xs text-zinc-400">
              {suporteNaoLidas > 0 ? 'Você tem resposta nova do ADM' : 'Tire dúvidas ou envie uma mensagem'}
            </span>
          </span>
          {suporteNaoLidas > 0 && (
            <span data-testid="badge-suporte" className="rounded-full bg-orange-500 px-2 py-0.5 text-xs font-black text-white">
              {suporteNaoLidas}
            </span>
          )}
          <ChevronRight size={18} className="flex-shrink-0 text-zinc-500" />
        </button>
      )}
      {chatSuporteAberto && <ChatSuporte token={token} apiBase={apiBase} onFechar={fecharChatSuporte} />}
      {/* Termos de Uso e Política de Privacidade: só aparece com documento publicado. */}
      {!editMode && <DocumentosLegaisPerfil API_URL={apiBase} tipoUsuario={perfilTipo} />}

      {perfilTipo === 'barbeiro' && (
        <AppCard>
          <div className="space-y-3" data-testid="tempo-experiencia">
            <p className={styles.labelStrong}>Tempo de experiência</p>
            <p className="text-xs text-zinc-400">
              Atual: <span className="font-bold text-white">{tempoExperiencia || 'Não informado'}</span>
            </p>
            <div className="grid grid-cols-2 gap-2">
              {TEMPOS_EXPERIENCIA_PERFIL.map((opcao) => (
                <button
                  key={opcao}
                  type="button"
                  aria-pressed={tempoSelecionado === opcao}
                  onClick={() => setTempoSelecionado(opcao)}
                  className={`${styles.statusBtn} ${tempoSelecionado === opcao ? styles.statusBtnActive : ''}`}
                  disabled={salvandoTempo}
                >
                  {opcao}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={salvarTempoExperiencia}
              className={styles.saveBtn}
              disabled={salvandoTempo || !TEMPOS_EXPERIENCIA_PERFIL.includes(tempoSelecionado) || tempoSelecionado === tempoExperiencia}
            >
              {salvandoTempo ? 'Salvando...' : 'Salvar tempo de experiência'}
            </button>
          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbeiro' && (
        <AppCard>
          <div className="space-y-3">
            <p className={styles.labelStrong}>Disponibilidade para clientes</p>
            <div className={styles.statusGrid}>
              <button type="button" onClick={() => atualizarStatusBarbeiro('offline')} className={`${styles.statusBtn} ${barberStatus === 'offline' ? styles.statusBtnActive : ''}`} disabled={saving}>Offline</button>
              <button type="button" onClick={() => atualizarStatusBarbeiro('online')} className={`${styles.statusBtn} ${barberStatus === 'online' ? styles.statusBtnActive : ''}`} disabled={saving || Boolean(bloqueioPagamento)}>Ficar online</button>
              <button type="button" onClick={() => atualizarStatusBarbeiro('presente')} className={`${styles.statusBtn} ${barberStatus === 'presente' ? styles.statusBtnActive : ''}`} disabled={saving || Boolean(bloqueioPagamento)}>Presente</button>
            </div>
            {bloqueioPagamento && (
              <p style={{ color: '#fca5a5', fontSize: 12 }}>🔒 {bloqueioPagamento} Pague pela tela inicial; o ADM libera após confirmar.</p>
            )}

            <div>
              <label className={styles.label}>Barbearia para marcar presença</label>
              <select
                value={barbeariaPresencaId}
                onChange={(e) => selecionarBarbeariaPresenca(e.target.value)}
                className={styles.input + ' mt-2'}
                disabled={saving}
              >
                <option value="">Selecione a barbearia</option>
                {barbeariasDisponiveis.map((item) => (
                  <option key={item.id} value={item.id}>{item.nome}</option>
                ))}
              </select>
            </div>

            <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 text-xs text-zinc-300">
              <p className="font-bold text-orange-300 mb-1">STATUS ATUAL</p>
              <p className="text-sm font-bold text-white">{statusAtualTexto}</p>
            </div>
          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbeiro' && (
        <AppCard>
          <div className="space-y-3">
            <div className={styles.sectionHeader}>
              <p className={styles.labelStrong}>Portfolio de trabalhos</p>
              <label className={styles.fileBtn}>
                <Upload size={14} />
                {uploading ? 'Enviando...' : 'Adicionar fotos'}
                <input type="file" accept="image/*" multiple onChange={handlePortfolio} className={styles.hiddenInput} disabled={uploading} />
              </label>
            </div>

            {portfolioFotos.length === 0 ? (
              <p className={styles.emptyText}>Nenhuma foto no portfolio ainda.</p>
            ) : (
              <div className={styles.portfolioGrid}>
                {portfolioFotos.map((foto) => (
                  <div key={foto.id} className={styles.portfolioItem}>
                    {portfolioFalhas[foto.id] ? (
                      <div className={`${styles.portfolioImg} flex items-center justify-center bg-black/20 px-2 text-center text-xs text-zinc-400`}>
                        Imagem indisponivel
                      </div>
                    ) : (
                      <img
                        src={resolveMediaUrl(foto.url, apiBase)}
                        alt="Portfolio"
                        className={styles.portfolioImg}
                        onError={() => marcarFalhaPortfolio(foto.id)}
                      />
                    )}
                    <button type="button" className={styles.removeBtn} onClick={() => removerPortfolio(foto.id)} aria-label="Remover foto">
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbearia' && (
        <AppCard>
          <div className="space-y-3">
            <div className={styles.sectionHeader}>
              <p className={styles.labelStrong}>Portfólio</p>
              <label className={styles.fileBtn}>
                <Upload size={14} />
                {uploading ? 'Enviando...' : 'Adicionar foto'}
                <input type="file" accept="image/*" multiple onChange={adicionarFotosBarbearia} className={styles.hiddenInput} disabled={uploading} />
              </label>
            </div>

            <input
              ref={substituirFotoInputRef}
              type="file"
              accept="image/*"
              onChange={substituirFotoBarbearia}
              className={styles.hiddenInput}
            />

            {portfolioFotos.length === 0 ? (
              <p className={styles.emptyText}>Nenhuma foto no portfólio ainda. Adicione fotos da sua barbearia.</p>
            ) : (
              <div className={styles.portfolioGrid}>
                {portfolioFotos.map((foto) => (
                  <div
                    key={foto.id}
                    className={styles.portfolioItem}
                    onClick={() => setFotoMenuId((atual) => (atual === foto.id ? null : foto.id))}
                    role="button"
                    tabIndex={0}
                  >
                    {portfolioFalhas[foto.id] ? (
                      <div className={`${styles.portfolioImg} flex items-center justify-center bg-black/20 px-2 text-center text-xs text-zinc-400`}>
                        Imagem indisponivel
                      </div>
                    ) : (
                      <img
                        src={resolveMediaUrl(foto.url, apiBase)}
                        alt="Foto da barbearia"
                        className={styles.portfolioImg}
                        onError={() => marcarFalhaPortfolio(foto.id)}
                      />
                    )}
                    {fotoMenuId === foto.id && (
                      <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/70">
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setFotoMenuId(null); pedirSubstituicaoFotoBarbearia(foto.id); }}
                          className="rounded-lg bg-zinc-100 px-3 py-1 text-xs font-bold text-zinc-900"
                          disabled={uploading}
                        >
                          Substituir
                        </button>
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setFotoMenuId(null); excluirFotoBarbearia(foto.id); }}
                          className="rounded-lg bg-red-600 px-3 py-1 text-xs font-bold text-white"
                        >
                          Excluir
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
            <p className="text-[11px] text-zinc-500">Toque em uma foto para substituir ou excluir.</p>
          </div>
        </AppCard>
      )}

      {perfilTipo !== 'barbearia' && (
        <AppCard>
          <div className="grid gap-3">
            <div>
              <label className={styles.label}>Nome Completo</label>
              <input type="text" value={nome} onChange={(e) => setNome(e.target.value)} className={styles.input + ' mt-2'} />
            </div>

            {/* E-mail nao e mais exibido no perfil (continua existindo no cadastro/login). */}

            <div>
              <label className={styles.label}>Telefone / WhatsApp</label>
              <input type="text" value={telefone} onChange={(e) => setTelefone(e.target.value)} className={styles.input + ' mt-2'} />
            </div>
          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbearia' && editMode && (
        <AppCard>
          <div className="space-y-3">
            <p className={styles.labelStrong}>Plano da barbearia por cadeira</p>
            {resumoCadeiras && (
              <p className="text-xs text-zinc-400" data-testid="resumo-cadeiras-perfil">
                Hoje: {resumoCadeiras.pagas} pagas · {resumoCadeiras.cadastradas} cadastradas
              </p>
            )}

            <div className={styles.counterRow}>
              <div className={styles.counterTopRow}>
                <div>
                  <p className={styles.counterLabel}>Quantidade de cadeiras</p>
                  <p className={styles.counterValue}>{cadeirasPlano}</p>
                </div>
                <div className={styles.counterButtons}>
                  <button type="button" onClick={() => setCadeirasPlano((v) => Math.max(1, v - 1))} className={styles.counterBtn}>-</button>
                  <button type="button" onClick={() => setCadeirasPlano((v) => Math.min(50, v + 1))} className={styles.counterBtn}>+</button>
                </div>
              </div>
              <div className={styles.counterMoneyRow}>
                <p className={styles.counterLabel}>Mensalidade</p>
                <p className={styles.counterMoney}>{moneyBRL(mensalidadeTotal)}</p>
              </div>
            </div>

            <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 text-xs text-zinc-300 leading-relaxed">
              <p className="font-bold text-orange-300 mb-1">Como funciona</p>
              <p className="text-zinc-400">
                A cadeira 1 é a primeira cadeira paga do plano. Quando você aumenta a quantidade, o sistema adiciona a cadeira 2, 3 e assim por diante com preço progressivo.
                Se a barbearia contratou apenas 1 cadeira, só a <strong>Cadeira 1</strong> deve ficar ativa e disponível no painel.
              </p>
            </div>

            <div className={styles.planInfoCard}>
              <p className={styles.planDesc}>Valor da cadeira atual: <strong>{moneyBRL(precoCadeiraAtual)}</strong></p>
              <p className={styles.planDesc}>Quanto mais cadeiras você ativa, maior o total mensal e com desconto progressivo por cadeira.</p>
            </div>

            {aumentoCadeirasPendente && (
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
                <p className="text-[11px] font-bold uppercase tracking-wide text-emerald-300">Novo valor ao alterar agora</p>
                <p className="mt-1 text-lg font-black text-white">+{moneyBRL(acrescimoMensalPlano)}/mês</p>
                <p className="mt-1 text-xs text-zinc-300">Seu plano vai de {moneyBRL(mensalidadeAnterior)} para {moneyBRL(mensalidadeTotal)}.</p>
              </div>
            )}

            {perfilBarbeariaTeste && (
              <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-3">
                <p className="text-[11px] font-bold uppercase tracking-wide text-indigo-300">Perfil de teste liberado</p>
                <p className="mt-1 text-xs text-zinc-200">Alterações de cadeiras estão livres para este perfil, sem etapa de pagamento.</p>
              </div>
            )}

            {exigirPagamentoMudancaCadeiras && (
              <div className="rounded-xl border border-emerald-600/30 bg-emerald-500/10 p-3 space-y-3">
                <div>
                  <p className="text-sm font-bold text-emerald-300">Forma de pagamento para liberar as novas cadeiras</p>
                  <p className="text-xs text-zinc-300 mt-1">Voce esta saindo de {cadeirasPlanoSalvas} para {cadeirasPlano} cadeiras. Escolha como pagar essa atualizacao.</p>
                </div>

                {pixReal ? (
                <div className="rounded-lg border border-orange-500/30 bg-orange-500/10 p-3">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-orange-300">Valor do Pix desta mudança</p>
                  {orcamentoPlano ? (
                    <>
                      <p className="mt-1 text-lg font-black text-white">{moneyBRL(orcamentoPlano.valor_cobranca)}</p>
                      <p className="mt-1 text-xs text-zinc-300">
                        {orcamentoPlano.itens.map((i) => `${i.posicao}ª cadeira: ${moneyBRL(i.valor)}`).join(' · ')}
                      </p>
                      <p className="mt-1 text-xs text-zinc-400">
                        Cadeiras pagas hoje: {orcamentoPlano.cadeiras_atuais}. Nova mensalidade: {moneyBRL(orcamentoPlano.mensalidade_nova)}.
                      </p>
                    </>
                  ) : (
                    <p className="mt-1 text-xs text-zinc-300">Calculando valor...</p>
                  )}
                </div>
                ) : (
                <div className="rounded-lg border border-orange-500/30 bg-orange-500/10 p-3">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-orange-300">Acréscimo desta mudança</p>
                  <p className="mt-1 text-lg font-black text-white">{moneyBRL(acrescimoMensalPlano)}/mês</p>
                  <p className="mt-1 text-xs text-zinc-300">Plano atual: {moneyBRL(mensalidadeAnterior)}. Novo plano: {moneyBRL(mensalidadeTotal)}.</p>
                </div>
                )}

                {!pixReal && (
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      salvarMetodoPreferidoCliente?.('pix');
                      setMetodoPagamentoPlano('pix');
                    }}
                    className={`rounded px-3 py-2 text-xs font-bold border transition ${metodoPagamentoPlano === 'pix' ? 'bg-orange-600/20 border-orange-500 text-orange-300' : 'bg-zinc-800 border-zinc-700 text-zinc-300 hover:bg-zinc-700'}`}
                  >
                    PIX
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      salvarMetodoPreferidoCliente?.('cartao_credito');
                      setMetodoPagamentoPlano('cartao');
                    }}
                    className={`rounded px-3 py-2 text-xs font-bold border transition ${metodoPagamentoPlano === 'cartao' ? 'bg-blue-600/20 border-blue-500 text-blue-300' : 'bg-zinc-800 border-zinc-700 text-zinc-300 hover:bg-zinc-700'}`}
                  >
                    Cartao
                  </button>
                </div>
                )}

                {!pixReal && metodoPagamentoPlano === 'cartao' && (
                  <div className="space-y-2 rounded-lg border border-zinc-700 bg-zinc-900/60 p-3">
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() => setTipoCartaoPlano('cartao_credito')}
                        className={`rounded py-2 text-xs font-bold border transition ${tipoCartaoPlano === 'cartao_credito' ? 'bg-blue-600/20 border-blue-500 text-blue-300' : 'bg-zinc-800 border-zinc-700 text-zinc-300 hover:bg-zinc-700'}`}
                      >
                        Credito
                      </button>
                      <button
                        type="button"
                        onClick={() => setTipoCartaoPlano('cartao_debito')}
                        className={`rounded py-2 text-xs font-bold border transition ${tipoCartaoPlano === 'cartao_debito' ? 'bg-indigo-600/20 border-indigo-500 text-indigo-300' : 'bg-zinc-800 border-zinc-700 text-zinc-300 hover:bg-zinc-700'}`}
                      >
                        Debito
                      </button>
                    </div>

                    <input
                      type="text"
                      placeholder="Numero do cartao"
                      value={cartaoPlano.numero_cartao}
                      onChange={(e) => setCartaoPlano({ ...cartaoPlano, numero_cartao: e.target.value.replace(/\D/g, '').slice(0, 19) })}
                      className={styles.input}
                    />
                    <input
                      type="text"
                      placeholder="Nome no cartao"
                      value={cartaoPlano.titular}
                      onChange={(e) => setCartaoPlano({ ...cartaoPlano, titular: e.target.value.toUpperCase() })}
                      className={styles.input}
                    />
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        placeholder="MM/AA"
                        value={cartaoPlano.validade}
                        onChange={(e) => setCartaoPlano({ ...cartaoPlano, validade: e.target.value.slice(0, 5) })}
                        className={styles.input}
                      />
                      <input
                        type="text"
                        placeholder="CVV"
                        value={cartaoPlano.cvv}
                        onChange={(e) => setCartaoPlano({ ...cartaoPlano, cvv: e.target.value.replace(/\D/g, '').slice(0, 4) })}
                        className={styles.input}
                      />
                    </div>
                  </div>
                )}

                <p className="text-xs text-zinc-400">Valor total novo do plano: <strong className="text-white">{moneyBRL(mensalidadeTotal)}</strong></p>

                <button
                  type="button"
                  onClick={salvar}
                  disabled={saving}
                  className="w-full rounded-lg bg-gradient-to-r from-orange-600 to-orange-700 px-4 py-3 text-sm font-bold text-white transition hover:from-orange-700 hover:to-orange-800 disabled:from-zinc-700 disabled:to-zinc-700"
                >
                  {saving
                    ? (metodoPagamentoPlano === 'pix' ? 'Gerando PIX...' : 'Processando cartao...')
                    : (metodoPagamentoPlano === 'pix'
                      ? 'Gerar PIX agora'
                      : `Pagar agora com ${tipoCartaoPlano === 'cartao_debito' ? 'debito' : 'credito'}`)}
                </button>
              </div>
            )}

            {pixReal && cobrancaPlano && (
              <PagamentoPix
                key={cobrancaPlano.identificador}
                token={token}
                API_URL={apiBase}
                cobranca={cobrancaPlano}
                titulo="PIX para liberar as novas cadeiras"
                notify={onNotify}
                onConfirmado={async () => {
                  onNotify?.('Pagamento confirmado! Cadeiras liberadas.', 'success');
                  await carregarCadeirasAssinaturaNova();
                }}
                onGerarNovo={async () => {
                  try {
                    const alvo = cobrancaPlano?.cadeirasAlvo || cadeirasPlano;
                    const nova = await criarPixAssinaturaCadeiras(apiBase, token, alvo);
                    setCobrancaPlano({ ...nova, cadeirasAlvo: alvo });
                  } catch (e) {
                    onNotify?.(e?.message || 'Nao foi possivel gerar o PIX', 'error');
                  }
                }}
                onFechar={() => setCobrancaPlano(null)}
              />
            )}

            {!pixReal && pixPlano && (
              <div className="rounded-xl border border-orange-500/40 bg-zinc-950/80 p-3 space-y-3">
                <p className="text-sm font-bold text-white">PIX gerado para as novas cadeiras</p>
                {pixPlanoQrSrc && !pixPlanoImagemInvalida && (
                  <div className="flex justify-center">
                    <img src={pixPlanoQrSrc} alt="QR Code PIX" className="h-40 w-40 object-contain rounded bg-zinc-900 p-2" onError={() => setPixPlanoImagemInvalida(true)} />
                  </div>
                )}
                {(pixPlanoImagemInvalida || !pixPlanoQrSrc) && pixPlanoQrFallback && (
                  <div className="flex justify-center">
                    <img src={pixPlanoQrFallback} alt="QR Code PIX" className="h-40 w-40 object-contain rounded bg-zinc-900 p-2" />
                  </div>
                )}
                <input type="text" readOnly value={pixPlano.pix_copia_cola || ''} className={styles.input} />
                <button type="button" onClick={copiarPixPlano} className="w-full rounded-lg bg-zinc-100 py-2 text-xs font-bold text-zinc-900">
                  {copiouPixPlano ? 'Copiado!' : 'Copiar codigo PIX'}
                </button>
                <button type="button" onClick={confirmarPagamentoPixPlano} disabled={saving} className="w-full rounded-lg bg-green-600 py-2 text-xs font-bold text-white disabled:opacity-60">
                  {saving ? 'Confirmando...' : 'Confirmar pagamento'}
                </button>
              </div>
            )}
          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbearia' && editMode && (
        <AppCard>
          <div className="grid gap-3">
            <div>
              <label className={styles.label}>Nome Completo</label>
              <input type="text" value={nome} onChange={(e) => setNome(e.target.value)} className={styles.input + ' mt-2'} />
              <p className="mt-1 text-[11px] text-zinc-500">Nome pessoal do proprietário.</p>
            </div>

            <div>
              <label className={styles.label}>Nome da Barbearia</label>
              <input type="text" value={nomeBarbearia} onChange={(e) => setNomeBarbearia(e.target.value)} className={styles.input + ' mt-2'} placeholder="Ex: Barbearia Guilhermina" />
              <p className="mt-1 text-[11px] text-zinc-500">Nome público que clientes e freelancers veem.</p>
            </div>

            <div>
              <label className={styles.label}>Horário de funcionamento</label>
              <input
                type="text"
                value={horarioFuncionamento}
                onChange={(e) => setHorarioFuncionamento(e.target.value)}
                maxLength={200}
                className={styles.input + ' mt-2'}
                placeholder="Ex: Segunda a sábado, das 08:00 às 20:00"
              />
              <p className="mt-1 text-[11px] text-zinc-500">Aparece no perfil da barbearia para clientes e freelancers.</p>
            </div>

            {/* E-mail nao e mais exibido no perfil (continua existindo no cadastro/login). */}

            <div>
              <label className={styles.label}>Telefone / WhatsApp</label>
              <input type="text" value={telefone} onChange={(e) => setTelefone(e.target.value)} className={styles.input + ' mt-2'} />
            </div>

            <div>
              <label className={styles.label}>CEP da barbearia</label>
              <div className="mt-2 flex gap-2">
                <input
                  type="text"
                  value={cepBarbearia}
                  onChange={(e) => setCepBarbearia(e.target.value)}
                  className={styles.input}
                  placeholder="00000-000"
                />
                <button
                  type="button"
                  onClick={buscarCepBarbearia}
                  disabled={saving || loadingCepBarbearia}
                  className="whitespace-nowrap rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-bold text-zinc-200 disabled:opacity-60"
                >
                  {loadingCepBarbearia ? 'Buscando...' : 'Buscar CEP'}
                </button>
              </div>
              <p className="mt-1 text-[11px] text-zinc-500">
                Preenche o endereco e a localizacao certa da barbearia sem depender do GPS do celular.
              </p>
            </div>

            <div>
              <label className={styles.label}>Número</label>
              <input
                type="text"
                value={numeroBarbearia}
                onChange={(e) => setNumeroBarbearia(e.target.value)}
                className={styles.input + ' mt-2'}
                placeholder="Ex: 123"
              />
              <p className="mt-1 text-[11px] text-zinc-500">
                O CEP não traz o número — preencha aqui e clique em "Buscar CEP" de novo pra incluir no endereço.
              </p>
            </div>

            <div>
              <label className={styles.label}>Endereco da barbearia</label>
              <textarea
                value={enderecoBarbearia}
                onChange={(e) => setEnderecoBarbearia(e.target.value)}
                className={styles.input + ' mt-2 min-h-[86px]'}
                placeholder="Rua, numero, bairro, cidade"
              />
            </div>

          </div>
        </AppCard>
      )}

      {perfilTipo === 'barbearia' && editMode && (
        <AppCard>
          <div className="space-y-3">
            <p className={styles.labelStrong}>Estrutura oferecida ao freelancer</p>
            <p className="text-[11px] text-zinc-500">
              Visível só para freelancers, no perfil da sua barbearia e nas vagas relâmpago. Marque apenas o que você
              realmente oferece e atualize quando algo mudar.
            </p>
            <p className="text-[11px] text-zinc-500">{AVISO_KIT_FREELANCER}</p>
            <div className="space-y-2">
              {ITENS_CONDICOES_ESTRUTURA.map(({ chave, label }) => (
                <div key={chave} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-800 bg-zinc-950/50 px-3 py-2">
                  <span className="text-sm text-zinc-200">{label}</span>
                  <div className="flex gap-1 shrink-0">
                    <button
                      type="button"
                      onClick={() => definirCondicaoEstrutura(chave, true)}
                      disabled={salvandoCondicaoEstrutura === chave}
                      className={`px-3 py-1 rounded-md text-xs font-bold border ${condicoesEstrutura[chave] === true ? 'bg-green-600 border-green-500 text-white' : 'border-zinc-700 text-zinc-400'}`}
                    >
                      Sim
                    </button>
                    <button
                      type="button"
                      onClick={() => definirCondicaoEstrutura(chave, false)}
                      disabled={salvandoCondicaoEstrutura === chave}
                      className={`px-3 py-1 rounded-md text-xs font-bold border ${condicoesEstrutura[chave] === false ? 'bg-red-600 border-red-500 text-white' : 'border-zinc-700 text-zinc-400'}`}
                    >
                      Não
                    </button>
                  </div>
                </div>
              ))}
            </div>
            {TEXTOS_CONDICOES_ESTRUTURA.map(({ chave, label, max }) => (
              <div key={chave}>
                <label className="text-xs text-zinc-400" htmlFor={`estrutura-${chave}`}>{label}</label>
                <textarea
                  id={`estrutura-${chave}`}
                  value={condicoesEstrutura[chave] || ''}
                  maxLength={max}
                  onChange={(e) => setCondicoesEstrutura((prev) => ({ ...prev, [chave]: e.target.value }))}
                  onBlur={() => salvarTextoEstrutura(chave)}
                  disabled={salvandoCondicaoEstrutura === chave}
                  className={styles.input + ' mt-1 min-h-[72px]'}
                  placeholder={chave === 'outros_recursos' ? 'Ex.: toalhas, borrifador, aspirador' : 'Ex.: estação no fundo do salão, sem tomada 220V'}
                />
              </div>
            ))}
          </div>
        </AppCard>
      )}

      {(perfilTipo !== 'barbearia' || editMode) && (
      <AppCard>
        <div className={styles.actions}>
          <button type="button" onClick={salvar} className={styles.saveBtn} disabled={saving}>
              {saving ? (
              <span className="inline-flex items-center gap-2">
                <Loader size={14} className="animate-spin" />
                {exigirPagamentoMudancaCadeiras ? (metodoPagamentoPlano === 'pix' ? 'Gerando PIX...' : 'Processando cartao...') : 'Salvando...'}
              </span>
            ) : saveSuccess ? 'Salvo' : pixPlano ? 'Aguardando confirmacao do PIX' : exigirPagamentoMudancaCadeiras ? (metodoPagamentoPlano === 'pix' ? 'Salvar e gerar PIX' : `Salvar e pagar com ${tipoCartaoPlano === 'cartao_debito' ? 'debito' : 'credito'}`) : 'Salvar alteracoes'}
          </button>
        </div>
      </AppCard>
      )}

      {avatarEditorOpen && avatarSourceFile && (
        <div className={styles.editorOverlay} role="dialog" aria-modal="true">
          <div className={styles.editorCard}>
            <p className={styles.labelStrong}>Recortar foto de perfil</p>
            <p className={styles.editorHint}>Use os controles para enquadrar melhor sua foto antes de aplicar.</p>

            <div className={styles.editorPreviewWrap}>
              {avatarDraftPreview ? (
                <img
                  src={avatarDraftPreview}
                  alt="Preview de recorte"
                  className={`${styles.editorPreview} ${avatarDragging ? styles.editorPreviewDragging : ''}`}
                  onPointerDown={iniciarArrasteAvatar}
                  onPointerMove={moverArrasteAvatar}
                  onPointerUp={finalizarArrasteAvatar}
                  onPointerCancel={finalizarArrasteAvatar}
                  onPointerLeave={finalizarArrasteAvatar}
                />
              ) : (
                <div className={styles.editorPlaceholder}>Gerando preview...</div>
              )}
            </div>

            <div className={styles.adjustWrap}>
              <label className={styles.label}>Zoom</label>
              <input
                type="range"
                min="1"
                max="2.5"
                step="0.1"
                value={avatarZoom}
                onChange={(e) => setAvatarZoom(Number(e.target.value))}
                className={styles.zoomRange}
              />
              <label className={styles.label}>Mover horizontal</label>
              <input
                type="range"
                min="-1"
                max="1"
                step="0.05"
                value={avatarPanX}
                onChange={(e) => setAvatarPanX(Number(e.target.value))}
                className={styles.zoomRange}
              />
              <label className={styles.label}>Mover vertical</label>
              <input
                type="range"
                min="-1"
                max="1"
                step="0.05"
                value={avatarPanY}
                onChange={(e) => setAvatarPanY(Number(e.target.value))}
                className={styles.zoomRange}
              />
              <p className={styles.editorHint}>Dica: arraste com um dedo para mover e use pinça com dois dedos para zoom.</p>
            </div>

            <div className={styles.previewActions}>
              <button type="button" onClick={aplicarDraftAvatar} className={styles.applyBtn} disabled={uploading}>
                {uploading ? 'Aplicando...' : 'Aplicar foto'}
              </button>
              <button type="button" onClick={() => setAvatarEditorOpen(false)} className={styles.cancelBtn} disabled={uploading}>
                Continuar editando depois
              </button>
              <button type="button" onClick={cancelarDraftAvatar} className={styles.cancelBtn} disabled={uploading}>
                Cancelar
              </button>
            </div>
          </div>
        </div>
      )}

      {!editMode && <ExcluirConta token={token} apiBase={apiBase} onExcluida={onLogout} onNotify={onNotify} />}
    </ScreenWrapper>
  );
}

export default TelaPerfilUsuario;
