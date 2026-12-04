"""
Rotas para Admin Dashboard Web
Endpoints para gerenciar aprovações via interface web
Protegido por autenticação de admin
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from datetime import datetime
from typing import Optional

from app.database import get_db
from app.models import (
    Usuario, Foto, Freelancer, PortfolioFreelancer, FechamentoDiarioFreelancer,
    Barbearia, Cadeira, AssinaturaBarbearia, CadeiraContratada, FaturaAssinatura,
    AvaliacaoFreelancer, AvaliacaoBarbearia, ChamadoSuporte, MensagemSuporte,
)
from app.routes import get_current_user
from app.seguranca import url_documento_assinada

router = APIRouter(prefix="/admin", tags=["Admin"])
logger = logging.getLogger(__name__)


def _portfolio_de_usuario(db: Session, usuario: Usuario):
    """Fotos de portfólio de um usuário.

    Barbeiro salva portfólio na tabela `fotos` (usuario_id); freelancer
    cadastrado salva em `portfolio_freelancer` (freelancer_id). Reúne as duas.
    """
    itens = []

    for f in (
        db.query(Foto)
        .filter(Foto.usuario_id == usuario.id)
        .order_by(Foto.criado_em.desc())
        .all()
    ):
        itens.append({"url": f.url, "descricao": f.descricao})

    freelancer = db.query(Freelancer).filter(Freelancer.usuario_id == usuario.id).first()
    if freelancer:
        for p in (
            db.query(PortfolioFreelancer)
            .filter(PortfolioFreelancer.freelancer_id == freelancer.id)
            .order_by(PortfolioFreelancer.tipo_servico, PortfolioFreelancer.ordem)
            .all()
        ):
            desc = p.descricao or p.tipo_servico
            itens.append({"url": p.url_imagem, "descricao": desc})

    return itens

# Verificar se é admin ou barbearia (permitir ambos)
def verificar_admin(usuario = Depends(get_current_user)):
    # Segurança: o painel expõe documentos e aprova cadastros; antes aceitava também
    # "barbearia", o que deixava qualquer dono ver dados de todos os usuários.
    if usuario.tipo != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado - apenas admins"
        )
    return usuario


def verificar_somente_admin(usuario = Depends(get_current_user)):
    if usuario.tipo != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado - apenas admins"
        )
    return usuario

# ============================================================================
# TESTE DE AUTENTICAÇÃO
# ============================================================================

@router.get("/api/test-auth")
def testar_autenticacao(admin = Depends(verificar_admin)):
    """Endpoint de teste para verificar autenticação"""
    return {
        "status": "autenticado",
        "usuario_id": admin.id,
        "email": admin.email,
        "tipo": admin.tipo
    }

# ============================================================================
# ENDPOINTS DA API
# ============================================================================

@router.get("/api/vagas/eventos-selecao")
def eventos_selecao_vagas(
    vaga_id: Optional[int] = None,
    freelancer_id: Optional[int] = None,
    barbearia_id: Optional[int] = None,
    tipo: Optional[str] = None,
    limite: int = 200,
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """
    Histórico das seleções de diária (seleção, confirmação, recusa, cancelamento pelo proprietário
    com motivo e devolução de crédito, desistência do freelancer). Só leitura.
    """
    from app.models import EventoSelecaoVaga
    from app.vagas_selecao import serializar_evento

    q = db.query(EventoSelecaoVaga)
    if vaga_id is not None:
        q = q.filter(EventoSelecaoVaga.vaga_id == vaga_id)
    if freelancer_id is not None:
        q = q.filter(EventoSelecaoVaga.freelancer_id == freelancer_id)
    if barbearia_id is not None:
        q = q.filter(EventoSelecaoVaga.barbearia_id == barbearia_id)
    if tipo:
        q = q.filter(EventoSelecaoVaga.tipo == tipo)
    eventos = q.order_by(EventoSelecaoVaga.id.desc()).limit(max(1, min(limite, 1000))).all()

    # Nomes e cadeira para a consulta administrativa (uma consulta por tabela, sem N+1).
    from app.models import CadeiraAcionada
    ids_usuarios = {i for e in eventos for i in (e.freelancer_id, e.autor_id) if i}
    nomes = dict(db.query(Usuario.id, Usuario.nome).filter(Usuario.id.in_(ids_usuarios)).all()) if ids_usuarios else {}
    ids_barbearias = {e.barbearia_id for e in eventos if e.barbearia_id}
    barbearias = dict(db.query(Barbearia.id, Barbearia.nome).filter(Barbearia.id.in_(ids_barbearias)).all()) if ids_barbearias else {}
    ids_vagas = {e.vaga_id for e in eventos if e.vaga_id}
    vagas = {v.id: v for v in db.query(CadeiraAcionada).filter(CadeiraAcionada.id.in_(ids_vagas)).all()} if ids_vagas else {}

    resposta = []
    for e in eventos:
        item = serializar_evento(e)
        vaga = vagas.get(e.vaga_id)
        item["freelancer_nome"] = nomes.get(e.freelancer_id)
        item["autor_nome"] = nomes.get(e.autor_id)
        item["barbearia_nome"] = barbearias.get(e.barbearia_id)
        item["cadeira_numero"] = vaga.cadeira.numero if vaga is not None and vaga.cadeira else None
        resposta.append(item)
    return resposta


@router.get("/api/conexoes")
def historico_conexoes(
    barbearia: Optional[str] = None,
    freelancer: Optional[str] = None,
    de: Optional[str] = None,
    ate: Optional[str] = None,
    status: Optional[str] = None,
    limite: int = 300,
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """
    Histórico de conexões (diárias confirmadas pelo freelancer). Só leitura.
    Filtros: nome da barbearia, nome do freelancer, período da CONFIRMAÇÃO (de/ate = AAAA-MM-DD,
    dias de Brasília) e status. Devolve também a contagem por status do mesmo filtro.
    """
    from datetime import date, datetime as _dt, time as _time, timedelta
    from app.models import ConexaoDiaria
    from app import conexoes_diaria as cx
    from app.pagamento_diario import TZ_SP, _utc_naive

    def _dia(texto, nome):
        try:
            return date.fromisoformat(texto)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"Data inválida em '{nome}' (use AAAA-MM-DD)")

    q = db.query(ConexaoDiaria)
    if barbearia and barbearia.strip():
        q = q.filter(ConexaoDiaria.barbearia_nome.ilike(f"%{barbearia.strip()}%"))
    if freelancer and freelancer.strip():
        q = q.filter(ConexaoDiaria.freelancer_nome.ilike(f"%{freelancer.strip()}%"))
    if de:
        inicio = _utc_naive(_dt.combine(_dia(de, "de"), _time.min, tzinfo=TZ_SP))
        q = q.filter(ConexaoDiaria.confirmada_em >= inicio)
    if ate:
        fim = _utc_naive(_dt.combine(_dia(ate, "ate") + timedelta(days=1), _time.min, tzinfo=TZ_SP))
        q = q.filter(ConexaoDiaria.confirmada_em < fim)

    contagem = {s: 0 for s in cx.STATUS_CONEXAO}
    for s, n in q.with_entities(ConexaoDiaria.status, func.count(ConexaoDiaria.id)).group_by(ConexaoDiaria.status).all():
        contagem[s] = n

    if status:
        if status not in cx.STATUS_CONEXAO:
            raise HTTPException(status_code=400, detail="Status inválido")
        q = q.filter(ConexaoDiaria.status == status)
    itens = q.order_by(ConexaoDiaria.confirmada_em.desc(), ConexaoDiaria.id.desc()).limit(max(1, min(limite, 1000))).all()
    return {"itens": [cx.serializar(c) for c in itens], "contagem": contagem}


@router.get("/api/pendentes")
def listar_pendentes(
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Lista usuários pendentes de aprovação"""
    pendentes = db.query(Usuario).filter(
        Usuario.perfil_aprovado == False,
        Usuario.tipo.in_(['barbeiro', 'cliente', 'barbearia']),
        Usuario.perfil_recusado_em.is_(None),  # recusado sai da fila; volta ao pedir nova análise
        # cadastro rápido ainda sem fotos/documentos: não está pronto para análise
        or_(Usuario.cadastro_pendente == False, Usuario.cadastro_pendente.is_(None)),  # noqa: E712
    ).order_by(Usuario.criado_em).all()
    
    return [{
        "id": u.id,
        "nome": u.nome,
        "email": u.email,
        "tipo": u.tipo,
        "telefone": u.telefone if admin.tipo == "admin" else None,
        "rg": u.rg,
        "criado_em": u.criado_em,
        "documento_frente": bool(u.documento_frente_url),
        "documento_verso": bool(u.documento_verso_url),
        "selfie": bool(u.selfie_documento_url),
        "email_verificado": u.email_verificado,
        "documento_frente_url": url_documento_assinada(u.documento_frente_url),
        "documento_verso_url": url_documento_assinada(u.documento_verso_url),
        "selfie_documento_url": url_documento_assinada(u.selfie_documento_url),
        "tempo_experiencia": u.tempo_experiencia,
        "portfolio": _portfolio_de_usuario(db, u),
    } for u in pendentes]

@router.get("/api/aprovados")
def listar_aprovados(
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Lista usuários já aprovados"""
    aprovados = db.query(Usuario).filter(
        Usuario.perfil_aprovado == True,
        Usuario.tipo.in_(['barbeiro', 'cliente', 'barbearia'])
    ).order_by(Usuario.perfil_aprovado_em.desc()).all()
    
    return [{
        "id": u.id,
        "nome": u.nome,
        "email": u.email,
        "tipo": u.tipo,
        "telefone": u.telefone if admin.tipo == "admin" else None,
        "aprovado_em": u.perfil_aprovado_em,
        "documento_frente_url": url_documento_assinada(u.documento_frente_url),
        "documento_verso_url": url_documento_assinada(u.documento_verso_url),
        "selfie_documento_url": url_documento_assinada(u.selfie_documento_url),
        "tempo_experiencia": u.tempo_experiencia,
        "portfolio": _portfolio_de_usuario(db, u),
    } for u in aprovados]

@router.get("/api/estatisticas")
def obter_estatisticas(
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Estatísticas gerais"""
    total_usuarios = db.query(Usuario).filter(
        Usuario.tipo.in_(['barbeiro', 'cliente', 'barbearia'])
    ).count()
    
    aprovados = db.query(Usuario).filter(
        Usuario.perfil_aprovado == True,
        Usuario.tipo.in_(['barbeiro', 'cliente', 'barbearia'])
    ).count()
    
    pendentes = total_usuarios - aprovados
    
    barbeiros = db.query(Usuario).filter(
        Usuario.tipo == 'barbeiro'
    ).count()
    
    clientes = db.query(Usuario).filter(
        Usuario.tipo == 'cliente'
    ).count()
    
    barbearias = db.query(Usuario).filter(
        Usuario.tipo == 'barbearia'
    ).count()
    
    # Mesma lista que a área "Pagamentos pendentes" mostra (só o ADM vê pagamentos).
    pagamentos_pendentes = None
    if admin.tipo == "admin":
        from app import pagamento_diario
        pagamentos_pendentes = db.query(FechamentoDiarioFreelancer).filter(
            FechamentoDiarioFreelancer.status.in_(pagamento_diario.STATUS_ABERTOS)
        ).count()

    return {
        "total": total_usuarios,
        "aprovados": aprovados,
        "pendentes": pendentes,
        "barbeiros": barbeiros,
        "clientes": clientes,
        "barbearias": barbearias,
        "pagamentos_pendentes": pagamentos_pendentes,
    }

@router.get("/api/usuario/{usuario_id}")
def obter_usuario_detalhes(
    usuario_id: int,
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Retorna detalhes completos do usuário (documentos, portfólio, etc)"""
    usuario = db.query(Usuario).filter(Usuario.id == usuario_id).first()
    
    if not usuario:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    from app import analise_cadastro
    portfolio = _portfolio_de_usuario(db, usuario)

    barbearia = None
    if usuario.tipo == "barbearia":
        barbearia = _dados_barbearia(db, usuario, com_historico=True)

    return {
        "barbearia": barbearia,
        "id": usuario.id,
        "nome": usuario.nome,
        "email": usuario.email,
        "tipo": usuario.tipo,
        "telefone": usuario.telefone if admin.tipo == "admin" else None,
        "rg": usuario.rg,
        "criado_em": usuario.criado_em,
        "documento_frente": url_documento_assinada(usuario.documento_frente_url),
        "documento_verso": url_documento_assinada(usuario.documento_verso_url),
        "selfie": url_documento_assinada(usuario.selfie_documento_url),
        "tempo_experiencia": usuario.tempo_experiencia,
        "portfolio": portfolio,
        "aprovado": usuario.perfil_aprovado,
        "aprovado_em": usuario.perfil_aprovado_em,
        "status_analise": analise_cadastro.status_analise(usuario),
        "recusado_em": _iso(usuario.perfil_recusado_em),
        "historico_analise": analise_cadastro.historico(db, usuario.id),
    }

@router.post("/api/aprovar/{usuario_id}")
def aprovar_usuario(
    usuario_id: int,
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin),
    background_tasks = None
):
    """Aprova um usuário e envia email de confirmação"""
    usuario = db.query(Usuario).filter(Usuario.id == usuario_id).first()
    
    if not usuario:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    if usuario.perfil_aprovado:
        raise HTTPException(status_code=400, detail="Usuário já aprovado")
    
    usuario.perfil_aprovado = True
    usuario.perfil_aprovado_em = datetime.now()
    from app import analise_cadastro
    analise_cadastro.registrar_aprovacao(db, usuario, admin.id)
    db.commit()
    
    # Enviar email de aprovação em background
    if background_tasks:
        from app.email_send import send_perfil_approved_email
        background_tasks.add_task(
            send_perfil_approved_email,
            usuario.email,
            usuario.nome,
            usuario.tipo
        )
    
    return {"status": "aprovado", "usuario_id": usuario.id}

@router.post("/api/rejeitar/{usuario_id}")
def rejeitar_usuario(
    usuario_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """
    Recusa o cadastro: status RECUSADO + data/hora + notificação ao próprio usuário.
    Não apaga o usuário nem nada dele (refresh_tokens, conversas, candidaturas, pagamentos).
    Repetir a recusa não gera outra notificação.
    """
    from app import analise_cadastro

    usuario = db.query(Usuario).filter(Usuario.id == usuario_id).first()
    if not usuario:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if usuario.perfil_aprovado is True:
        raise HTTPException(status_code=400, detail="Este cadastro já foi aprovado.")

    try:
        recusou_agora = analise_cadastro.recusar(db, usuario, admin.id)
    except Exception:
        logger.exception("[admin] falha ao recusar o cadastro %s", usuario_id)
        raise HTTPException(status_code=500, detail="Não foi possível registrar a recusa. Tente de novo.")

    return {
        "status": "rejeitado",
        "usuario_id": usuario.id,
        "status_analise": analise_cadastro.status_analise(usuario),
        "recusado_em": _iso(usuario.perfil_recusado_em),
        "ja_estava_recusado": not recusou_agora,
    }

@router.get("/api/buscar")
def buscar_usuario(
    q: str = "",
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Buscar usuário por email ou nome"""
    if not q or len(q) < 2:
        return []
    
    usuarios = db.query(Usuario).filter(
        (Usuario.email.ilike(f"%{q}%")) | (Usuario.nome.ilike(f"%{q}%")),
        Usuario.tipo.in_(['barbeiro', 'cliente', 'barbearia'])
    ).limit(10).all()
    
    return [{
        "id": u.id,
        "nome": u.nome,
        "email": u.email,
        "tipo": u.tipo,
        "aprovado": u.perfil_aprovado,
    } for u in usuarios]

# ============================================================================
# PAINEL ORGANIZADO (Freelancers / Proprietários / Clientes) - só leitura
# ============================================================================

def _iso(dt):
    return dt.isoformat() if dt else None


def _qtd_fotos(db: Session, usuario: Usuario) -> int:
    """Quantidade de fotos de portfólio (mesmas fontes de _portfolio_de_usuario)."""
    total = db.query(Foto).filter(Foto.usuario_id == usuario.id).count()
    freelancer = db.query(Freelancer).filter(Freelancer.usuario_id == usuario.id).first()
    if freelancer:
        total += db.query(PortfolioFreelancer).filter(PortfolioFreelancer.freelancer_id == freelancer.id).count()
    return total


def _dados_barbearia(db: Session, usuario: Usuario, com_historico: bool = False):
    """Barbearia do proprietário + cadeiras/assinatura já registradas no sistema."""
    b = db.query(Barbearia).filter(Barbearia.usuario_id == usuario.id).order_by(Barbearia.id.asc()).first()
    if not b:
        return None

    cadeiras = db.query(Cadeira).filter(
        Cadeira.barbearia_id == b.id,
        Cadeira.status != "inativa",
    ).count()
    assinatura = db.query(AssinaturaBarbearia).filter(AssinaturaBarbearia.barbearia_id == b.id).first()
    primeira_contratacao = db.query(func.min(CadeiraContratada.data_contratacao)).filter(
        CadeiraContratada.barbearia_id == b.id
    ).scalar()
    data_contratacao = primeira_contratacao or (assinatura.criado_em if assinatura else None)

    dados = {
        "id": b.id,
        "nome": b.nome,
        "endereco": b.endereco,
        "cadeiras": cadeiras,
        "data_contratacao": _iso(data_contratacao),
        "assinatura": {
            "quantidade_cadeiras": assinatura.quantidade_cadeiras,
            "valor_mensalidade": assinatura.valor_mensalidade,
            "status": assinatura.status,
            "proximo_vencimento": _iso(assinatura.proximo_vencimento),
        } if assinatura else None,
        "faturas": [],
    }
    if com_historico and assinatura:
        faturas = db.query(FaturaAssinatura).filter(
            FaturaAssinatura.assinatura_id == assinatura.id
        ).order_by(FaturaAssinatura.data_vencimento.desc()).limit(24).all()
        dados["faturas"] = [{
            "mes_referencia": f.mes_referencia,
            "valor": f.valor_fatura,
            "quantidade_cadeiras": f.quantidade_cadeiras,
            "status": f.status,
            "data_vencimento": _iso(f.data_vencimento),
            "data_pagamento": _iso(f.data_pagamento),
        } for f in faturas]
    return dados


@router.get("/api/lista")
def listar_por_tipo(
    tipo: str,
    situacao: str = "todos",
    q: str = "",
    db: Session = Depends(get_db),
    admin = Depends(verificar_admin)
):
    """Lista enxuta por tipo (barbeiro/barbearia/cliente), filtrando pendente/aprovado e busca."""
    if tipo not in ("barbeiro", "barbearia", "cliente"):
        raise HTTPException(status_code=400, detail="Tipo inválido")

    query = db.query(Usuario).filter(Usuario.tipo == tipo)
    if situacao == "pendente":
        query = query.filter(or_(Usuario.perfil_aprovado == False, Usuario.perfil_aprovado.is_(None)))  # noqa: E712
        # cadastro rápido ainda sem fotos/documentos: não está pronto para análise
        query = query.filter(or_(Usuario.cadastro_pendente == False, Usuario.cadastro_pendente.is_(None)))  # noqa: E712
        query = query.filter(Usuario.perfil_recusado_em.is_(None))  # recusado tem lista própria
    elif situacao == "recusado":
        query = query.filter(Usuario.perfil_recusado_em.isnot(None),
                             or_(Usuario.perfil_aprovado == False, Usuario.perfil_aprovado.is_(None)))  # noqa: E712
    elif situacao == "aprovado":
        query = query.filter(Usuario.perfil_aprovado == True)  # noqa: E712

    termo = (q or "").strip()
    if termo:
        filtro = or_(Usuario.nome.ilike(f"%{termo}%"), Usuario.email.ilike(f"%{termo}%"))
        if tipo == "barbearia":
            donos = db.query(Barbearia.usuario_id).filter(Barbearia.nome.ilike(f"%{termo}%"))
            filtro = or_(filtro, Usuario.id.in_(donos))
        query = query.filter(filtro)

    if situacao == "pendente":
        query = query.order_by(Usuario.criado_em)
    elif situacao == "recusado":
        query = query.order_by(Usuario.perfil_recusado_em.desc())
    else:
        query = query.order_by(Usuario.nome)

    resultado = []
    for u in query.limit(200).all():
        item = {
            "id": u.id,
            "nome": u.nome,
            "email": u.email,
            "telefone": u.telefone if admin.tipo == "admin" else None,
            "tipo": u.tipo,
            "aprovado": bool(u.perfil_aprovado),
            "cadastro_incompleto": bool(u.cadastro_pendente),
            "criado_em": _iso(u.criado_em),
            "recusado": u.perfil_aprovado is not True and u.perfil_recusado_em is not None,
            "recusado_em": _iso(u.perfil_recusado_em),
        }
        if tipo == "barbeiro":
            item["tempo_experiencia"] = u.tempo_experiencia
            item["qtd_fotos"] = _qtd_fotos(db, u)
        elif tipo == "barbearia":
            item["barbearia"] = _dados_barbearia(db, u)
        resultado.append(item)
    return resultado


# Reclamação = avaliação de 1 ou 2 estrelas (mesmo corte de /api/v1/admin/avaliacoes/negativas).
# Pendente/resolvida = ainda não / já revisada pelo ADM (revisada_por_admin_id).
NOTA_RECLAMACAO = 2
_AVALIADORES_VALIDOS = {
    "freelancer": ["cliente", "barbearia"],   # quem avalia o freelancer
    "barbearia": ["cliente", "freelancer"],   # quem avalia a barbearia
}


def _serializar_avaliacao(av, alvo: str, sobre_nome: str) -> dict:
    return {
        "id": av.id,
        "alvo": alvo,
        "sobre_nome": sobre_nome,
        "nota": av.nota,
        "comentario": av.comentario,
        "tipo_avaliador": av.tipo_avaliador,
        "avaliador_nome": av.avaliador.nome if av.avaliador else None,
        "criado_em": _iso(av.criado_em),
        "reclamacao": (av.nota or 0) <= NOTA_RECLAMACAO,
        "status": "resolvida" if av.revisada_por_admin_id else "pendente",
        "bloqueada": bool(av.bloqueada_por_admin),
    }


@router.get("/api/avaliacoes")
def listar_avaliacoes_admin(
    alvo: str = "todos",            # freelancer | barbearia | todos
    avaliador: str = "todos",       # cliente | barbearia | freelancer | todos
    reclamacoes: bool = False,      # só notas 1-2
    status_reclamacao: str = "",    # pendente | resolvida
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """Comentários e reclamações (avaliações) para as áreas do painel ADM."""
    itens = []
    fontes = [
        ("freelancer", AvaliacaoFreelancer),
        ("barbearia", AvaliacaoBarbearia),
    ]
    for nome_alvo, Modelo in fontes:
        if alvo not in (nome_alvo, "todos"):
            continue
        validos = _AVALIADORES_VALIDOS[nome_alvo]
        if avaliador != "todos" and avaliador not in validos:
            continue
        query = db.query(Modelo).filter(
            Modelo.tipo_avaliador.in_([avaliador] if avaliador != "todos" else validos)
        )
        if reclamacoes:
            query = query.filter(Modelo.nota <= NOTA_RECLAMACAO)
            if status_reclamacao == "pendente":
                query = query.filter(Modelo.revisada_por_admin_id.is_(None))
            elif status_reclamacao == "resolvida":
                query = query.filter(Modelo.revisada_por_admin_id.isnot(None))

        for av in query.order_by(Modelo.criado_em.desc()).limit(200).all():
            if nome_alvo == "freelancer":
                fr = av.freelancer
                sobre = fr.usuario.nome if fr and fr.usuario else "Freelancer"
            else:
                sobre = av.barbearia.nome if av.barbearia else "Barbearia"
            itens.append(_serializar_avaliacao(av, nome_alvo, sobre))

    itens.sort(key=lambda i: i["criado_em"] or "", reverse=True)
    return itens


@router.post("/api/avaliacoes/{alvo}/{avaliacao_id}/resolver")
def resolver_reclamacao(
    alvo: str,
    avaliacao_id: int,
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """Marca a reclamação como resolvida (revisada pelo ADM). Não bloqueia nem altera a nota."""
    Modelo = {"freelancer": AvaliacaoFreelancer, "barbearia": AvaliacaoBarbearia}.get(alvo)
    if not Modelo:
        raise HTTPException(status_code=400, detail="Alvo inválido")
    av = db.query(Modelo).filter(Modelo.id == avaliacao_id).first()
    if not av:
        raise HTTPException(status_code=404, detail="Avaliação não encontrada")
    av.revisada_por_admin_id = admin.id
    db.commit()
    return {"status": "resolvida", "id": av.id}

# ============================================================================
# PAGAMENTO DIÁRIO DO FREELANCER (fechamento 21:00 / prazo 22:00 - São Paulo)
# ============================================================================

@router.get("/api/pagamentos-diarios")
def listar_pagamentos_diarios(
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """Fechamentos diários em aberto (aguardando confirmação primeiro)."""
    from app import pagamento_diario

    agora = pagamento_diario.agora_sp()
    fechamentos = db.query(FechamentoDiarioFreelancer).filter(
        FechamentoDiarioFreelancer.status.in_(pagamento_diario.STATUS_ABERTOS)
    ).order_by(FechamentoDiarioFreelancer.data_referencia.desc()).all()

    ordem = {"aguardando_confirmacao": 0, "recusado": 1, "pendente": 2}
    fechamentos.sort(key=lambda f: ordem.get(f.status, 9))

    resultado = []
    for f in fechamentos:
        item = pagamento_diario.serializar_fechamento(f, agora)
        u = f.freelancer
        item["freelancer_nome"] = u.nome if u else None
        item["freelancer_email"] = u.email if u else None
        item["freelancer_telefone"] = u.telefone if u else None
        item["bloqueado"] = bool(pagamento_diario.fechamento_bloqueante(db, f.freelancer_id, agora))
        resultado.append(item)
    return resultado


@router.get("/api/pagamentos-diarios/confirmados")
def listar_pagamentos_diarios_confirmados(
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """Histórico dos fechamentos já confirmados pelo ADM (só leitura)."""
    from app import pagamento_diario

    fechamentos = db.query(FechamentoDiarioFreelancer).filter(
        FechamentoDiarioFreelancer.status == "confirmado"
    ).order_by(
        FechamentoDiarioFreelancer.decidido_em.desc(),
        FechamentoDiarioFreelancer.data_referencia.desc(),
    ).limit(100).all()

    resultado = []
    for f in fechamentos:
        item = pagamento_diario.serializar_fechamento(f)
        u = f.freelancer
        item["freelancer_nome"] = u.nome if u else None
        item["freelancer_email"] = u.email if u else None
        item["decidido_em"] = _iso(f.decidido_em)
        resultado.append(item)
    return resultado


@router.post("/api/pagamentos-diarios/{fechamento_id}/confirmar")
def confirmar_pagamento_diario(
    fechamento_id: int,
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """SIM - pagamento confirmado: quita na carteira e devolve o controle do status ao freelancer."""
    from app import pagamento_diario
    from app.routes_freelancer import _obter_ou_criar_carteira, _registrar_movimentacao

    f = db.query(FechamentoDiarioFreelancer).filter(FechamentoDiarioFreelancer.id == fechamento_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Fechamento não encontrado")
    if f.status == "confirmado":
        raise HTTPException(status_code=400, detail="Pagamento já confirmado")

    carteira = _obter_ou_criar_carteira(db, f.freelancer_id)
    _registrar_movimentacao(
        db,
        carteira=carteira,
        tipo="quitacao_debito_pix",
        descricao=f"Pagamento diário via Pix ({f.data_referencia.strftime('%d/%m/%Y')}) confirmado pelo ADM",
        valor=round(float(f.valor_devido or 0.0), 2),
        chamado_id=None,
    )
    f.status = "confirmado"
    f.decidido_em = datetime.utcnow()
    f.decidido_por_id = admin.id
    db.commit()

    # Não coloca o freelancer online: apenas remove a trava (derivada dos fechamentos em aberto).
    ainda_bloqueado = bool(pagamento_diario.fechamento_bloqueante(db, f.freelancer_id))
    return {
        "message": "Pagamento confirmado",
        "fechamento": pagamento_diario.serializar_fechamento(f),
        "freelancer_bloqueado": ainda_bloqueado,
    }


@router.post("/api/pagamentos-diarios/{fechamento_id}/recusar")
def recusar_pagamento_diario(
    fechamento_id: int,
    db: Session = Depends(get_db),
    admin = Depends(verificar_somente_admin)
):
    """NÃO - pagamento não confirmado: o freelancer continua bloqueado/OFFLINE."""
    from app import pagamento_diario

    f = db.query(FechamentoDiarioFreelancer).filter(FechamentoDiarioFreelancer.id == fechamento_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Fechamento não encontrado")
    if f.status == "confirmado":
        raise HTTPException(status_code=400, detail="Pagamento já confirmado")

    f.status = "recusado"
    f.decidido_em = datetime.utcnow()
    f.decidido_por_id = admin.id
    db.commit()
    return {
        "message": "Pagamento não confirmado",
        "fechamento": pagamento_diario.serializar_fechamento(f),
    }


# ============================================================================
# PÁGINA HTML DO DASHBOARD
# ============================================================================

@router.get("/", response_class=HTMLResponse)
def dashboard_page():
    """Página do dashboard admin - com login integrado"""
    # no-store: o painel é servido pelo backend (não passa pelo build do PWA);
    # sem isso o navegador guardava a versão antiga e o admin não via as atualizações.
    return HTMLResponse(content=_DASHBOARD_HTML, headers={"Cache-Control": "no-store, must-revalidate"})


_DASHBOARD_HTML = r"""
    <!DOCTYPE html>
    <html lang="pt-BR">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Painel Administrativo - BarberMove</title>
        <style>
            :root {
                --bg: #0a0d14;
                --bloco: #121a2e;
                --bloco-2: #17213a;
                --borda: #22304f;
                --laranja: #f97316;
                --texto: #ffffff;
                --cinza: #9ca3af;
                --verde: #10b981;
                --vermelho: #ef4444;
                --amarelo: #f59e0b;
            }
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body {
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                background: var(--bg);
                color: var(--texto);
                min-height: 100vh;
                padding: 16px;
            }
            #app { max-width: 560px; margin: 0 auto; padding-bottom: 40px; }
            button { font-family: inherit; }

            /* Topo */
            .topo-home { display: flex; justify-content: space-between; align-items: flex-start; margin: 4px 0 18px; }
            .marca { font-size: 24px; font-weight: 800; }
            .marca span { color: var(--laranja); }
            .subtitulo { color: var(--cinza); font-size: 14px; margin-top: 2px; }
            .btn-sair {
                background: transparent; border: 1px solid var(--borda); color: var(--cinza);
                padding: 8px 14px; border-radius: 10px; font-weight: 700; cursor: pointer;
            }
            .topo { margin: 0 0 16px; }
            .btn-voltar {
                background: var(--bloco); border: 1px solid var(--borda); color: var(--texto);
                padding: 10px 16px; border-radius: 12px; font-weight: 800; font-size: 14px; cursor: pointer;
            }
            .titulo { font-size: 20px; font-weight: 800; margin-top: 14px; }
            .titulo-sub { color: var(--cinza); font-size: 13px; margin-top: 4px; }

            /* Resumo compacto */
            .resumo {
                background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px;
                padding: 6px 14px; margin-bottom: 18px;
            }
            .resumo-linha {
                display: flex; justify-content: space-between; padding: 7px 0;
                font-size: 14px; color: var(--cinza); border-bottom: 1px solid var(--borda);
            }
            .resumo-linha:last-child { border-bottom: none; }
            .resumo-linha b { color: var(--texto); }
            .resumo-linha b.destaque { color: var(--laranja); }

            /* Barrinhas principais */
            .rows { display: flex; flex-direction: column; gap: 10px; }
            .row {
                display: flex; align-items: center; gap: 12px; width: 100%;
                min-height: 64px; padding: 14px 16px; text-align: left;
                background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px;
                color: var(--texto); cursor: pointer;
            }
            .row:hover, .row:active { border-color: var(--laranja); }
            .row.grande { min-height: 76px; }
            .row .ic { font-size: 22px; width: 28px; text-align: center; flex-shrink: 0; }
            .row .txt { flex: 1; min-width: 0; }
            .row .txt b { display: block; font-size: 15px; font-weight: 800; letter-spacing: 0.3px; }
            .row .txt small { display: block; color: var(--cinza); font-size: 12px; margin-top: 3px; }
            .row .badge {
                background: var(--laranja); color: #fff; font-size: 12px; font-weight: 800;
                padding: 3px 9px; border-radius: 999px;
            }
            .row .chev { color: var(--cinza); font-size: 24px; line-height: 1; }

            /* Busca */
            .busca {
                width: 100%; padding: 13px 14px; margin-bottom: 14px;
                background: var(--bloco); border: 1px solid var(--borda); border-radius: 12px;
                color: var(--texto); font-size: 15px;
            }
            .busca:focus { outline: none; border-color: var(--laranja); }

            /* Itens de lista */
            .item {
                background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px;
                padding: 14px 16px;
            }
            .item h3 { font-size: 16px; font-weight: 800; margin-bottom: 6px; }
            .item p { font-size: 13px; color: var(--cinza); margin-top: 3px; }
            .item p.texto { color: #e5e7eb; font-size: 14px; margin-top: 8px; white-space: pre-wrap; }
            .item .acoes { display: flex; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
            .estrelas { color: var(--laranja); letter-spacing: 1px; }

            .btn {
                border: none; border-radius: 12px; padding: 12px 16px; min-height: 46px;
                font-size: 14px; font-weight: 800; cursor: pointer; color: #fff;
            }
            .btn-laranja { background: var(--laranja); }
            .btn-verde { background: var(--verde); }
            .btn-vermelho { background: var(--vermelho); }
            .btn-neutro { background: var(--bloco-2); border: 1px solid var(--borda); }
            .btn-largo { width: 100%; }

            .status-pendente, .item p.status-pendente { color: var(--laranja); font-weight: 800; }
            .status-ok, .item p.status-ok { color: var(--verde); font-weight: 800; }
            .status-ruim, .item p.status-ruim { color: var(--vermelho); font-weight: 800; }

            /* Perfil */
            .ficha { background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px; padding: 4px 16px; }
            .campo { padding: 11px 0; border-bottom: 1px solid var(--borda); }
            .campo:last-child { border-bottom: none; }
            .campo .rotulo { color: var(--cinza); font-size: 11px; font-weight: 800; letter-spacing: 0.6px; }
            .campo .valor { font-size: 15px; margin-top: 3px; word-break: break-word; }
            .decisao { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 16px; }
            .decisao .btn { min-height: 54px; font-size: 15px; }
            .secao { margin-top: 16px; }
            .secao-titulo { color: var(--laranja); font-size: 13px; font-weight: 800; margin-bottom: 8px; }

            .segmento { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 14px; }
            .segmento button {
                min-height: 46px; border-radius: 12px; font-weight: 800; font-size: 14px; cursor: pointer;
                background: var(--bloco); border: 1px solid var(--borda); color: var(--cinza);
            }
            .segmento button.ativo { border-color: var(--laranja); color: var(--texto); background: rgba(249,115,22,0.12); }

            .vazio { text-align: center; color: var(--cinza); padding: 36px 10px; font-size: 14px; }
            .carregando { text-align: center; color: var(--cinza); padding: 36px 10px; }

            /* Fotos */
            .thumb-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
            .thumb {
                position: relative; display: block; width: 100%; aspect-ratio: 1 / 1;
                border: 1px solid var(--borda); border-radius: 10px; overflow: hidden;
                cursor: pointer; background: #0f1524; padding: 0;
            }
            .thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
            .thumb .thumb-cap {
                position: absolute; left: 0; right: 0; bottom: 0;
                background: linear-gradient(transparent, rgba(0,0,0,0.75));
                color: #fff; font-size: 10px; padding: 10px 4px 3px; text-align: left;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
            }
            .thumb.faltando {
                display: flex; align-items: center; justify-content: center;
                color: var(--cinza); font-size: 11px; cursor: default; text-align: center;
            }

            /* Lightbox */
            .lightbox {
                position: fixed; inset: 0; background: rgba(0,0,0,0.92);
                display: none; align-items: center; justify-content: center; z-index: 1000;
            }
            .lightbox.aberto { display: flex; }
            .lightbox img { max-width: 92vw; max-height: 80vh; object-fit: contain; border-radius: 8px; }
            .lightbox .lb-fechar {
                position: absolute; top: 14px; right: 18px; font-size: 34px; color: #fff;
                background: none; border: none; cursor: pointer; line-height: 1;
            }
            .lightbox .lb-nav {
                position: absolute; top: 50%; transform: translateY(-50%);
                font-size: 40px; line-height: 1; color: #fff; background: rgba(255,255,255,0.12);
                border: none; cursor: pointer; width: 48px; height: 60px; border-radius: 12px;
                display: flex; align-items: center; justify-content: center;
            }
            .lightbox .lb-prev { left: 8px; }
            .lightbox .lb-next { right: 8px; }
            .lightbox .lb-info { position: absolute; bottom: 18px; left: 0; right: 0; text-align: center; color: #d4d4d8; font-size: 13px; }

            /* Login */
            .login { background: var(--bloco); border: 1px solid var(--borda); border-radius: 16px; padding: 28px 20px; margin-top: 60px; }
            .login label { display: block; margin: 14px 0 6px; color: var(--cinza); font-size: 13px; }
            .login input {
                width: 100%; padding: 13px; background: var(--bg); border: 1px solid var(--borda);
                border-radius: 10px; color: #fff; font-size: 15px;
            }
            .login .erro { color: var(--vermelho); text-align: center; margin-top: 14px; font-size: 14px; }

            /* Atendimento */
            .chat-msgs { display: flex; flex-direction: column; gap: 8px; margin: 14px 0; }
            .balao { max-width: 85%; padding: 9px 12px; border-radius: 14px; font-size: 14px; white-space: pre-wrap; word-break: break-word; }
            .balao small { display: block; margin-top: 4px; font-size: 11px; color: var(--cinza); text-align: right; white-space: normal; }
            .balao.usuario { align-self: flex-start; background: var(--bloco-2); border: 1px solid var(--borda); }
            .balao.adm { align-self: flex-end; background: rgba(249,115,22,0.18); border: 1px solid var(--laranja); }
            .balao.nova { border-color: var(--amarelo); }
            .chat-form { position: sticky; bottom: 0; display: flex; gap: 8px; align-items: flex-end; padding: 8px 0; background: var(--bg); }
            .chat-form[hidden] { display: none; }
            .chat-form textarea {
                flex: 1; min-width: 0; resize: vertical; padding: 11px 12px; font: inherit; font-size: 15px;
                background: var(--bloco); border: 1px solid var(--borda); border-radius: 12px; color: var(--texto);
            }
            .chat-form textarea:focus { outline: none; border-color: var(--laranja); }
            /* Estatísticas de downloads */
            .dl-periodos { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
            .dl-periodos .btn { min-height: 40px; padding: 8px 12px; font-size: 13px; }
            .dl-tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
            .dl-tile { background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px; padding: 12px 14px; }
            .dl-tile .rot { color: var(--cinza); font-size: 12px; font-weight: 700; }
            .dl-tile .num { font-size: 28px; font-weight: 800; margin-top: 4px; font-variant-numeric: tabular-nums; }
            .dl-tile .sub { color: var(--cinza); font-size: 11px; margin-top: 4px; }
            .dl-tile .chave { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; vertical-align: 0; }
            .dl-bloco { background: var(--bloco); border: 1px solid var(--borda); border-radius: 14px; padding: 12px 14px; margin-bottom: 14px; }
            .dl-bloco h4 { color: var(--laranja); font-size: 13px; font-weight: 800; margin-bottom: 8px; }
            .dl-tab { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
            .dl-tab th, .dl-tab td { padding: 6px 4px; border-bottom: 1px solid var(--borda); text-align: right; }
            .dl-tab th { color: var(--cinza); font-weight: 700; font-size: 11px; }
            .dl-tab th:first-child, .dl-tab td:first-child { text-align: left; }
            .dl-tab tr:last-child td { border-bottom: none; }
            .dl-legenda { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: #e5e7eb; margin-bottom: 6px; }
            .dl-legenda span::before { content: ''; display: inline-block; width: 14px; height: 2px; margin-right: 6px; vertical-align: 3px; background: var(--cor); }
            .dl-grafico { position: relative; }
            .dl-grafico svg { display: block; width: 100%; height: auto; }
            .dl-dica {
                position: absolute; pointer-events: none; background: #0b1020; border: 1px solid var(--borda);
                border-radius: 10px; padding: 8px 10px; font-size: 12px; color: #e5e7eb; white-space: nowrap; display: none;
            }
            .dl-dica b { display: block; margin-bottom: 4px; }
            .dl-nota { color: var(--cinza); font-size: 12px; line-height: 1.5; margin-bottom: 14px; }
            /* Central de notificações */
            .cn-setor { background: var(--bloco); border: 1px solid var(--borda); border-left: 4px solid var(--cor); border-radius: 14px; padding: 14px 16px; margin-bottom: 14px; }
            .cn-setor h3 { font-size: 16px; font-weight: 800; margin-bottom: 4px; }
            .cn-setor .sub { color: var(--cinza); font-size: 12px; margin-bottom: 10px; }
            .cn-setor label { display: block; color: var(--cinza); font-size: 12px; font-weight: 700; margin-bottom: 4px; }
            .cn-setor .busca { margin-bottom: 10px; }
            .cn-setor textarea.busca { min-height: 96px; resize: vertical; font-family: inherit; }
            .cn-cont { color: var(--cinza); font-size: 11px; text-align: right; margin: -6px 0 8px; }
            .cn-ok { color: var(--verde); font-size: 13px; font-weight: 700; margin-top: 8px; }
            .cn-erro { color: var(--vermelho); font-size: 13px; font-weight: 700; margin-top: 8px; }
            .cn-chip { display: inline-block; font-size: 11px; font-weight: 800; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--cor); color: #fff; margin-bottom: 6px; }
        </style>
    </head>
    <body>
        <div id="app"><div class="carregando">Carregando...</div></div>

        <!-- LIGHTBOX (fotos dos trabalhos / documentos) -->
        <div class="lightbox" id="lightbox" onclick="if(event.target===this)fecharLightbox()">
            <button class="lb-fechar" onclick="fecharLightbox()" title="Fechar">&times;</button>
            <button class="lb-nav lb-prev" id="lbPrev" onclick="navLightbox(-1)" title="Anterior">&#8249;</button>
            <img id="lightboxImg" src="" alt="">
            <button class="lb-nav lb-next" id="lbNext" onclick="navLightbox(1)" title="Próxima">&#8250;</button>
            <div class="lb-info" id="lightboxInfo"></div>
        </div>

        <script>
            const API_URL = "/admin/api";
            let token = localStorage.getItem('token');
            let viewAtual = null;
            const app = document.getElementById('app');

            // ---------------------------------------------------------------
            // Utilidades
            // ---------------------------------------------------------------
            function esc(t) {
                return String(t == null ? '' : t).replace(/[&<>"']/g, c => ({
                    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
                }[c]));
            }

            function dataBR(iso) {
                if (!iso) return '—';
                const [a, m, d] = String(iso).slice(0, 10).split('-');
                return `${d}/${m}/${a}`;
            }

            // O backend devolve UTC sem fuso; exibe sempre em Brasília.
            function dataHoraBR(iso) {
                if (!iso) return '—';
                const s = String(iso);
                const d = new Date(/Z$|[+-]\d{2}:?\d{2}$/.test(s) ? s : s + 'Z');
                return d.toLocaleString('pt-BR', {
                    timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit'
                });
            }

            function dinheiro(v) {
                return 'R$ ' + Number(v || 0).toFixed(2).replace('.', ',');
            }

            function estrelas(n) {
                const k = Math.max(0, Math.min(5, Number(n) || 0));
                return '★'.repeat(k) + '☆'.repeat(5 - k);
            }

            const QUEM_AVALIOU = { cliente: 'Cliente', barbearia: 'Proprietário', freelancer: 'Freelancer' };

            async function api(caminho, opcoes = {}) {
                const res = await fetch(API_URL + caminho, {
                    ...opcoes,
                    headers: { 'Authorization': `Bearer ${token}`, ...(opcoes.headers || {}) }
                });
                if (res.status === 401) {
                    sessaoExpirada();
                    throw new Error('sessao');
                }
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    const err = new Error(data.detail || `Erro ${res.status}`);
                    err.status = res.status;
                    throw err;
                }
                return data;
            }

            function linha(ic, titulo, sub, acao, badge, grande) {
                return `
                    <button class="row ${grande ? 'grande' : ''}" onclick="${acao}">
                        <span class="ic">${ic}</span>
                        <span class="txt"><b>${titulo}</b>${sub ? `<small>${sub}</small>` : ''}</span>
                        ${badge ? `<span class="badge">${badge}</span>` : ''}
                        <span class="chev">›</span>
                    </button>`;
            }

            function topo(titulo, sub) {
                return `
                    <div class="topo">
                        <button class="btn-voltar" onclick="voltar()">← VOLTAR</button>
                        <div class="titulo">${titulo}</div>
                        ${sub ? `<div class="titulo-sub" id="tituloSub">${sub}</div>` : '<div class="titulo-sub" id="tituloSub"></div>'}
                    </div>`;
            }

            function erroHtml(err) {
                if (err && err.status === 403) return '<div class="vazio">Apenas o ADM pode ver esta área.</div>';
                return '<div class="vazio">Erro ao carregar. Tente novamente.</div>';
            }

            // ---------------------------------------------------------------
            // Navegação (botão VOLTAR e o voltar do navegador/celular)
            // ---------------------------------------------------------------
            function ir(view, params) {
                history.pushState({ view, params: params || {} }, '');
                render(view, params || {});
                window.scrollTo(0, 0);
            }

            function voltar() {
                if (history.state && history.state.view !== 'home') history.back();
                else render('home', {});
            }

            window.addEventListener('popstate', e => {
                const s = e.state || { view: 'home', params: {} };
                render(s.view, s.params || {});
            });

            const VIEWS = {};
            // Recarrega só os dados da tela de atendimento aberta (socket e ciclo de 5s), sem apagar o que está sendo digitado.
            let atualizarAtendimento = null;

            function render(view, params) {
                viewAtual = view;
                atualizarAtendimento = null;
                (VIEWS[view] || VIEWS.home)(params || {});
            }

            // ---------------------------------------------------------------
            // Login
            // ---------------------------------------------------------------
            function mostrarLogin() {
                app.innerHTML = `
                    <div class="login">
                        <div class="marca" style="text-align:center">Barber<span>Move</span></div>
                        <div class="subtitulo" style="text-align:center">Painel Administrativo</div>
                        <form onsubmit="fazerLogin(event)">
                            <label>Email</label>
                            <input type="email" id="email" required placeholder="admin@barbermove.com">
                            <label>Senha</label>
                            <input type="password" id="senha" required placeholder="••••••••">
                            <button type="submit" class="btn btn-laranja btn-largo" style="margin-top:22px">Entrar</button>
                            <p id="erro" class="erro"></p>
                        </form>
                    </div>`;
            }

            async function fazerLogin(e) {
                e.preventDefault();
                const email = document.getElementById('email').value;
                const senha = document.getElementById('senha').value;
                const erro = document.getElementById('erro');
                try {
                    const formData = new URLSearchParams();
                    formData.append('username', email);
                    formData.append('password', senha);
                    // Tentar login em múltiplos endpoints (admin ou barbearia)
                    const endpoints = ['/api/v1/login/admin/', '/api/v1/login/barbearia/'];
                    for (const endpoint of endpoints) {
                        const res = await fetch(endpoint, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                            body: formData
                        });
                        if (res.ok) {
                            const data = await res.json();
                            localStorage.setItem('token', data.access_token);
                            location.reload();
                            return;
                        }
                    }
                    erro.textContent = 'Email ou senha incorretos, ou sem permissão de admin';
                } catch (err) {
                    erro.textContent = 'Erro ao conectar - verifique se o backend está rodando';
                }
            }

            function sessaoExpirada() {
                // Token invalido/expirado (ex.: sobrou login de barbearia nesse dominio).
                localStorage.removeItem('token');
                token = null;
                mostrarLogin();
            }

            function logout() {
                localStorage.clear();
                window.location.href = '/';
            }

            // ---------------------------------------------------------------
            // 1. Tela principal
            // ---------------------------------------------------------------
            VIEWS.home = async () => {
                app.innerHTML = `
                    <div class="topo-home">
                        <div>
                            <div class="marca">Barber<span>Move</span></div>
                            <div class="subtitulo">Painel Administrativo</div>
                        </div>
                        <button class="btn-sair" onclick="logout()">Sair</button>
                    </div>
                    <div class="resumo" id="resumo"><div class="resumo-linha">Carregando resumo...</div></div>
                    <div class="rows">
                        ${linha('👤', 'FREELANCERS', '', "ir('freelancers')", '', true)}
                        ${linha('🏪', 'PROPRIETÁRIOS', '', "ir('proprietarios')", '', true)}
                        ${linha('👥', 'CLIENTES', '', "ir('clientes')", '', true)}
                        ${linha('💰', 'PAGAMENTOS DE FREELANCERS', '', "ir('pagamentos')", '', true)}
                        ${linha('🤝', 'HISTÓRICO DE CONEXÕES', 'Diárias confirmadas entre proprietários e freelancers', "ir('conexoes')", '', true)}
                        ${linha('📈', 'ESTATÍSTICAS DE DOWNLOADS', 'Acessos, cliques, downloads e instalações do app', "ir('downloads')", '', true)}
                        ${linha('📣', 'CENTRAL DE NOTIFICAÇÕES', 'Enviar aviso para freelancers, proprietários ou clientes', "ir('notificacoesAdm')", '', true)}
                        <div id="linhaAtendimento"></div>
                    </div>`;
                // A linha só aparece para quem o backend reconhece como ADM.
                const carregarLinhaAtendimento = async () => {
                    try {
                        const r = await api('/suporte/resumo');
                        const el = document.getElementById('linhaAtendimento');
                        if (el) el.innerHTML = linha('🎧', 'ATENDIMENTO', 'Mensagens enviadas pelos usuários', "ir('atendimento')", r.total_nao_lidas, true);
                    } catch (_) {}
                };
                atualizarAtendimento = carregarLinhaAtendimento;
                carregarLinhaAtendimento();
                try {
                    const s = await api('/estatisticas');
                    if (viewAtual !== 'home') return;
                    const l = (rotulo, valor, destaque) =>
                        `<div class="resumo-linha"><span>${rotulo}</span><b class="${destaque && valor ? 'destaque' : ''}">${valor}</b></div>`;
                    document.getElementById('resumo').innerHTML =
                        l('Pendentes de aprovação', s.pendentes, true) +
                        l('Freelancers', s.barbeiros) +
                        l('Proprietários', s.barbearias) +
                        l('Clientes', s.clientes) +
                        (s.pagamentos_pendentes == null ? '' : l('Pagamentos pendentes', s.pagamentos_pendentes, true));
                } catch (err) {
                    if (err.message === 'sessao') return;
                    sessaoExpirada();
                }
            };

            // ---------------------------------------------------------------
            // Busca dentro de uma seção (nome / e-mail / barbearia)
            // ---------------------------------------------------------------
            let buscaTimer = null;
            function buscaSecao(tipo, input) {
                clearTimeout(buscaTimer);
                const q = input.value.trim();
                const menu = document.getElementById('menuSecao');
                const res = document.getElementById('resultadoBusca');
                if (q.length < 2) {
                    menu.style.display = '';
                    res.innerHTML = '';
                    return;
                }
                buscaTimer = setTimeout(async () => {
                    menu.style.display = 'none';
                    res.innerHTML = '<div class="carregando">Buscando...</div>';
                    try {
                        const lista = await api(`/lista?tipo=${tipo}&situacao=todos&q=${encodeURIComponent(q)}`);
                        res.innerHTML = lista.length
                            ? `<div class="rows">${lista.map(itemPessoa).join('')}</div>`
                            : '<div class="vazio">Nenhum resultado.</div>';
                    } catch (err) { res.innerHTML = erroHtml(err); }
                }, 300);
            }

            function campoBusca(tipo, placeholder) {
                return `<input class="busca" type="search" placeholder="🔎 ${placeholder}" oninput="buscaSecao('${tipo}', this)">
                        <div id="resultadoBusca"></div>`;
            }

            // ---------------------------------------------------------------
            // 2. Freelancers
            // ---------------------------------------------------------------
            VIEWS.freelancers = async () => {
                app.innerHTML = topo('👤 FREELANCERS') + campoBusca('barbeiro', 'Buscar por nome ou e-mail') + `
                    <div class="rows" id="menuSecao">
                        ${linha('🆕', 'NOVOS FREELANCERS', 'Pendentes de análise', "ir('lista', {tipo:'barbeiro', situacao:'pendente'})", '<span id="qtdNovos"></span>')}
                        ${linha('👤', 'FREELANCERS CADASTRADOS', 'Freelancers aprovados', "ir('lista', {tipo:'barbeiro', situacao:'aprovado'})")}
                        ${linha('🚫', 'FREELANCERS RECUSADOS', 'Cadastros não aprovados', "ir('lista', {tipo:'barbeiro', situacao:'recusado'})")}
                        ${linha('💬', 'AVALIAÇÕES / RECLAMAÇÕES', '', "ir('avaliacoesMenu', {alvo:'freelancer'})")}
                        ${linha('💰', 'PAGAMENTOS', '', "ir('pagamentos')")}
                    </div>`;
                try {
                    const pend = await api('/lista?tipo=barbeiro&situacao=pendente');
                    const el = document.getElementById('qtdNovos');
                    if (el) {
                        if (pend.length) el.textContent = pend.length;
                        else el.parentElement.remove();
                    }
                } catch (_) {}
            };

            // ---------------------------------------------------------------
            // Listas (novos / cadastrados / proprietários / clientes)
            // ---------------------------------------------------------------
            function itemPessoa(u) {
                const verPerfil = `<div class="acoes"><button class="btn btn-laranja" onclick="ir('perfil', {id:${u.id}})">VER PERFIL</button></div>`;
                const status = u.aprovado
                    ? '<p class="status-ok">🟢 Aprovado</p>'
                    : u.recusado
                        ? `<p class="status-ruim">🔴 RECUSADO em ${dataHoraBR(u.recusado_em)}</p>`
                        : '<p class="status-pendente">🟠 Pendente de análise</p>';

                if (u.tipo === 'barbeiro') {
                    const exp = u.tempo_experiencia ? `🕒 ${esc(u.tempo_experiencia)} de profissão` : '🕒 Tempo de profissão não informado';
                    const fotos = u.aprovado ? '' : `<p>📷 ${u.qtd_fotos} foto${u.qtd_fotos === 1 ? '' : 's'} dos trabalhos</p>`;
                    const cadastro = u.aprovado ? '' : `<p>📅 Cadastro: ${dataBR(u.criado_em)}</p>`;
                    const statusFreelancer = (u.aprovado || u.recusado) ? status : '<p class="status-pendente">🟠 EM ANÁLISE</p>';
                    return `<div class="item"><h3>${esc(u.nome)}</h3><p>📧 ${esc(u.email)}</p><p>${exp}</p>${fotos}${cadastro}${statusFreelancer}${verPerfil}</div>`;
                }
                if (u.tipo === 'barbearia') {
                    const b = u.barbearia;
                    const nome = b && b.nome ? b.nome : u.nome;
                    const cadeiras = b ? `<p>🪑 ${b.cadeiras} cadeira${b.cadeiras === 1 ? '' : 's'} cadastrada${b.cadeiras === 1 ? '' : 's'}</p>` : '';
                    return `<div class="item"><h3>${esc(nome)}</h3><p>Proprietário: ${esc(u.nome)}</p>${cadeiras}${u.aprovado ? '' : status}${verPerfil}</div>`;
                }
                return `<div class="item"><h3>${esc(u.nome)}</h3><p>📧 ${esc(u.email)}</p><p>📅 Cadastro: ${dataBR(u.criado_em)}</p>${u.aprovado ? '' : status}${verPerfil}</div>`;
            }

            const TITULOS_LISTA = {
                'barbeiro:pendente': ['🆕 NOVOS FREELANCERS', n => `${n} pendente${n === 1 ? '' : 's'} de análise`, 'Nenhum freelancer aguardando análise.'],
                'barbeiro:recusado': ['🚫 FREELANCERS RECUSADOS', n => `${n} cadastro${n === 1 ? '' : 's'} recusado${n === 1 ? '' : 's'}`, 'Nenhum cadastro recusado.'],
                'barbeiro:aprovado': ['👤 FREELANCERS CADASTRADOS', n => `${n} freelancer${n === 1 ? '' : 's'} aprovado${n === 1 ? '' : 's'}`, 'Nenhum freelancer aprovado.'],
                'barbearia:pendente': ['🆕 PROPRIETÁRIOS PENDENTES', n => `${n} pendente${n === 1 ? '' : 's'} de análise`, 'Nenhum proprietário pendente.'],
                'barbearia:aprovado': ['🏪 PROPRIETÁRIOS CADASTRADOS', n => `${n} proprietário${n === 1 ? '' : 's'}`, 'Nenhum proprietário cadastrado.'],
                'cliente:pendente': ['🆕 CLIENTES PENDENTES', n => `${n} pendente${n === 1 ? '' : 's'}`, 'Nenhum cliente pendente.'],
                'cliente:todos': ['👤 CLIENTES CADASTRADOS', n => `${n} cliente${n === 1 ? '' : 's'}`, 'Nenhum cliente cadastrado.'],
            };

            const BUSCA_LISTA = { barbeiro: 'Buscar por nome ou e-mail', barbearia: 'Buscar por nome, e-mail ou barbearia', cliente: 'Buscar por nome ou e-mail' };

            VIEWS.lista = async (p) => {
                const [titulo, contagem, vazio] = TITULOS_LISTA[`${p.tipo}:${p.situacao}`] || ['LISTA', n => `${n}`, 'Nada aqui.'];
                const comBusca = p.situacao !== 'pendente';
                app.innerHTML = topo(titulo, 'Carregando...') +
                    (comBusca ? `<input class="busca" type="search" placeholder="🔎 ${BUSCA_LISTA[p.tipo]}" oninput="filtrarLista(this.value)">` : '') +
                    '<div class="rows" id="lista"></div>';

                async function carregar(q) {
                    const box = document.getElementById('lista');
                    try {
                        const itens = await api(`/lista?tipo=${p.tipo}&situacao=${p.situacao}&q=${encodeURIComponent(q || '')}`);
                        if (!q) document.getElementById('tituloSub').textContent = contagem(itens.length);
                        box.innerHTML = itens.length ? itens.map(itemPessoa).join('') : `<div class="vazio">${q ? 'Nenhum resultado.' : vazio}</div>`;
                    } catch (err) { box.innerHTML = erroHtml(err); }
                }
                window.filtrarLista = (q) => {
                    clearTimeout(buscaTimer);
                    buscaTimer = setTimeout(() => carregar(q.trim()), 300);
                };
                carregar('');
            };

            // ---------------------------------------------------------------
            // Perfil (freelancer / proprietário / cliente)
            // ---------------------------------------------------------------
            const galerias = {};

            function campo(rotulo, valor) {
                return `<div class="campo"><div class="rotulo">${rotulo}</div><div class="valor">${valor}</div></div>`;
            }

            function blocoFotos(titulo, chave, itens, faltando) {
                if ((!itens || !itens.length) && (!faltando || !faltando.length)) return '';
                galerias[chave] = itens;
                const thumbs = itens.map((it, i) => {
                    const cap = it.descricao ? `<span class="thumb-cap">${esc(it.descricao)}</span>` : '';
                    return `<button class="thumb" onclick="abrirLightbox('${chave}', ${i})"><img src="${esc(it.url)}" alt="${esc(it.descricao || 'Foto')}" loading="lazy">${cap}</button>`;
                }).join('');
                const vazios = (faltando || []).map(l => `<div class="thumb faltando">❌ ${esc(l)}</div>`).join('');
                return `<div class="secao"><div class="secao-titulo">${titulo}</div><div class="thumb-grid">${thumbs}${vazios}</div></div>`;
            }

            function blocoDocumentos(u) {
                const mapa = [['Frente', u.documento_frente], ['Verso', u.documento_verso], ['Selfie', u.selfie]];
                const itens = [], faltando = [];
                mapa.forEach(([rotulo, url]) => { if (url) itens.push({ url, descricao: rotulo }); else faltando.push(rotulo); });
                if (!itens.length) return '';
                return blocoFotos('📄 DOCUMENTOS', 'doc-' + u.id, itens, faltando);
            }

            const STATUS_FATURA = { pago: ['🟢 Pago', 'status-ok'], pendente: ['🟠 Pendente', 'status-pendente'], vencido: ['🔴 Vencido', 'status-ruim'], cancelado: ['⚪ Cancelado', ''] };

            function blocoPagamentosBarbearia(b) {
                if (!b.assinatura && !b.faturas.length) {
                    return `<div class="secao"><div class="secao-titulo">💳 PAGAMENTOS</div><div class="item"><p>Nenhum pagamento registrado ainda.</p></div></div>`;
                }
                const a = b.assinatura;
                const resumo = a ? `
                    <p>Mensalidade: <b style="color:#fff">${dinheiro(a.valor_mensalidade)}</b> · ${a.quantidade_cadeiras} cadeira${a.quantidade_cadeiras === 1 ? '' : 's'}</p>
                    <p>Situação: ${esc(a.status)}${a.proximo_vencimento ? ` · Próximo vencimento: ${dataBR(a.proximo_vencimento)}` : ''}</p>` : '';
                const faturas = b.faturas.length ? b.faturas.map(f => {
                    const [rot, cls] = STATUS_FATURA[f.status] || [esc(f.status), ''];
                    return `<div class="campo"><div class="valor">${esc(f.mes_referencia)} — ${dinheiro(f.valor)}</div>
                        <div class="rotulo" style="font-weight:600;letter-spacing:0">Vence ${dataBR(f.data_vencimento)}${f.data_pagamento ? ` · Pago em ${dataBR(f.data_pagamento)}` : ''} · <span class="${cls}">${rot}</span></div></div>`;
                }).join('') : '<p style="padding:10px 0">Sem histórico de faturas.</p>';
                return `
                    <div class="secao"><div class="secao-titulo">💳 PAGAMENTOS</div>
                        <div class="item">${resumo}
                            <div class="acoes"><button class="btn btn-neutro" onclick="const d=document.getElementById('faturas'); d.hidden=!d.hidden">VER DETALHES</button></div>
                            <div id="faturas" hidden style="margin-top:8px">${faturas}</div>
                        </div>
                    </div>`;
            }

            VIEWS.perfil = async (p) => {
                app.innerHTML = topo('PERFIL') + '<div class="carregando">Carregando...</div>';
                let u;
                try { u = await api(`/usuario/${p.id}`); }
                catch (err) { app.innerHTML = topo('PERFIL') + erroHtml(err); return; }

                const recusado = u.status_analise === 'RECUSADO';
                const pendente = !u.aprovado && !recusado;
                const contato = campo('E-MAIL', esc(u.email)) + campo('TELEFONE', esc(u.telefone || 'Sem telefone'));
                // Recusado: o ADM ainda pode mudar de ideia e aprovar; recusar de novo não faz sentido.
                const decisao = (pendente || recusado) ? `
                    <div class="decisao">
                        <button class="btn btn-verde" onclick="aprovar(${u.id})">APROVAR</button>
                        ${recusado ? '' : `<button class="btn btn-vermelho" onclick="rejeitar(${u.id})">RECUSAR</button>`}
                    </div>` : '';
                const NOMES_EVENTO = { RECUSADO: '🔴 Recusado', NOVA_ANALISE: '🔁 Pediu nova análise', APROVADO: '🟢 Aprovado' };
                const historicoAnalise = (u.historico_analise || []).length ? `
                    <div class="secao"><div class="secao-titulo">🗂️ HISTÓRICO DA ANÁLISE</div><div class="item">
                        ${u.historico_analise.map(h => `<p>${NOMES_EVENTO[h.evento] || esc(h.evento)} · ${dataHoraBR(h.criado_em)}</p>`).join('')}
                    </div></div>` : '';
                const statusRecusado = `<span class="status-ruim">🔴 RECUSADO em ${dataHoraBR(u.recusado_em)}</span>`;
                let corpo = '';

                if (u.tipo === 'barbeiro') {
                    const status = recusado ? statusRecusado : pendente
                        ? '<span class="status-pendente">🟠 EM ANÁLISE</span>'
                        : '<span class="status-ok">🟢 FREELANCER CADASTRADO</span>';
                    const fotos = (u.portfolio || []).filter(f => f && f.url);
                    corpo = `
                        <div class="ficha">
                            ${campo('NOME', esc(u.nome))}
                            ${campo('TEMPO DE PROFISSÃO', u.tempo_experiencia ? '🕒 ' + esc(u.tempo_experiencia) : 'Não informado')}
                            ${campo('STATUS', status)}
                            ${contato}
                            ${campo('CADASTRO', dataBR(u.criado_em))}
                        </div>
                        ${fotos.length ? blocoFotos(`📷 FOTOS DOS TRABALHOS (${fotos.length})`, 'pf-' + u.id, fotos, []) : '<div class="secao"><div class="secao-titulo">📷 FOTOS DOS TRABALHOS</div><div class="item"><p>Nenhuma foto enviada.</p></div></div>'}
                        ${blocoDocumentos(u)}
                        ${historicoAnalise}
                        ${decisao}`;
                } else if (u.tipo === 'barbearia') {
                    const b = u.barbearia;
                    corpo = `
                        <div class="ficha">
                            ${campo('BARBEARIA', esc(b && b.nome ? b.nome : '—'))}
                            ${campo('PROPRIETÁRIO', esc(u.nome))}
                            ${b ? campo('CADEIRAS', `🪑 ${b.cadeiras} cadeira${b.cadeiras === 1 ? '' : 's'} cadastrada${b.cadeiras === 1 ? '' : 's'}`) : ''}
                            ${campo('DATA DA CONTRATAÇÃO', b && b.data_contratacao ? dataBR(b.data_contratacao) : '—')}
                            ${pendente ? campo('STATUS', '<span class="status-pendente">🟠 PENDENTE DE ANÁLISE</span>') : ''}
                            ${recusado ? campo('STATUS', statusRecusado) : ''}
                            ${b && b.endereco ? campo('ENDEREÇO', esc(b.endereco)) : ''}
                            ${contato}
                            ${campo('CADASTRO', dataBR(u.criado_em))}
                        </div>
                        ${b ? blocoPagamentosBarbearia(b) : ''}
                        ${blocoDocumentos(u)}
                        ${decisao}`;
                } else {
                    corpo = `
                        <div class="ficha">
                            ${campo('NOME', esc(u.nome))}
                            ${contato}
                            ${campo('CADASTRO', dataBR(u.criado_em))}
                            ${pendente ? campo('STATUS', '<span class="status-pendente">🟠 PENDENTE</span>') : ''}
                            ${recusado ? campo('STATUS', statusRecusado) : ''}
                        </div>
                        ${historicoAnalise}
                        ${decisao}`;
                }
                app.innerHTML = topo(u.tipo === 'barbearia' ? 'PROPRIETÁRIO' : u.tipo === 'barbeiro' ? 'FREELANCER' : 'CLIENTE') + corpo;
            };

            async function aprovar(usuarioId) {
                if (!confirm('Confirmar aprovação?')) return;
                try {
                    await api(`/aprovar/${usuarioId}`, { method: 'POST' });
                    alert('✅ Aprovado!');
                    voltar();
                } catch (err) {
                    if (err.message !== 'sessao') alert('❌ Erro ao aprovar: ' + err.message);
                }
            }

            async function rejeitar(usuarioId) {
                if (!confirm('Confirmar recusa? O cadastro fica como RECUSADO (nada é apagado) e o freelancer recebe uma notificação no app.')) return;
                try {
                    const r = await api(`/rejeitar/${usuarioId}`, { method: 'POST' });
                    alert(r && r.ja_estava_recusado ? 'Este cadastro já estava recusado.' : '❌ Cadastro recusado. O freelancer foi notificado.');
                    voltar();
                } catch (err) {
                    if (err.message !== 'sessao') alert('❌ Erro ao recusar: ' + err.message);
                }
            }

            // ---------------------------------------------------------------
            // Avaliações / Reclamações
            // ---------------------------------------------------------------
            VIEWS.avaliacoesMenu = (p) => {
                if (p.alvo === 'freelancer') {
                    app.innerHTML = topo('💬 AVALIAÇÕES / RECLAMAÇÕES', 'Freelancers') + `<div class="rows">
                        ${linha('⭐', 'Comentários dos clientes', 'Sobre freelancers', "ir('avaliacoes', {alvo:'freelancer', avaliador:'cliente'})")}
                        ${linha('⭐', 'Comentários dos proprietários', 'Sobre freelancers', "ir('avaliacoes', {alvo:'freelancer', avaliador:'barbearia'})")}
                        ${linha('⚠️', 'Reclamações', 'Relacionadas aos freelancers', "ir('reclamacoes', {alvo:'freelancer', avaliador:'todos', status:'pendente'})")}
                    </div>`;
                } else {
                    app.innerHTML = topo('💬 AVALIAÇÕES / RECLAMAÇÕES', 'Proprietários') + `<div class="rows">
                        ${linha('⭐', 'Comentários dos clientes', 'Sobre proprietários', "ir('avaliacoes', {alvo:'barbearia', avaliador:'cliente'})")}
                        ${linha('⭐', 'Comentários dos freelancers', 'Sobre proprietários', "ir('avaliacoes', {alvo:'barbearia', avaliador:'freelancer'})")}
                        ${linha('⚠️', 'Reclamações', 'Relacionadas aos proprietários', "ir('reclamacoes', {alvo:'barbearia', avaliador:'todos', status:'pendente'})")}
                    </div>`;
                }
            };

            function itemAvaliacao(a, comAcao) {
                const status = a.status === 'resolvida'
                    ? '<p class="status-ok">🟢 Resolvida</p>'
                    : '<p class="status-ruim">🔴 Pendente</p>';
                const acao = comAcao && a.status !== 'resolvida'
                    ? `<div class="acoes"><button class="btn btn-verde" onclick="resolverReclamacao('${a.alvo}', ${a.id})">MARCAR COMO RESOLVIDA</button></div>` : '';
                return `
                    <div class="item">
                        <h3>${esc(a.avaliador_nome || '—')} <span style="color:var(--cinza);font-weight:600;font-size:12px">(${QUEM_AVALIOU[a.tipo_avaliador] || esc(a.tipo_avaliador)})</span></h3>
                        <p>Sobre: <b style="color:#fff">${esc(a.sobre_nome)}</b></p>
                        <p>📅 ${dataBR(a.criado_em)} · <span class="estrelas">${estrelas(a.nota)}</span></p>
                        <p class="texto">${a.comentario ? esc(a.comentario) : '<i style="color:var(--cinza)">(sem comentário)</i>'}</p>
                        ${comAcao ? status : ''}
                        ${acao}
                    </div>`;
            }

            const TITULO_AVALIACOES = {
                'freelancer:cliente': ['⭐ CLIENTES SOBRE FREELANCERS'],
                'freelancer:barbearia': ['⭐ PROPRIETÁRIOS SOBRE FREELANCERS'],
                'barbearia:cliente': ['⭐ CLIENTES SOBRE PROPRIETÁRIOS'],
                'barbearia:freelancer': ['⭐ FREELANCERS SOBRE PROPRIETÁRIOS'],
                'todos:cliente': ['⭐ COMENTÁRIOS DOS CLIENTES'],
            };

            VIEWS.avaliacoes = async (p) => {
                const [titulo] = TITULO_AVALIACOES[`${p.alvo}:${p.avaliador}`] || ['⭐ COMENTÁRIOS'];
                app.innerHTML = topo(titulo) + '<div class="rows" id="lista"><div class="carregando">Carregando...</div></div>';
                const box = document.getElementById('lista');
                try {
                    const itens = await api(`/avaliacoes?alvo=${p.alvo}&avaliador=${p.avaliador}`);
                    document.getElementById('tituloSub').textContent = `${itens.length} comentário${itens.length === 1 ? '' : 's'}`;
                    box.innerHTML = itens.length ? itens.map(a => itemAvaliacao(a, false)).join('') : '<div class="vazio">Nenhum comentário ainda.</div>';
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            const TITULO_RECLAMACOES = {
                freelancer: '⚠️ RECLAMAÇÕES — FREELANCERS',
                barbearia: '⚠️ RECLAMAÇÕES — PROPRIETÁRIOS',
                todos: '💬 RECLAMAÇÕES DOS CLIENTES',
            };

            VIEWS.reclamacoes = async (p) => {
                const status = p.status || 'pendente';
                const trocar = (s) => `history.replaceState({view:'reclamacoes', params:{alvo:'${p.alvo}', avaliador:'${p.avaliador}', status:'${s}'}}, ''); render('reclamacoes', history.state.params)`;
                app.innerHTML = topo(TITULO_RECLAMACOES[p.alvo] || '⚠️ RECLAMAÇÕES', 'Avaliações de 1 ou 2 estrelas') + `
                    <div class="segmento">
                        <button class="${status === 'pendente' ? 'ativo' : ''}" onclick="${trocar('pendente')}">🔴 Pendentes</button>
                        <button class="${status === 'resolvida' ? 'ativo' : ''}" onclick="${trocar('resolvida')}">🟢 Resolvidas</button>
                    </div>
                    <div class="rows" id="lista"><div class="carregando">Carregando...</div></div>`;
                const box = document.getElementById('lista');
                try {
                    const itens = await api(`/avaliacoes?alvo=${p.alvo}&avaliador=${p.avaliador}&reclamacoes=true&status_reclamacao=${status}`);
                    box.innerHTML = itens.length
                        ? itens.map(a => itemAvaliacao(a, true)).join('')
                        : `<div class="vazio">${status === 'pendente' ? 'Nenhuma reclamação pendente.' : 'Nenhuma reclamação resolvida.'}</div>`;
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            async function resolverReclamacao(alvo, id) {
                if (!confirm('Marcar esta reclamação como resolvida?')) return;
                try {
                    await api(`/avaliacoes/${alvo}/${id}/resolver`, { method: 'POST' });
                    render('reclamacoes', history.state.params);
                } catch (err) {
                    if (err.message !== 'sessao') alert('❌ ' + err.message);
                }
            }

            // ---------------------------------------------------------------
            // Pagamentos de freelancers
            // ---------------------------------------------------------------
            VIEWS.pagamentos = async () => {
                app.innerHTML = topo('💰 PAGAMENTOS DE FREELANCERS') + `<div class="rows">
                    ${linha('🔴', 'PAGAMENTOS PENDENTES', '', "ir('pagamentosLista', {status:'pendentes'})", '<span id="qtdPag"></span>')}
                    ${linha('🟢', 'PAGAMENTOS CONFIRMADOS', '', "ir('pagamentosLista', {status:'confirmados'})")}
                </div>`;
                try {
                    const lista = await api('/pagamentos-diarios');
                    const el = document.getElementById('qtdPag');
                    if (el) {
                        if (lista.length) el.textContent = lista.length;
                        else el.parentElement.remove();
                    }
                } catch (_) {
                    const el = document.getElementById('qtdPag');
                    if (el) el.parentElement.remove();
                }
            };

            const STATUS_PAG = {
                aguardando_confirmacao: ['⏳ Aguardando confirmação', 'var(--amarelo)'],
                recusado: ['❌ Não confirmado', 'var(--vermelho)'],
                pendente: ['• Não pago', 'var(--cinza)'],
                confirmado: ['✅ Confirmado', 'var(--verde)'],
            };

            VIEWS.pagamentosLista = async (p) => {
                const confirmados = p.status === 'confirmados';
                app.innerHTML = topo(confirmados ? '🟢 PAGAMENTOS CONFIRMADOS' : '🔴 PAGAMENTOS PENDENTES') +
                    '<div class="rows" id="lista"><div class="carregando">Carregando...</div></div>';
                const box = document.getElementById('lista');
                try {
                    const lista = await api(confirmados ? '/pagamentos-diarios/confirmados' : '/pagamentos-diarios');
                    document.getElementById('tituloSub').textContent = `${lista.length} pagamento${lista.length === 1 ? '' : 's'}`;
                    if (!lista.length) {
                        box.innerHTML = `<div class="vazio">${confirmados ? 'Nenhum pagamento confirmado ainda.' : 'Nenhum pagamento pendente!'}</div>`;
                        return;
                    }
                    box.innerHTML = lista.map(f => {
                        const [rotulo, cor] = STATUS_PAG[f.status] || [f.status, 'var(--cinza)'];
                        const botoes = confirmados ? '' : `
                            <div class="acoes" style="flex-direction:column">
                                <button class="btn btn-verde btn-largo" onclick="decidirPagamento(${f.id}, true)">SIM — PAGAMENTO CONFIRMADO</button>
                                ${f.status !== 'recusado' ? `<button class="btn btn-vermelho btn-largo" onclick="decidirPagamento(${f.id}, false)">NÃO — PAGAMENTO NÃO CONFIRMADO</button>` : ''}
                            </div>`;
                        return `
                            <div class="item">
                                <h3>${esc(f.freelancer_nome || ('#' + f.freelancer_id))}</h3>
                                <p>💵 Valor: <b style="color:#fff">${dinheiro(f.valor_devido)}</b></p>
                                <p>📅 Data: ${dataBR(f.data_referencia)}</p>
                                <p style="color:${cor};font-weight:800">${rotulo}${f.bloqueado ? ' · 🔒 Bloqueado (OFFLINE)' : ''}</p>
                                ${confirmados && f.decidido_em ? `<p>Confirmado em ${dataBR(f.decidido_em)}</p>` : ''}
                                ${botoes}
                            </div>`;
                    }).join('');
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            async function decidirPagamento(id, confirmado) {
                const msg = confirmado
                    ? 'Confirmar o recebimento deste pagamento? O freelancer volta a poder escolher o status.'
                    : 'Marcar como NÃO confirmado? O freelancer continua bloqueado (OFFLINE).';
                if (!confirm(msg)) return;
                try {
                    const data = await api(`/pagamentos-diarios/${id}/${confirmado ? 'confirmar' : 'recusar'}`, { method: 'POST' });
                    if (confirmado) {
                        alert(data.freelancer_bloqueado
                            ? '✅ Pagamento confirmado. O freelancer ainda tem outro pagamento em aberto.'
                            : '✅ Pagamento confirmado. Freelancer liberado.');
                    } else {
                        alert('❌ Pagamento marcado como não confirmado.');
                    }
                } catch (err) {
                    if (err.message !== 'sessao') alert('❌ ' + (err.message || 'Erro ao registrar decisão'));
                }
                render('pagamentosLista', { status: 'pendentes' });
            }

            // ---------------------------------------------------------------
            // Proprietários
            // ---------------------------------------------------------------
            VIEWS.proprietarios = async () => {
                app.innerHTML = topo('🏪 PROPRIETÁRIOS') + campoBusca('barbearia', 'Buscar por nome, e-mail ou barbearia') + `
                    <div class="rows" id="menuSecao">
                        <span id="linhaPendentesProp"></span>
                        ${linha('🏪', 'PROPRIETÁRIOS CADASTRADOS', '', "ir('lista', {tipo:'barbearia', situacao:'aprovado'})")}
                        ${linha('💳', 'CADEIRAS / PAGAMENTOS', '', "ir('cadeiras')")}
                        ${linha('💬', 'AVALIAÇÕES / RECLAMAÇÕES', '', "ir('avaliacoesMenu', {alvo:'barbearia'})")}
                        ${linha('🪑', 'SELEÇÕES DE DIÁRIA', 'Cancelamentos de seleção e histórico', "ir('selecoes', {tipo:'CANCELADO_PELO_PROPRIETARIO'})")}
                    </div>`;
                // Fluxo de pendentes só aparece se existir alguém aguardando análise.
                try {
                    const pend = await api('/lista?tipo=barbearia&situacao=pendente');
                    const el = document.getElementById('linhaPendentesProp');
                    if (el && pend.length) {
                        el.outerHTML = linha('🆕', 'NOVOS PROPRIETÁRIOS', 'Pendentes de análise', "ir('lista', {tipo:'barbearia', situacao:'pendente'})", pend.length);
                    }
                } catch (_) {}
            };

            // Histórico das seleções de diária (só leitura): /api/vagas/eventos-selecao.
            const EVENTO_SELECAO = {
                SELECIONADO: ['Selecionado pelo proprietário', 'var(--cinza)'],
                CONFIRMADO: ['Diária confirmada pelo freelancer', '#22c55e'],
                RECUSADO_PELO_FREELANCER: ['Recusada pelo freelancer', 'var(--cinza)'],
                CANCELADO_PELO_PROPRIETARIO: ['Seleção cancelada pelo proprietário', '#ef4444'],
                DESISTENCIA_PELO_FREELANCER: ['Desistência do freelancer', '#f97316'],
            };
            const ESTADO_VAGA = {
                disponivel: 'Aberta',
                aguardando_confirmacao: 'Selecionado, sem confirmar',
                aguardando_desbloqueio: 'Confirmada, aguardando chegada',
                ocupada_por_barbeiro: 'Freelancer já na barbearia',
                cancelada: 'Cancelada',
            };

            VIEWS.selecoes = async (p) => {
                const soCancel = p.tipo === 'CANCELADO_PELO_PROPRIETARIO';
                app.innerHTML = topo('🪑 SELEÇÕES DE DIÁRIA') + `
                    <div class="acoes" style="margin-bottom:12px">
                        <button class="btn ${soCancel ? 'btn-laranja' : 'btn-neutro'}" onclick="render('selecoes', {tipo:'CANCELADO_PELO_PROPRIETARIO'})">CANCELAMENTOS</button>
                        <button class="btn ${soCancel ? 'btn-neutro' : 'btn-laranja'}" onclick="render('selecoes', {})">TODOS OS EVENTOS</button>
                    </div>
                    <div class="rows" id="lista"><div class="carregando">Carregando...</div></div>`;
                const box = document.getElementById('lista');
                try {
                    const lista = await api('/vagas/eventos-selecao' + (soCancel ? '?tipo=CANCELADO_PELO_PROPRIETARIO' : ''));
                    document.getElementById('tituloSub').textContent = `${lista.length} registro${lista.length === 1 ? '' : 's'}`;
                    if (!lista.length) {
                        box.innerHTML = `<div class="vazio">${soCancel ? 'Nenhuma seleção cancelada.' : 'Nenhum evento registrado.'}</div>`;
                        return;
                    }
                    box.innerHTML = lista.map(e => {
                        const [rotulo, cor] = EVENTO_SELECAO[e.tipo] || [e.tipo, 'var(--cinza)'];
                        const cadeira = e.cadeira_numero ? `Cadeira ${e.cadeira_numero}` : `Vaga #${e.vaga_id}`;
                        return `
                            <div class="item">
                                <h3>${esc(e.barbearia_nome || ('Barbearia #' + e.barbearia_id))}</h3>
                                <p style="color:${cor};font-weight:800">${rotulo}</p>
                                <p>🪑 ${cadeira} · diária de ${dataBR(e.dia_diaria)}</p>
                                <p>👤 Freelancer: ${esc(e.freelancer_nome || (e.freelancer_id ? '#' + e.freelancer_id : '—'))}</p>
                                <p>✍️ Feito por: ${esc(e.autor_nome || ('#' + e.autor_id))}</p>
                                <p>📍 Estado no momento: ${esc(ESTADO_VAGA[e.estado_anterior] || e.estado_anterior || '—')}</p>
                                ${e.motivo_texto ? `<p>📝 Motivo: ${esc(e.motivo_texto)}</p>` : ''}
                                ${e.tipo === 'CANCELADO_PELO_PROPRIETARIO'
                                    ? `<p>💳 Crédito: ${e.credito_devolvido ? dinheiro(e.credito_devolvido) + ' devolvido' : 'não consumido (nada a devolver)'}</p>`
                                    : ''}
                                <p>🕒 ${dataHoraBR(e.criado_em)}</p>
                            </div>`;
                    }).join('');
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            // ---------------------------------------------------------------
            // Histórico de conexões (diárias confirmadas): /api/conexoes. Só leitura.
            // Atualiza sozinho a cada 5 s (mesmo ciclo do atendimento) sem apagar os filtros.
            // ---------------------------------------------------------------
            const STATUS_CONEXAO = {
                CONFIRMADA: ['Diária confirmada', '#22c55e'],
                CANCELADA_PELO_PROPRIETARIO: ['Cancelada pelo proprietário', '#ef4444'],
                CANCELADA_PELO_FREELANCER: ['Cancelada pelo freelancer', '#f97316'],
                ENCERRADA_SEM_CHEGADA: ['Encerrada (freelancer indisponível no desbloqueio)', 'var(--cinza)'],
            };
            const filtroConexoes = { barbearia: '', freelancer: '', de: '', ate: '', status: '' };
            let maiorConexaoVista = 0;

            function partesSP(iso) {
                if (!iso) return ['—', '—'];
                const s = String(iso);
                const d = new Date(/Z$|[+-]\d{2}:?\d{2}$/.test(s) ? s : s + 'Z');
                return [
                    d.toLocaleDateString('pt-BR', { timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', year: 'numeric' }),
                    d.toLocaleTimeString('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' }),
                ];
            }

            let conexoesTimer = null;
            function filtrarConexoes(campo, valor) {
                filtroConexoes[campo] = valor;
                clearTimeout(conexoesTimer);
                conexoesTimer = setTimeout(() => { if (atualizarAtendimento) atualizarAtendimento().catch(() => {}); }, 300);
            }

            function limparFiltrosConexoes() {
                Object.keys(filtroConexoes).forEach(k => { filtroConexoes[k] = ''; });
                render('conexoes', {});
            }

            VIEWS.conexoes = async () => {
                const f = filtroConexoes;
                app.innerHTML = topo('🤝 HISTÓRICO DE CONEXÕES') + `
                    <input class="busca" type="search" placeholder="🔎 Nome da barbearia" value="${esc(f.barbearia)}" oninput="filtrarConexoes('barbearia', this.value.trim())">
                    <input class="busca" type="search" placeholder="🔎 Nome do freelancer" value="${esc(f.freelancer)}" oninput="filtrarConexoes('freelancer', this.value.trim())">
                    <div class="segmento">
                        <label style="color:var(--cinza);font-size:12px">Confirmadas de
                            <input class="busca" type="date" value="${esc(f.de)}" onchange="filtrarConexoes('de', this.value)" style="margin:4px 0 0"></label>
                        <label style="color:var(--cinza);font-size:12px">até
                            <input class="busca" type="date" value="${esc(f.ate)}" onchange="filtrarConexoes('ate', this.value)" style="margin:4px 0 0"></label>
                    </div>
                    <div class="acoes" id="filtroStatus" style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px"></div>
                    <div class="rows" id="lista"><div class="carregando">Carregando...</div></div>`;

                const carregar = async () => {
                    const params = new URLSearchParams();
                    Object.entries(filtroConexoes).forEach(([k, v]) => { if (v) params.set(k, v); });
                    const dados = await api('/conexoes' + (params.toString() ? '?' + params : ''));
                    const box = document.getElementById('lista');
                    if (!box || atualizarAtendimento !== carregar) return;

                    const c = dados.contagem || {};
                    const total = Object.values(c).reduce((a, b) => a + b, 0);
                    const botao = (valor, rotulo, n) =>
                        `<button class="btn ${filtroConexoes.status === valor ? 'btn-laranja' : 'btn-neutro'}" onclick="filtroConexoes.status='${valor}'; atualizarAtendimento && atualizarAtendimento()">${rotulo} (${n || 0})</button>`;
                    document.getElementById('filtroStatus').innerHTML =
                        botao('', 'TODAS', total) +
                        Object.entries(STATUS_CONEXAO).map(([k, [r]]) => botao(k, r.toUpperCase().replace(/ \(.*\)/, ''), c[k])).join('');

                    const lista = dados.itens || [];
                    document.getElementById('tituloSub').textContent = `${lista.length} conex${lista.length === 1 ? 'ão' : 'ões'}`;
                    if (!lista.length) {
                        box.innerHTML = '<div class="vazio">Nenhuma conexão encontrada.</div>';
                        return;
                    }
                    const novaDesde = maiorConexaoVista;
                    maiorConexaoVista = Math.max(maiorConexaoVista, ...lista.map(x => x.id));
                    box.innerHTML = lista.map(x => {
                        const [rotulo, cor] = STATUS_CONEXAO[x.status] || [x.status, 'var(--cinza)'];
                        const [dataConf, horaConf] = partesSP(x.confirmada_em);
                        const nova = novaDesde && x.id > novaDesde;
                        const vaga = `Vaga #${x.vaga_id}` + (x.cadeira_numero ? ` · Cadeira ${x.cadeira_numero}` : '')
                            + (x.dia_diaria ? ` · diária de ${dataBR(x.dia_diaria)}` : '');
                        let fim = '';
                        if (x.cancelada_em) {
                            const [d, h] = partesSP(x.cancelada_em);
                            fim = `<p>⛔ ${x.status === 'ENCERRADA_SEM_CHEGADA' ? 'Encerrada' : 'Cancelada'} em ${d} às ${h}</p>`
                                + (x.motivo_cancelamento ? `<p>📝 Motivo: ${esc(x.motivo_cancelamento)}</p>` : '');
                        }
                        const chegada = x.chegada_em ? (() => { const [d, h] = partesSP(x.chegada_em); return `<p>📍 Freelancer chegou em ${d} às ${h}</p>`; })() : '';
                        return `
                            <div class="item" style="${nova ? 'border-color:var(--laranja)' : ''}">
                                <h3>${nova ? '🆕 ' : ''}${esc(x.barbearia_nome || ('Barbearia #' + x.barbearia_id))}</h3>
                                <p style="color:${cor};font-weight:800">STATUS: ${rotulo}</p>
                                <p>🏪 Proprietário: <b style="color:#fff">${esc(x.proprietario_nome || '—')}</b> · ID ${x.proprietario_id ?? '—'}</p>
                                <p>👤 Freelancer: <b style="color:#fff">${esc(x.freelancer_nome || '—')}</b> · ID ${x.freelancer_id}</p>
                                <p>🪑 ${vaga}</p>
                                <p>📅 Confirmada em ${dataConf} às ${horaConf}</p>
                                ${chegada}
                                ${fim}
                                <p style="font-size:11px">Conexão #${x.id} · Barbearia ID ${x.barbearia_id ?? '—'}</p>
                                <div class="acoes">
                                    ${x.proprietario_id ? `<button class="btn btn-neutro" onclick="ir('perfil', {id:${x.proprietario_id}})">VER PROPRIETÁRIO</button>` : ''}
                                    <button class="btn btn-neutro" onclick="ir('perfil', {id:${x.freelancer_id}})">VER FREELANCER</button>
                                </div>
                            </div>`;
                    }).join('');
                };
                atualizarAtendimento = carregar;
                try { await carregar(); } catch (err) {
                    const box = document.getElementById('lista');
                    if (box) box.innerHTML = erroHtml(err);
                }
            };

            // ---------------------------------------------------------------
            // Estatísticas de downloads: /api/downloads/*. Só leitura, só ADM.
            // Dias contados no fuso de São Paulo (o backend já agrupa por dia_sp).
            // ---------------------------------------------------------------
            const DL_TIPOS = {
                acesso_pagina: { rotulo: 'Acessos à página de instalação', curto: 'Acessos', explica: 'Abriram /baixar. Não é download.' },
                clique_download: { rotulo: 'Cliques no botão de download', curto: 'Cliques', cor: '#338ced', explica: 'Tocaram em "Baixar para Android".' },
                download_iniciado: { rotulo: 'Downloads de APK iniciados', curto: 'Downloads', cor: '#e76624', explica: 'O servidor começou a enviar o APK. Não garante que terminou nem que instalou.' },
                instalacao_confirmada: { rotulo: 'Instalações confirmadas', curto: 'Instalações', cor: '#00a888', explica: '1ª abertura do app instalado no aparelho (APK ou atalho/PWA).' },
            };
            const DL_ORIGENS = { grupo: 'Grupos (WhatsApp/Telegram)', marketplace: 'Marketplace', redes_sociais: 'Redes sociais', link_direto: 'Link direto', outros: 'Outros sites' };
            const DL_PLATAFORMAS = { android: 'Android', iphone: 'iPhone/iPad', computador: 'Computador', outro: 'Outro' };
            const DL_PERIODOS = [['hoje', 'HOJE'], ['ontem', 'ONTEM'], ['7d', '7 DIAS'], ['30d', '30 DIAS'], ['personalizado', 'PERSONALIZADO']];
            const filtroDownloads = { periodo: '7d', de: '', ate: '', tipo: '', limite: 50 };
            const fmtN = n => Number(n || 0).toLocaleString('pt-BR');

            function periodoDownloads(p) {
                filtroDownloads.periodo = p;
                filtroDownloads.limite = 50;
                render('downloads', {});
            }

            function paramsDownloads(extra) {
                const p = new URLSearchParams({ periodo: filtroDownloads.periodo });
                if (filtroDownloads.periodo === 'personalizado') {
                    p.set('de', filtroDownloads.de);
                    p.set('ate', filtroDownloads.ate);
                }
                Object.entries(extra || {}).forEach(([k, v]) => { if (v) p.set(k, v); });
                return p.toString();
            }

            function graficoDownloads(serie) {
                const series = ['clique_download', 'download_iniciado', 'instalacao_confirmada'];
                const L = 34, R = 10, T = 10, B = 26, W = 640, H = 220;
                const n = serie.length;
                const maxV = Math.max(1, ...serie.flatMap(d => series.map(s => d[s])));
                const passo = maxV <= 5 ? 1 : Math.ceil(maxV / 4 / Math.pow(10, Math.floor(Math.log10(maxV / 4)))) * Math.pow(10, Math.floor(Math.log10(maxV / 4)));
                const topo = Math.ceil(maxV / passo) * passo;
                const x = i => n === 1 ? (L + (W - R)) / 2 : L + i * (W - L - R) / (n - 1);
                const y = v => T + (H - T - B) * (1 - v / topo);
                let g = '';
                for (let v = 0; v <= topo; v += passo) {
                    g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#22304f" stroke-width="1"/>`
                        + `<text x="${L - 6}" y="${y(v) + 4}" fill="#9ca3af" font-size="11" text-anchor="end">${v}</text>`;
                }
                const cada = Math.max(1, Math.ceil(n / 7));
                serie.forEach((d, i) => {
                    if (i % cada === 0 || i === n - 1) g += `<text x="${x(i)}" y="${H - 8}" fill="#9ca3af" font-size="11" text-anchor="${i === n - 1 && n > 1 ? 'end' : i === 0 && n > 1 ? 'start' : 'middle'}">${d.dia.slice(8, 10)}/${d.dia.slice(5, 7)}</text>`;
                });
                series.forEach(s => {
                    const cor = DL_TIPOS[s].cor;
                    if (n > 1) g += `<polyline fill="none" stroke="${cor}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="${serie.map((d, i) => x(i) + ',' + y(d[s])).join(' ')}"/>`;
                    if (n <= 31) serie.forEach((d, i) => { g += `<circle cx="${x(i)}" cy="${y(d[s])}" r="4" fill="${cor}" stroke="#121a2e" stroke-width="2"/>`; });
                });
                g += `<line id="dlCruz" x1="0" x2="0" y1="${T}" y2="${H - B}" stroke="#9ca3af" stroke-width="1" stroke-dasharray="3 3" visibility="hidden"/>`;
                g += `<rect id="dlAlvo" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent"/>`;
                const legenda = series.map(s => `<span style="--cor:${DL_TIPOS[s].cor}">${DL_TIPOS[s].curto}</span>`).join('');
                return {
                    html: `<div class="dl-legenda">${legenda}</div><div class="dl-grafico" id="dlGrafico">
                        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Evolução diária de cliques, downloads e instalações">${g}</svg>
                        <div class="dl-dica" id="dlDica"></div></div>`,
                    ligar() {
                        const alvo = document.getElementById('dlAlvo');
                        const svg = alvo && alvo.ownerSVGElement;
                        if (!svg) return;
                        const cruz = document.getElementById('dlCruz'), dica = document.getElementById('dlDica'), caixa = document.getElementById('dlGrafico');
                        const mover = ev => {
                            const pt = ev.touches ? ev.touches[0] : ev;
                            const r = svg.getBoundingClientRect();
                            const vx = (pt.clientX - r.left) * W / r.width;
                            const i = n === 1 ? 0 : Math.max(0, Math.min(n - 1, Math.round((vx - L) / ((W - L - R) / (n - 1)))));
                            const d = serie[i];
                            cruz.setAttribute('x1', x(i)); cruz.setAttribute('x2', x(i)); cruz.setAttribute('visibility', 'visible');
                            dica.innerHTML = `<b>${dataBR(d.dia)}</b>` + series.map(s => `<div><span style="color:${DL_TIPOS[s].cor}">●</span> ${DL_TIPOS[s].curto}: <b style="display:inline">${fmtN(d[s])}</b></div>`).join('')
                                + `<div style="color:#9ca3af">Acessos à página: ${fmtN(d.acesso_pagina)}</div>`;
                            dica.style.display = 'block';
                            const px = x(i) * r.width / W;
                            dica.style.left = Math.max(0, Math.min(r.width - dica.offsetWidth, px - dica.offsetWidth / 2)) + 'px';
                            dica.style.top = '0px';
                        };
                        const sair = () => { cruz.setAttribute('visibility', 'hidden'); dica.style.display = 'none'; };
                        alvo.addEventListener('mousemove', mover);
                        alvo.addEventListener('touchstart', mover, { passive: true });
                        alvo.addEventListener('touchmove', mover, { passive: true });
                        alvo.addEventListener('mouseleave', sair);
                        caixa.addEventListener('touchend', () => setTimeout(sair, 1800));
                    },
                };
            }

            function tabelaPorDimensao(titulo, dados, nomes) {
                const linhas = Object.entries(dados).filter(([, v]) => Object.values(v).some(Boolean));
                if (!linhas.length) return '';
                return `<div class="dl-bloco"><h4>${titulo}</h4><table class="dl-tab"><tr><th></th><th>Acessos</th><th>Cliques</th><th>Downloads</th><th>Instalações</th></tr>`
                    + linhas.map(([k, v]) => `<tr><td>${esc(nomes[k] || k)}</td><td>${fmtN(v.acesso_pagina)}</td><td>${fmtN(v.clique_download)}</td><td>${fmtN(v.download_iniciado)}</td><td>${fmtN(v.instalacao_confirmada)}</td></tr>`).join('')
                    + '</table></div>';
            }

            VIEWS.downloads = async () => {
                const f = filtroDownloads;
                app.innerHTML = topo('📈 ESTATÍSTICAS DE DOWNLOADS') + `
                    <div class="dl-periodos">${DL_PERIODOS.map(([v, r]) =>
                        `<button class="btn ${f.periodo === v ? 'btn-laranja' : 'btn-neutro'}" onclick="periodoDownloads('${v}')">${r}</button>`).join('')}</div>
                    ${f.periodo === 'personalizado' ? `
                    <div class="segmento">
                        <label style="color:var(--cinza);font-size:12px">De
                            <input class="busca" type="date" value="${esc(f.de)}" onchange="filtroDownloads.de=this.value; if (filtroDownloads.de && filtroDownloads.ate) render('downloads', {})" style="margin:4px 0 0"></label>
                        <label style="color:var(--cinza);font-size:12px">Até
                            <input class="busca" type="date" value="${esc(f.ate)}" onchange="filtroDownloads.ate=this.value; if (filtroDownloads.de && filtroDownloads.ate) render('downloads', {})" style="margin:4px 0 0"></label>
                    </div>` : ''}
                    <div id="dlCorpo"><div class="carregando">Carregando...</div></div>`;
                const box = document.getElementById('dlCorpo');
                if (f.periodo === 'personalizado' && !(f.de && f.ate)) {
                    box.innerHTML = '<div class="vazio">Escolha as datas de início e fim.</div>';
                    return;
                }
                try {
                    const [r, ev] = await Promise.all([
                        api('/downloads/resumo?' + paramsDownloads()),
                        api('/downloads/eventos?' + paramsDownloads({ tipo: f.tipo, limite: f.limite })),
                    ]);
                    if (viewAtual !== 'downloads') return;
                    const per = r.periodo.de === r.periodo.ate ? dataBR(r.periodo.de) : `${dataBR(r.periodo.de)} a ${dataBR(r.periodo.ate)}`;
                    document.getElementById('tituloSub').textContent = `Período: ${per} (horário de Brasília)`;

                    const tiles = Object.entries(DL_TIPOS).map(([k, t]) => `
                        <div class="dl-tile">
                            <div class="rot">${t.cor ? `<span class="chave" style="background:${t.cor}"></span>` : ''}${t.rotulo}</div>
                            <div class="num">${fmtN(r.totais[k])}</div>
                            <div class="sub">Total desde o início: ${fmtN(r.totais_gerais[k])}</div>
                        </div>`).join('');

                    const dif = (h, o) => {
                        const d = h - o;
                        const pct = o ? ` (${d > 0 ? '+' : ''}${Math.round(d / o * 100)}%)` : '';
                        return `${d > 0 ? '▲ +' : d < 0 ? '▼ ' : ''}${fmtN(d)}${pct}`;
                    };
                    const comparacao = `<div class="dl-bloco"><h4>ONTEM × HOJE</h4><table class="dl-tab">
                        <tr><th></th><th>Ontem</th><th>Hoje (até agora)</th><th>Diferença</th></tr>
                        ${Object.entries(DL_TIPOS).map(([k, t]) => `<tr><td>${t.curto}</td><td>${fmtN(r.ontem[k])}</td><td>${fmtN(r.hoje[k])}</td><td>${dif(r.hoje[k], r.ontem[k])}</td></tr>`).join('')}
                        </table>
                        <p class="dl-nota" style="margin:8px 0 0">Downloads hoje: <b style="color:#fff">${fmtN(r.hoje.download_iniciado)}</b> · Downloads ontem: <b style="color:#fff">${fmtN(r.ontem.download_iniciado)}</b></p></div>`;

                    const g = graficoDownloads(r.serie);
                    const tabelaDias = `<table class="dl-tab"><tr><th>Dia</th><th>Acessos</th><th>Cliques</th><th>Downloads</th><th>Instalações</th></tr>`
                        + r.serie.slice().reverse().map(d => `<tr><td>${dataBR(d.dia)}</td><td>${fmtN(d.acesso_pagina)}</td><td>${fmtN(d.clique_download)}</td><td>${fmtN(d.download_iniciado)}</td><td>${fmtN(d.instalacao_confirmada)}</td></tr>`).join('')
                        + '</table>';

                    const meio = r.instalacoes_por_meio || {};
                    const desde = r.registro_desde ? partesSP(r.registro_desde) : null;

                    const filtroTipo = `<div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px">`
                        + [['', 'TODOS'], ...Object.entries(DL_TIPOS).map(([k, t]) => [k, t.curto.toUpperCase()])].map(([k, rot]) =>
                            `<button class="btn ${f.tipo === k ? 'btn-laranja' : 'btn-neutro'}" style="min-height:36px;padding:6px 10px;font-size:12px" onclick="filtroDownloads.tipo='${k}'; filtroDownloads.limite=50; render('downloads', {})">${rot}</button>`).join('')
                        + '</div>';
                    const eventos = (ev.itens || []).map(e => {
                        const [d, h] = partesSP(e.criado_em);
                        const extra = e.tipo === 'instalacao_confirmada' && e.meio ? ` · ${e.meio === 'apk' ? 'App Android (APK)' : 'Atalho/PWA'}` : '';
                        return `<tr><td>${d} ${h}</td><td>${esc((DL_TIPOS[e.tipo] || {}).curto || e.tipo)}${extra}</td><td>${esc(DL_ORIGENS[e.origem] || e.origem)}</td><td>${esc(DL_PLATAFORMAS[e.plataforma] || e.plataforma)}</td></tr>`;
                    }).join('');

                    box.innerHTML = `
                        <div class="dl-tiles">${tiles}</div>
                        ${comparacao}
                        <div class="dl-bloco"><h4>EVOLUÇÃO POR DIA</h4>${g.html}
                            <details style="margin-top:8px"><summary style="color:var(--cinza);font-size:12px;cursor:pointer">Ver em tabela</summary>${tabelaDias}</details>
                        </div>
                        ${tabelaPorDimensao('ORIGEM DO ACESSO', r.por_origem, DL_ORIGENS)}
                        ${tabelaPorDimensao('PLATAFORMA / DISPOSITIVO', r.por_plataforma, DL_PLATAFORMAS)}
                        <p class="dl-nota">
                            Instalações no período: ${fmtN(meio.apk)} pelo app Android (APK) e ${fmtN(meio.pwa)} por atalho/PWA.<br>
                            ${Object.values(DL_TIPOS).map(t => `<b style="color:#e5e7eb">${t.curto}:</b> ${t.explica}`).join('<br>')}<br>
                            Cada pessoa conta 1 vez por dia em cada indicador; recarregar a página ou clicar de novo não soma. Instalação conta 1 vez por aparelho.
                            Atualizações do app instalado não entram em "Downloads".<br>
                            Origem: use links como <b style="color:#e5e7eb">/baixar?origem=grupo</b>, <b style="color:#e5e7eb">?origem=marketplace</b> ou <b style="color:#e5e7eb">?origem=instagram</b>; sem isso, a origem vem do site anterior, quando o navegador informa.<br>
                            ${desde ? `Registro iniciado em ${desde[0]} às ${desde[1]}. Antes disso não há dados (não são zeros reais).` : 'Ainda não há nenhum registro.'}
                        </p>
                        <div class="dl-bloco"><h4>DETALHAMENTO (mais recentes primeiro)</h4>${filtroTipo}
                            ${eventos ? `<table class="dl-tab"><tr><th>Data e hora</th><th style="text-align:left">Evento</th><th style="text-align:left">Origem</th><th style="text-align:left">Plataforma</th></tr>${eventos}</table>`
                                : '<div class="vazio">Nenhum evento neste período.</div>'}
                            ${(ev.itens || []).length >= f.limite && f.limite < 1000 ? `<button class="btn btn-neutro btn-largo" style="margin-top:10px" onclick="filtroDownloads.limite=Math.min(1000, filtroDownloads.limite + 100); render('downloads', {})">MOSTRAR MAIS</button>` : ''}
                        </div>`;
                    box.querySelectorAll('.dl-bloco:last-child .dl-tab td').forEach(td => { if (td.cellIndex > 0) td.style.textAlign = 'left'; });
                    g.ligar();
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            // ---------------------------------------------------------------
            // Central de notificações: /api/central-notificacoes/*. ADM escreve e envia
            // para TODOS de um público. Grava no sino do app + tempo real + push (se ligado).
            // ---------------------------------------------------------------
            const CN_PUBLICOS = {
                freelancers: { titulo: 'Enviar para Freelancers', nome: 'freelancers', ic: '👤', cor: '#338ced' },
                proprietarios: { titulo: 'Enviar para Proprietários', nome: 'proprietários de barbearias', ic: '🏪', cor: '#e76624' },
                clientes: { titulo: 'Enviar para Clientes', nome: 'clientes', ic: '👥', cor: '#00a888' },
            };
            const cnRascunho = { freelancers: { titulo: '', mensagem: '' }, proprietarios: { titulo: '', mensagem: '' }, clientes: { titulo: '', mensagem: '' } };
            const cnChave = {};
            const cnEnviando = {};
            const novaChaveCN = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
                : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
            Object.keys(CN_PUBLICOS).forEach(p => { cnChave[p] = novaChaveCN(); });

            function cnDigitar(p, campo, valor) {
                cnRascunho[p][campo] = valor;
                const c = document.getElementById(`cnCont-${p}-${campo}`);
                if (c) c.textContent = `${valor.length}/${campo === 'titulo' ? 80 : 1000}`;
            }

            async function cnEnviar(p) {
                if (cnEnviando[p]) return;
                const info = CN_PUBLICOS[p];
                const r = cnRascunho[p];
                const aviso = document.getElementById(`cnAviso-${p}`);
                document.querySelectorAll('.cn-ok').forEach(el => el.remove()); // resultado do envio anterior
                const titulo = r.titulo.trim(), mensagem = r.mensagem.trim();
                aviso.className = 'cn-erro';
                if (titulo.length < 3) { aviso.textContent = 'Escreva o título (mínimo 3 caracteres).'; return; }
                if (mensagem.length < 3) { aviso.textContent = 'Escreva a mensagem (mínimo 3 caracteres).'; return; }
                aviso.textContent = '';
                let dest;
                try { dest = await api(`/central-notificacoes/destinatarios?publico=${p}`); }
                catch (err) { aviso.textContent = err.message || 'Erro ao contar destinatários.'; return; }
                if (!dest.total) { aviso.textContent = `Não há ${info.nome} ativos para receber.`; return; }
                const push = dest.push_ativo_no_servidor
                    ? `Push com o app fechado: ${dest.com_aparelho_push} aparelho(s) habilitado(s).`
                    : 'Push com o app fechado está desligado no servidor: o aviso fica no sino do app de todos e aparece na hora para quem estiver com o app aberto.';
                const ok = confirm(
                    `CONFIRMAR ENVIO\n\nPúblico: TODOS OS ${info.nome.toUpperCase()} ativos\nDestinatários: ${dest.total}\n\n`
                    + `Título: ${titulo}\nMensagem: ${mensagem}\n\n${push}\n\nSomente ${info.nome} receberão esta mensagem. Enviar agora?`);
                if (!ok) return;
                cnEnviando[p] = true;
                const botao = document.getElementById(`cnBotao-${p}`);
                if (botao) { botao.disabled = true; botao.textContent = 'ENVIANDO...'; }
                try {
                    const res = await api('/central-notificacoes/enviar', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ publico: p, titulo, mensagem, chave: cnChave[p] }),
                    });
                    cnChave[p] = novaChaveCN();
                    cnRascunho[p] = { titulo: '', mensagem: '' };
                    render('notificacoesAdm', { enviado: p, total: res.envio.total_destinatarios, repetido: res.ja_enviado });
                } catch (err) {
                    aviso.className = 'cn-erro';
                    aviso.textContent = err.message || 'Erro ao enviar.';
                    if (botao) { botao.disabled = false; botao.textContent = 'ENVIAR NOTIFICAÇÃO'; }
                } finally {
                    cnEnviando[p] = false;
                }
            }

            VIEWS.notificacoesAdm = async (params) => {
                const setores = Object.entries(CN_PUBLICOS).map(([p, info]) => {
                    const r = cnRascunho[p];
                    const sucesso = params && params.enviado === p
                        ? `<div class="cn-ok">✅ ${params.repetido ? 'Este envio já tinha sido feito' : 'Enviado'}: ${params.total} ${info.nome} receberam no sino do app.</div>` : '';
                    return `
                        <div class="cn-setor" style="--cor:${info.cor}">
                            <h3>${info.ic} ${info.titulo.toUpperCase()}</h3>
                            <div class="sub">Chega somente para ${info.nome} cadastrados e ativos, online ou offline.</div>
                            <label for="cnT-${p}">Título</label>
                            <input id="cnT-${p}" class="busca" maxlength="80" value="${esc(r.titulo)}" oninput="cnDigitar('${p}', 'titulo', this.value)" placeholder="Ex.: Novidade no BarberMove">
                            <div class="cn-cont" id="cnCont-${p}-titulo">${r.titulo.length}/80</div>
                            <label for="cnM-${p}">Mensagem</label>
                            <textarea id="cnM-${p}" class="busca" maxlength="1000" oninput="cnDigitar('${p}', 'mensagem', this.value)" placeholder="Escreva a mensagem">${esc(r.mensagem)}</textarea>
                            <div class="cn-cont" id="cnCont-${p}-mensagem">${r.mensagem.length}/1000</div>
                            <button class="btn btn-laranja btn-largo" id="cnBotao-${p}" onclick="cnEnviar('${p}')">ENVIAR NOTIFICAÇÃO</button>
                            <div id="cnAviso-${p}"></div>${sucesso}
                        </div>`;
                }).join('');
                app.innerHTML = topo('📣 CENTRAL DE NOTIFICAÇÕES', 'Escolha o público, escreva e envie') + setores + `
                    <div class="secao-titulo" style="margin-top:6px">HISTÓRICO DE ENVIOS</div>
                    <div class="rows" id="cnHistorico"><div class="carregando">Carregando...</div></div>`;
                const box = document.getElementById('cnHistorico');
                try {
                    const h = await api('/central-notificacoes/historico');
                    if (viewAtual !== 'notificacoesAdm') return;
                    const itens = h.itens || [];
                    box.innerHTML = itens.length ? itens.map(e => {
                        const info = CN_PUBLICOS[e.publico] || { nome: e.publico, cor: 'var(--cinza)', ic: '' };
                        const [d, hr] = partesSP(e.criado_em);
                        const entrega = e.status === 'CONCLUIDO'
                            ? `<p>⚡ Em tempo real (app conectado): ${e.tempo_real} · 📲 Push enviados: ${e.push_enviados}${e.push_falhas ? ` · falhas: ${e.push_falhas}` : ''} · sem push: ${e.sem_push}</p>`
                                + (e.push_situacao ? `<p style="font-size:12px">ℹ️ ${esc(e.push_situacao)}</p>` : '')
                            : '<p>⏳ Entregando em tempo real/push...</p>';
                        return `
                            <div class="item">
                                <span class="cn-chip" style="--cor:${info.cor}">${info.ic} ${esc(info.nome.toUpperCase())}</span>
                                <h3>${esc(e.titulo)}</h3>
                                <p class="texto">${esc(e.mensagem)}</p>
                                <p>📅 ${d} às ${hr} · por ${esc(e.admin_nome || 'ADM')}</p>
                                <p>🔔 Destinatários (sino do app): <b style="color:#fff">${e.total_destinatarios}</b></p>
                                ${entrega}
                            </div>`;
                    }).join('') : '<div class="vazio">Nenhuma notificação enviada ainda.</div>';
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            VIEWS.cadeiras = async () => {
                app.innerHTML = topo('💳 CADEIRAS / PAGAMENTOS') + '<div class="rows" id="lista"><div class="carregando">Carregando...</div></div>';
                const box = document.getElementById('lista');
                try {
                    const itens = await api('/lista?tipo=barbearia&situacao=todos');
                    document.getElementById('tituloSub').textContent = `${itens.length} proprietário${itens.length === 1 ? '' : 's'}`;
                    box.innerHTML = itens.length ? itens.map(u => {
                        const b = u.barbearia || { cadeiras: 0 };
                        const a = b.assinatura;
                        return `
                            <div class="item">
                                <h3>${esc(b.nome || u.nome)}</h3>
                                <p>Proprietário: ${esc(u.nome)}</p>
                                <p>🪑 ${b.cadeiras} cadeira${b.cadeiras === 1 ? '' : 's'} cadastrada${b.cadeiras === 1 ? '' : 's'}</p>
                                <p>${a ? `💳 Mensalidade ${dinheiro(a.valor_mensalidade)} · ${esc(a.status)}` : '💳 Sem pagamentos registrados'}</p>
                                <div class="acoes"><button class="btn btn-laranja" onclick="ir('perfil', {id:${u.id}})">VER DETALHES</button></div>
                            </div>`;
                    }).join('') : '<div class="vazio">Nenhum proprietário cadastrado.</div>';
                } catch (err) { box.innerHTML = erroHtml(err); }
            };

            // ---------------------------------------------------------------
            // Clientes
            // ---------------------------------------------------------------
            VIEWS.clientes = async () => {
                app.innerHTML = topo('👥 CLIENTES') + campoBusca('cliente', 'Buscar por nome ou e-mail') + `
                    <div class="rows" id="menuSecao">
                        <span id="linhaPendentesCli"></span>
                        ${linha('👤', 'CLIENTES CADASTRADOS', '', "ir('lista', {tipo:'cliente', situacao:'todos'})")}
                        ${linha('💬', 'RECLAMAÇÕES / COMENTÁRIOS', '', "ir('clientesReclamacoes')")}
                    </div>`;
                try {
                    const pend = await api('/lista?tipo=cliente&situacao=pendente');
                    const el = document.getElementById('linhaPendentesCli');
                    if (el && pend.length) {
                        el.outerHTML = linha('🆕', 'CLIENTES PENDENTES', 'Aguardando aprovação', "ir('lista', {tipo:'cliente', situacao:'pendente'})", pend.length);
                    }
                } catch (_) {}
            };

            VIEWS.clientesReclamacoes = () => {
                app.innerHTML = topo('💬 RECLAMAÇÕES / COMENTÁRIOS', 'Enviados pelos clientes') + `<div class="rows">
                    ${linha('🔴', 'Pendentes', 'Reclamações ainda não resolvidas', "ir('reclamacoes', {alvo:'todos', avaliador:'cliente', status:'pendente'})")}
                    ${linha('🟢', 'Resolvidas', 'Reclamações já resolvidas', "ir('reclamacoes', {alvo:'todos', avaliador:'cliente', status:'resolvida'})")}
                    ${linha('⭐', 'Comentários', 'Todos os comentários dos clientes', "ir('avaliacoes', {alvo:'todos', avaliador:'cliente'})")}
                </div>`;
            };

            // ---------------------------------------------------------------
            // Atendimento (chat de suporte): um setor por perfil
            // ---------------------------------------------------------------
            const SETORES_SUPORTE = {
                cliente: { ic: '👥', titulo: 'CHAMADOS DE CLIENTES', perfil: 'Cliente', vazio: 'Nenhum chamado de cliente.' },
                barbeiro: { ic: '👤', titulo: 'CHAMADOS DE FREELANCERS', perfil: 'Freelancer', vazio: 'Nenhum chamado de freelancer.' },
                barbearia: { ic: '🏪', titulo: 'CHAMADOS DE PROPRIETÁRIOS', perfil: 'Proprietário', vazio: 'Nenhum chamado de proprietário.' },
            };

            VIEWS.atendimento = async () => {
                app.innerHTML = topo('🎧 ATENDIMENTO') + '<div class="rows" id="lista"><div class="carregando">Carregando...</div></div>';
                const carregar = async () => {
                    const r = await api('/suporte/resumo');
                    const box = document.getElementById('lista');
                    if (!box || atualizarAtendimento !== carregar) return;
                    box.innerHTML = Object.keys(SETORES_SUPORTE).map(tipo => {
                        const s = SETORES_SUPORTE[tipo], d = r.setores[tipo];
                        const sub = `${d.conversas} conversa${d.conversas === 1 ? '' : 's'}` +
                            (d.conversas_nao_lidas ? ` · ${d.conversas_nao_lidas} com mensagem nova` : '');
                        return linha(s.ic, s.titulo, sub, `ir('atendimentoLista', {tipo:'${tipo}'})`, d.mensagens_nao_lidas);
                    }).join('');
                };
                atualizarAtendimento = carregar;
                try { await carregar(); }
                catch (err) { const box = document.getElementById('lista'); if (box) box.innerHTML = erroHtml(err); }
            };

            VIEWS.atendimentoLista = async (p) => {
                const setor = SETORES_SUPORTE[p.tipo];
                app.innerHTML = topo(`${setor.ic} ${setor.titulo}`, 'Carregando...') + '<div class="rows" id="lista"></div>';
                const carregar = async () => {
                    const itens = await api(`/suporte/conversas?tipo=${p.tipo}`);
                    const box = document.getElementById('lista');
                    if (!box || atualizarAtendimento !== carregar) return;
                    document.getElementById('tituloSub').textContent = `${itens.length} conversa${itens.length === 1 ? '' : 's'}`;
                    box.innerHTML = itens.length ? itens.map(c => {
                        const nome = c.nome_barbearia ? `${c.nome_barbearia} (${c.nome})` : c.nome;
                        const previa = String(c.ultima_mensagem || '').slice(0, 80);
                        return linha(setor.ic, esc(nome), `${esc(previa)}<br>${dataHoraBR(c.ultima_mensagem_em)}`, `ir('atendimentoConversa', {id:${c.id}})`, c.nao_lidas);
                    }).join('') : `<div class="vazio">${setor.vazio}</div>`;
                };
                atualizarAtendimento = carregar;
                try { await carregar(); }
                catch (err) { const box = document.getElementById('lista'); if (box) box.innerHTML = erroHtml(err); }
            };

            function balaoSuporte(m) {
                const autor = m.do_adm ? 'ADM' : (SETORES_SUPORTE[m.remetente_tipo] || {}).perfil || m.remetente_tipo;
                const situacao = m.do_adm ? (m.lida ? ' · Lida pelo usuário' : '') : (m.lida ? '' : ' · Nova');
                return `<div class="balao ${m.do_adm ? 'adm' : 'usuario'} ${!m.do_adm && !m.lida ? 'nova' : ''}">${esc(m.mensagem)}<small>${esc(autor)} · ${dataHoraBR(m.criado_em)}${situacao}</small></div>`;
            }

            VIEWS.atendimentoConversa = async (p) => {
                const id = Number(p.id);
                app.innerHTML = topo('💬 CONVERSA', 'Carregando...') + `
                    <div class="chat-msgs" id="chatMsgs"><div class="carregando">Carregando...</div></div>
                    <form class="chat-form" id="chatForm" hidden onsubmit="responderSuporte(event, ${id})">
                        <textarea id="chatTexto" rows="2" maxlength="2000" placeholder="Escreva a resposta" required></textarea>
                        <button class="btn btn-laranja" id="chatEnviar" type="submit">ENVIAR</button>
                    </form>`;
                let assinatura = null, totalAnterior = 0;
                const carregar = async () => {
                    const c = await api(`/suporte/conversas/${id}`);
                    const box = document.getElementById('chatMsgs');
                    if (!box || atualizarAtendimento !== carregar) return;
                    const setor = SETORES_SUPORTE[c.tipo_perfil] || { perfil: c.tipo_perfil };
                    document.querySelector('.titulo').textContent = `💬 ${c.nome}`;
                    document.getElementById('tituloSub').textContent =
                        `${setor.perfil}${c.nome_barbearia ? ` · ${c.nome_barbearia}` : ''} · ${c.email}${c.telefone ? ` · ${c.telefone}` : ''}`;
                    document.getElementById('chatForm').hidden = false;

                    const naoLidas = c.mensagens.filter(m => !m.do_adm && !m.lida).length;
                    const novaAssinatura = c.mensagens.map(m => `${m.id}:${m.lida}`).join(',');
                    if (novaAssinatura !== assinatura) {
                        assinatura = novaAssinatura;
                        box.innerHTML = c.mensagens.map(balaoSuporte).join('') || '<div class="vazio">Sem mensagens.</div>';
                        if (c.mensagens.length > totalAnterior) window.scrollTo(0, document.body.scrollHeight);
                        totalAnterior = c.mensagens.length;
                    }
                    if (naoLidas && document.visibilityState === 'visible') {
                        await api(`/suporte/conversas/${id}/marcar-lidas`, { method: 'POST' });
                    }
                };
                atualizarAtendimento = carregar;
                try { await carregar(); }
                catch (err) { const box = document.getElementById('chatMsgs'); if (box) box.innerHTML = erroHtml(err); }
            };

            async function responderSuporte(e, id) {
                e.preventDefault();
                const campoTexto = document.getElementById('chatTexto');
                const botao = document.getElementById('chatEnviar');
                const mensagem = campoTexto.value.trim();
                if (!mensagem) return;
                botao.disabled = true;
                try {
                    await api(`/suporte/conversas/${id}/mensagens`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ mensagem })
                    });
                    campoTexto.value = '';
                    if (atualizarAtendimento) await atualizarAtendimento();
                } catch (err) {
                    if (err.message !== 'sessao') alert('❌ Não foi possível enviar a resposta. Tente novamente.');
                } finally {
                    botao.disabled = false;
                }
            }

            function conectarSocketAtendimento() {
                const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/notificacoes`;
                const ws = new WebSocket(url);
                ws.onopen = () => ws.send(JSON.stringify({ tipo: 'auth', token }));
                ws.onmessage = (ev) => {
                    if (ev.data === 'pong') return;
                    try {
                        if (JSON.parse(ev.data).type === 'suporte_mensagem' && atualizarAtendimento) atualizarAtendimento().catch(() => {});
                    } catch (_) {}
                };
                ws.onclose = () => { if (token) setTimeout(conectarSocketAtendimento, 5000); };
            }

            // ---------------------------------------------------------------
            // Lightbox
            // ---------------------------------------------------------------
            let lbChave = null, lbIdx = 0;

            function abrirLightbox(chave, idx) {
                const g = galerias[chave];
                if (!g || !g.length) return;
                lbChave = chave;
                lbIdx = idx;
                renderLightbox();
                document.getElementById('lightbox').classList.add('aberto');
            }

            function renderLightbox() {
                const g = galerias[lbChave];
                if (!g) return;
                const item = g[lbIdx];
                document.getElementById('lightboxImg').src = item.url;
                document.getElementById('lightboxInfo').textContent =
                    `${lbIdx + 1} / ${g.length}` + (item.descricao ? ` — ${item.descricao}` : '');
                const solo = g.length <= 1;
                document.getElementById('lbPrev').hidden = solo;
                document.getElementById('lbNext').hidden = solo;
            }

            function navLightbox(delta) {
                const g = galerias[lbChave];
                if (!g || g.length <= 1) return;
                lbIdx = (lbIdx + delta + g.length) % g.length;
                renderLightbox();
            }

            function fecharLightbox() {
                document.getElementById('lightbox').classList.remove('aberto');
                document.getElementById('lightboxImg').src = '';
                lbChave = null;
            }

            document.addEventListener('keydown', e => {
                if (!document.getElementById('lightbox').classList.contains('aberto')) return;
                if (e.key === 'Escape') fecharLightbox();
                else if (e.key === 'ArrowLeft') navLightbox(-1);
                else if (e.key === 'ArrowRight') navLightbox(1);
            });

            (function () {
                let x0 = null;
                const lb = document.getElementById('lightbox');
                lb.addEventListener('touchstart', e => { x0 = e.changedTouches[0].clientX; }, { passive: true });
                lb.addEventListener('touchend', e => {
                    if (x0 === null) return;
                    const dx = e.changedTouches[0].clientX - x0;
                    if (Math.abs(dx) > 45) navLightbox(dx < 0 ? 1 : -1);
                    x0 = null;
                }, { passive: true });
            })();

            // ---------------------------------------------------------------
            // Início
            // ---------------------------------------------------------------
            if (!token) {
                mostrarLogin();
            } else {
                history.replaceState({ view: 'home', params: {} }, '');
                render('home', {});
                // Só o resumo da tela principal se atualiza sozinho (as outras telas não perdem a rolagem).
                setInterval(() => { if (viewAtual === 'home' && token) render('home', {}); }, 30000);
                setInterval(() => { if (atualizarAtendimento && token) atualizarAtendimento().catch(() => {}); }, 5000);
                conectarSocketAtendimento();
            }
        </script>
    </body>
    </html>
"""
