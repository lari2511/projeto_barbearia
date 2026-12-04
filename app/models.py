# --- ARQUIVO: app/models.py ---
# Modelos SQLAlchemy para o banco de dados

from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Boolean, Enum, UniqueConstraint, Date
from sqlalchemy import event
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base
from .cripto_campos import CampoCriptografado  # LGPD: dados pessoais cifrados em repouso
import enum

# --- ENUMS (Estados) ---
class StatusAgendamento(str, enum.Enum):
    """Status possíveis de um agendamento"""
    PENDENTE = "pendente"      # Cliente pediu, aguardando aceite do barbeiro/dono
    CONFIRMADO = "confirmado"  # Barbeiro/Dono aceitou
    EM_ATENDIMENTO = "em_atendimento"  # Corte em andamento
    CONCLUIDO = "concluido"    # Serviço foi realizado
    CANCELADO = "cancelado"    # Cliente ou barbeiro cancelou

class CategoriaServico(str, enum.Enum):
    """Categorias padrão de serviços (para organização, relatórios e filtros)"""
    CORTE = "corte"                    # Corte de Cabelo
    BARBA = "barba"                    # Barba e Bigode
    SOBRANCELHA = "sobrancelha"        # Sobrancelha
    QUIMICA = "quimica"                # Química (Luzes, Alisamento, Tintura)
    INFANTIL = "infantil"              # Infantil (Kids)
    TRATAMENTO = "tratamento"          # Tratamento (Hidratação, Limpeza de Pele)
    COMBO = "combo"                    # Combos (Ex: Corte + Barba)
    FACIAL = "facial"                  # Tratamento Facial
    OUTROS = "outros"                  # Outros serviços

class NivelTecnico(str, enum.Enum):
    """Nível técnico do freelancer"""
    INTERMEDIARIO = "intermediario"
    AVANCADO = "avancado"
    EXPERT = "expert"

class StatusFreelancer(str, enum.Enum):
    """Status do freelancer (barbeiro) para controle de conflito de agenda"""
    OFFLINE = "offline"                    # Não pode receber chamados
    ONLINE_REGION = "online_region"        # Disponível para qualquer barbearia da região
    PRESENT_LOCAL = "present_local"        # Presente em uma barbearia específica

class StatusCadeira(str, enum.Enum):
    """Status da cadeira na barbearia"""
    DISPONIVEL = "disponivel"
    BLOQUEADA = "bloqueada"
    OCUPADA = "ocupada"

class OrigemCliente(str, enum.Enum):
    """Origem do cliente para cálculo de comissão"""
    APP = "app"          # Cliente veio pelo BarberMovie (gera comissão)
    PROPRIO = "proprio"  # Cliente próprio do freelancer (sem comissão)


class OrigemContratacaoCadeira(str, enum.Enum):
    """Origem da contratação da cadeira no plano da barbearia."""
    COMPRA_INICIAL = "compra_inicial"
    ADICIONAL = "adicional"
    # 1ª cadeira grátis por 30 dias, concedida ao concluir o cadastro (app/gratuidade_cadeira.py).
    GRATUIDADE_LANCAMENTO = "gratuidade_lancamento"

class BarbeariaFreelancer(Base):
    """Relacionamento entre barbearias e freelancers (para bloqueios)"""
    __tablename__ = "barbearia_freelancer"
    
    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    bloqueado = Column(Boolean, default=False, index=True)
    motivo = Column(String, nullable=True)
    data_bloqueio = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    barbearia = relationship("Barbearia")
    freelancer = relationship("Usuario")

class Usuario(Base):
    __tablename__ = "usuarios"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    nome = Column(String)
    senha_hash = Column(String)
    tipo = Column(String)  # 'cliente', 'barbeiro', 'barbearia'
    endereco = Column(String, nullable=True)
    telefone = Column(CampoCriptografado, nullable=True)
    cpf = Column(CampoCriptografado, nullable=True, unique=True)  # Para clientes e barbeiros
    cnpj = Column(CampoCriptografado, nullable=True, unique=True)  # Para barbearias
    rg = Column(CampoCriptografado, nullable=True)  # RG ou CNH
    documento_frente_url = Column(String, nullable=True)  # URL da foto do documento frente
    documento_verso_url = Column(String, nullable=True)  # URL da foto do documento verso
    selfie_documento_url = Column(String, nullable=True)  # Selfie com documento
    documento_verificado = Column(Boolean, default=False)
    documento_verificado_em = Column(DateTime, nullable=True)
    documento_rejeitado_motivo = Column(String, nullable=True)
    email_verificado = Column(Boolean, default=False)
    # Cadastro rápido (só e-mail + senha): True até completar o perfil dentro do app
    cadastro_pendente = Column(Boolean, default=False)
    token_verificacao = Column(String, nullable=True)
    twofa_ativo = Column(Boolean, default=False)
    twofa_secret = Column(String, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    foto_perfil = Column(String, nullable=True)
    perfil_aprovado = Column(Boolean, default=False)  # Admin deve aprovar para ativar
    perfil_aprovado_em = Column(DateTime, nullable=True)
    # Recusa do ADM (UTC). Preenchido = status RECUSADO; volta a None quando o freelancer
    # pede nova análise. Cada decisão fica em historico_analise_cadastro.
    perfil_recusado_em = Column(DateTime, nullable=True)
    disponivel = Column(Boolean, default=False)  # Barbeiro está disponível para chamados
    ocupado_ate = Column(DateTime, nullable=True, index=True)  # ✅ Timestamp de quando o barbeiro estará livre (liberação automática)
    em_atendimento = Column(Boolean, default=False)  # Barbeiro está atualmente em atendimento
    presente_em_local = Column(Boolean, default=False)  # Barbeiro está presente na barbearia
    online_regiao = Column(Boolean, default=False)  # Freelancer online no marketplace
    barbearia_atual_id = Column(Integer, ForeignKey("barbearias.id"), nullable=True)  # Barbearia onde está presente
    horario_chegada = Column(DateTime, nullable=True)  # Horário que chegou na barbearia
    # Etapa 7: freelancer PRESENTE pediu para sair mas ainda tem atendimentos pendentes.
    # Valores: "online" | "offline" | None. Aplicado automaticamente quando a fila esvazia.
    saida_pendente = Column(String, nullable=True)
    # Cadeado do proprietário: barbearia que liberou este freelancer PRESENTE para
    # receber clientes do aplicativo. Estar presente NÃO libera sozinho: o cadeado
    # nasce fechado (None) e volta a fechar quando a presença termina ou muda de
    # barbearia (ver _fechar_cadeado_* abaixo). Independe de online_regiao.
    clientes_app_liberado_barbearia_id = Column(Integer, nullable=True)
    # Freelancer: tempo de experiência informado no cadastro ("Menos de 1 ano", "1 ano", ..., "5 anos ou mais")
    tempo_experiencia = Column(String, nullable=True)
    # Freelancer: data de nascimento declarada (exige 18 anos completos). Não é pedida a cliente nem a dono.
    data_nascimento = Column(Date, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    # ✅ CONTROLE ADMIN - Flagging de usuários problemáticos
    bloqueado_por_admin = Column(Boolean, default=False)  # Admin bloqueou este usuário
    motivo_bloqueio = Column(String, nullable=True)  # Motivo do bloqueio
    bloqueado_em = Column(DateTime, nullable=True)  # Quando foi bloqueado
    media_avaliacoes_negativas = Column(Float, default=0)  # Contém avaliações ruim frequentemente
    total_avaliacoes_negativas = Column(Integer, default=0)  # Total de avaliações 1-2 estrelas
    
    # ✅ FIREBASE - Push Notifications
    device_token = Column(String, nullable=True)  # FCM token do React Native para notificações push
    device_token_atualizado_em = Column(DateTime, nullable=True)  # Última vez que o token foi atualizado
    # LGPD: conta excluída pelo próprio usuário (dados pessoais anonimizados, login bloqueado)
    excluido_em = Column(DateTime, nullable=True)
    
    # Relationships
    chamados_cliente = relationship("Chamado", foreign_keys="Chamado.cliente_id", back_populates="cliente")
    chamados_barbeiro = relationship("Chamado", foreign_keys="Chamado.barbeiro_id", back_populates="barbeiro")
    barbearias = relationship("Barbearia", back_populates="usuario", foreign_keys="Barbearia.usuario_id")
    barbearia_atual = relationship("Barbearia", foreign_keys=[barbearia_atual_id])


# O cadeado vive na presença, não na linha da cadeira: os chamados ocupam e liberam
# a cadeira a cada atendimento, e a liberação do dono não pode se perder nesse ciclo.
# Os listeners cobrem todos os fluxos que encerram/mudam a presença sem tocar em cada um.
@event.listens_for(Usuario.presente_em_local, "set", active_history=True)
def _fechar_cadeado_ao_sair(target, value, oldvalue, initiator):
    if not value:
        target.clientes_app_liberado_barbearia_id = None


@event.listens_for(Usuario.barbearia_atual_id, "set", active_history=True)
def _fechar_cadeado_ao_trocar_barbearia(target, value, oldvalue, initiator):
    if value != oldvalue:
        target.clientes_app_liberado_barbearia_id = None


def freelancer_bloqueado_para_clientes_app(usuario) -> bool:
    """Freelancer PRESENTE cuja barbearia ainda não abriu o cadeado para o app.

    Quem não está presente não é afetado (segue as regras de online/offline).
    """
    if not usuario or not usuario.presente_em_local or not usuario.barbearia_atual_id:
        return False
    return usuario.clientes_app_liberado_barbearia_id != usuario.barbearia_atual_id

class Barbearia(Base):
    __tablename__ = "barbearias"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))
    nome = Column(String)
    endereco = Column(String)
    telefone = Column(CampoCriptografado, nullable=True)
    cep = Column(String, nullable=True)
    # Texto livre informado pelo dono (ex.: "Segunda a sábado, das 08:00 às 20:00").
    # Só exibição no perfil: não abre/fecha nada automaticamente.
    horario_funcionamento = Column(String, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    cadeira_livre = Column(Boolean, default=True)  # LEGADO - manter compatibilidade
    status_online = Column(Boolean, default=True)  # Barbearia online/offline
    presente_em_local = Column(Boolean, default=False)  # Barbearia aberta no local
    horario_chegada = Column(DateTime, nullable=True)  # Horário que abriu
    bloqueada = Column(Boolean, default=False, index=True)  # Bloqueada por inadimplência
    motivo_bloqueio = Column(String, nullable=True)  # Motivo do bloqueio
    bloqueada_em = Column(DateTime, nullable=True)  # Quando foi bloqueada
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    usuario = relationship("Usuario", back_populates="barbearias", foreign_keys=[usuario_id])
    servicos = relationship("Servico", back_populates="barbearia")
    chamados = relationship("Chamado", back_populates="barbearia")
    cadeiras = relationship("Cadeira", back_populates="barbearia")
    avaliacoes_recebidas = relationship("AvaliacaoBarbearia", back_populates="barbearia")


class CondicoesEstruturaBarbearia(Base):
    """Checklist fixo (SIM/NAO) de estrutura oferecida ao freelancer, por barbearia."""
    __tablename__ = "condicoes_estrutura_barbearia"

    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), unique=True, nullable=False, index=True)

    tomadas_equipamentos = Column(Boolean, nullable=True)
    local_carregar_celular = Column(Boolean, nullable=True)
    banheiro = Column(Boolean, nullable=True)
    bebedouro_agua = Column(Boolean, nullable=True)
    microondas = Column(Boolean, nullable=True)
    local_esquentar_marmita = Column(Boolean, nullable=True)
    capa_fornecida = Column(Boolean, nullable=True)
    espaco_adequado_trabalho = Column(Boolean, nullable=True)
    local_guardar_materiais = Column(Boolean, nullable=True)
    ar_condicionado = Column(Boolean, nullable=True)
    ventilador = Column(Boolean, nullable=True)
    wifi_freelancers = Column(Boolean, nullable=True)
    secador_disponivel = Column(Boolean, nullable=True)  # opcional: o dono decide se empresta
    cadeira_disponivel = Column(Boolean, nullable=True)
    bancada_disponivel = Column(Boolean, nullable=True)
    espelho_disponivel = Column(Boolean, nullable=True)
    outros_recursos = Column(String, nullable=True)  # texto livre do dono
    observacoes = Column(String, nullable=True)  # texto livre do dono

    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    barbearia = relationship("Barbearia")


class Servico(Base):
    __tablename__ = "servicos"
    
    id = Column(Integer, primary_key=True, index=True)
    # O SEGREDO: Este serviço pertence EXCLUSIVAMENTE a esta barbearia
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    
    # ✅ LIBERDADE: O dono escreve o que quiser (nome criativo)
    nome = Column(String, nullable=False)  # Ex: "O Rei do Disfarce"
    descricao = Column(String, nullable=True)
    
    # ✅ ORGANIZAÇÃO: O sistema sabe o que é (para relatórios, filtros)
    categoria = Column(String, nullable=False, index=True)  # Ex: "corte", "barba", "combo"
    
    valor = Column(Float, nullable=False)  # Ex: 35.00
    duracao_minutos = Column(Integer, default=30)  # Ex: 40 minutos
    ativo = Column(Boolean, default=True)  # Para desativar serviço sem deletar
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    barbearia = relationship("Barbearia", back_populates="servicos")
    chamados = relationship("Chamado", back_populates="servico")

class Chamado(Base):
    __tablename__ = "chamados"
    
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"))
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    servico_id = Column(Integer, ForeignKey("servicos.id"))
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"))
    cadeira_id = Column(Integer, ForeignKey("cadeiras.id"), nullable=True)
    
    # --- TEMPO (Quando vai ser) ---
    data_hora_inicio = Column(DateTime, nullable=True, index=True)  # Quando começa o serviço
    data_hora_fim = Column(DateTime, nullable=True)  # Quando termina (importante para liberar cadeira)
    data_agendamento = Column(DateTime, default=datetime.utcnow)  # Quando foi agendado
    horario_match = Column(DateTime, nullable=True)  # Quando freelancer aceitou (inicia contagem de 5 min)
    pausado_em = Column(DateTime, nullable=True)  # Timestamp de quando o atendimento em andamento foi pausado
    pausa_acumulada_segundos = Column(Integer, default=0)  # Soma de todas as pausas deste atendimento
    grupo_id = Column(Integer, nullable=True, index=True)  # Liga chamados criados juntos (selecao de multiplos servicos)

    # --- STATUS (Máquina de estados) ---
    status = Column(String, default=StatusAgendamento.PENDENTE)  # pendente, confirmado, concluído, cancelado
    cliente_chegou = Column(Boolean, default=False)  # Cliente confirmou chegada no local
    barbeiro_chegou = Column(Boolean, default=False)  # Barbeiro confirmou chegada no local
    
    # --- APROVAÇÕES (Bidirecional) ---
    aprovado_barbeiro = Column(Boolean, default=False)  # Barbeiro aprovou
    aprovado_barbearia = Column(Boolean, default=False)  # Barbearia (dono) aprovou
    aprovado_barbeiro_em = Column(DateTime, nullable=True)
    aprovado_barbearia_em = Column(DateTime, nullable=True)
    
    # --- ORIGEM DO CLIENTE (Para cálculo de comissão) ---
    origem_cliente = Column(String, default=OrigemCliente.APP)  # app, proprio
    
    # --- SNAPSHOT FINANCEIRO (Valores no momento do agendamento) ---
    # IMPORTANTE: Esses valores são salvos para não mudar se as regras de comissão mudarem depois
    valor_total = Column(Float, nullable=True)  # Ex: 50.00 (valor completo do serviço)
    comissao_plataforma = Column(Float, nullable=True)  # Ex: 7.50 (15% para a plataforma)
    valor_freelancer = Column(Float, nullable=True)  # Ex: 22.50 (45% para o barbeiro)
    valor_dono = Column(Float, nullable=True)  # Ex: 20.00 (40% para o dono da barbearia)
    
    # --- LEGADO (Manter compatibilidade com código anterior) ---
    valor_original = Column(Float, nullable=True)
    valor_final = Column(Float, nullable=True)
    cupom_codigo = Column(String, nullable=True)
    observacao = Column(String, nullable=True)  # Ex: "Cliente pediu para não atrasar"
    
    # --- TIMESTAMPS ---
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    concluido_em = Column(DateTime, nullable=True)
    cancelado_em = Column(DateTime, nullable=True)
    tempo_cancelamento_minutos = Column(Integer, nullable=True)
    valor_taxa_cancelamento = Column(Float, nullable=True)
    motivo_cancelamento = Column(String, nullable=True)
    
    cliente = relationship("Usuario", foreign_keys=[cliente_id], back_populates="chamados_cliente")
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id], back_populates="chamados_barbeiro")
    servico = relationship("Servico", back_populates="chamados")
    barbearia = relationship("Barbearia", back_populates="chamados")
    cadeira = relationship("Cadeira", foreign_keys=[cadeira_id])
    avaliacoes = relationship("Avaliacao", back_populates="chamado")
    historico = relationship("ChamadoHistorico", back_populates="chamado", order_by="ChamadoHistorico.criado_em")
    pagamento = relationship("Pagamento", back_populates="chamado", uselist=False)


class AgendamentoAtivo(Base):
    """
    Snapshot de rastreamento em tempo real para um chamado ativo.

    Armazena as coordenadas mais recentes do cliente e do barbeiro para
    cálculo de ETA e atualização em tempo real na interface.
    """
    __tablename__ = "agendamentos_ativos"

    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"), unique=True, nullable=False, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)

    cliente_lat = Column(Float, nullable=True)
    cliente_lon = Column(Float, nullable=True)
    barbeiro_lat = Column(Float, nullable=True)
    barbeiro_lon = Column(Float, nullable=True)

    cliente_localizacao_em = Column(DateTime, nullable=True)
    barbeiro_localizacao_em = Column(DateTime, nullable=True)

    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    chamado = relationship("Chamado", foreign_keys=[chamado_id])
    cliente = relationship("Usuario", foreign_keys=[cliente_id])
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    barbearia = relationship("Barbearia", foreign_keys=[barbearia_id])

class Avaliacao(Base):
    __tablename__ = "avaliacoes"
    
    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    avaliador_id = Column(Integer, ForeignKey("usuarios.id"))  # quem avaliou
    avaliado_id = Column(Integer, ForeignKey("usuarios.id"))  # quem foi avaliado
    nota = Column(Integer)  # 1 a 5
    comentario = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    chamado = relationship("Chamado", back_populates="avaliacoes")
    avaliador = relationship("Usuario", foreign_keys=[avaliador_id])
    avaliado = relationship("Usuario", foreign_keys=[avaliado_id])

class Favorito(Base):
    __tablename__ = "favoritos"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))  # cliente
    favorito_id = Column(Integer, ForeignKey("usuarios.id"))  # barbeiro ou barbearia
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    usuario = relationship("Usuario", foreign_keys=[usuario_id])
    favorito = relationship("Usuario", foreign_keys=[favorito_id])

class Foto(Base):
    __tablename__ = "fotos"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))
    servico_id = Column(Integer, ForeignKey("servicos.id"), nullable=True)
    url = Column(String)
    descricao = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    usuario = relationship("Usuario")
    servico = relationship("Servico")

class Cupom(Base):
    __tablename__ = "cupons"
    
    id = Column(Integer, primary_key=True, index=True)
    codigo = Column(String, unique=True, index=True)
    desconto_percentual = Column(Float, nullable=True)  # ex: 10.0 para 10%
    desconto_fixo = Column(Float, nullable=True)  # ex: 5.0 para R$5
    valido_ate = Column(DateTime, nullable=True)
    uso_maximo = Column(Integer, nullable=True)
    uso_atual = Column(Integer, default=0)
    ativo = Column(Boolean, default=True)
    criado_em = Column(DateTime, default=datetime.utcnow)

class PontosFidelidade(Base):
    __tablename__ = "pontos_fidelidade"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))
    pontos = Column(Integer, default=0)
    nivel = Column(String, default="BRONZE")  # BRONZE, PRATA, OURO, PLATINA
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    usuario = relationship("Usuario")

class ChamadoHistorico(Base):
    __tablename__ = "chamados_historico"
    
    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    status_anterior = Column(String, nullable=True)
    status_novo = Column(String)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))  # quem fez a ação
    observacao = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    chamado = relationship("Chamado", back_populates="historico")
    usuario = relationship("Usuario")

class TokenRecuperacao(Base):
    __tablename__ = "tokens_recuperacao"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))
    token = Column(String, unique=True, index=True)
    usado = Column(Boolean, default=False)
    expira_em = Column(DateTime)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    usuario = relationship("Usuario")

    
    usuario = relationship("Usuario")

class MensagemChat(Base):
    __tablename__ = "mensagens_chat"
    
    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    remetente_id = Column(Integer, ForeignKey("usuarios.id"))
    mensagem = Column(String)
    lida = Column(Boolean, default=False)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    chamado = relationship("Chamado")
    remetente = relationship("Usuario")

class Pagamento(Base):
    """
    Registro simplificado de valores para auditoria.
    App NÃO processa pagamentos - apenas registra valores.
    Barbeiro/Barbearia cobram presencialmente e repassam os 15% da plataforma depois.
    """
    __tablename__ = "pagamentos"

    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"), unique=True)
    valor_total = Column(Float)  # Valor total do serviço
    taxa_plataforma = Column(Float)  # 15% para a plataforma (calculado automaticamente)
    valor_barbeiro = Column(Float)  # O quanto o barbeiro/barbearia pode negociar (85%)
    pago_em = Column(DateTime, nullable=True)  # Quando foi marcado como pago/concluído
    criado_em = Column(DateTime, default=datetime.utcnow)

    chamado = relationship("Chamado", back_populates="pagamento")


class Saque(Base):
    """Registro de saques solicitados por barbeiros"""
    __tablename__ = "saques"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), index=True)
    valor = Column(Float, nullable=False)  # Valor bruto solicitado
    valor_liquido = Column(Float, nullable=False)  # Depois de deduzir taxa
    taxa = Column(Float, default=0.0)  # 10% de taxa
    status = Column(String, default="pendente")  # pendente, processando, concluído, cancelado
    banco = Column(String, nullable=False)
    agencia = Column(CampoCriptografado, nullable=False)
    conta = Column(CampoCriptografado, nullable=False)
    tipo_conta = Column(String, default="corrente")  # corrente ou poupanca
    criado_em = Column(DateTime, default=datetime.utcnow)
    processado_em = Column(DateTime, nullable=True)
    cancelado_em = Column(DateTime, nullable=True)
    motivo_cancelamento = Column(String, nullable=True)

    usuario = relationship("Usuario")


class Disponibilidade(Base):
    __tablename__ = "disponibilidades"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"))
    inicio = Column(DateTime, default=datetime.utcnow)
    fim = Column(DateTime, nullable=False)
    raio_km = Column(Float, default=3.0)
    ativo = Column(Boolean, default=True)
    criado_em = Column(DateTime, default=datetime.utcnow)

    usuario = relationship("Usuario")


# ==========================================
# NOVOS MODELOS - BARBERMOVIE
# ==========================================

class Freelancer(Base):
    """Modelo para freelancers (barbeiros independentes)"""
    __tablename__ = "freelancers"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), unique=True)
    tempo_experiencia_anos = Column(Integer, nullable=False)  # Anos de experiência
    nivel_tecnico = Column(String, nullable=False, default=NivelTecnico.INTERMEDIARIO)
    comissao_ativa = Column(Boolean, default=False)  # True após 1º mês grátis
    data_cadastro = Column(DateTime, default=datetime.utcnow)
    status_pausado = Column(Boolean, default=False)  # Pausar atendimentos (ex: almoço)
    latitude = Column(Float, nullable=True)  # Localização atual
    longitude = Column(Float, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    usuario = relationship("Usuario")
    especialidades = relationship("EspecialidadeFreelancer", back_populates="freelancer")
    portfolio = relationship("PortfolioFreelancer", back_populates="freelancer")
    avaliacoes_recebidas = relationship("AvaliacaoFreelancer", back_populates="freelancer")


class EspecialidadeFreelancer(Base):
    """Especialidades do freelancer (corte, barba, sobrancelha, facial, química)"""
    __tablename__ = "especialidades_freelancer"
    
    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("freelancers.id"))
    tipo = Column(String, nullable=False)  # corte, barba, sobrancelha, facial, quimica
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    freelancer = relationship("Freelancer", back_populates="especialidades")


class PortfolioFreelancer(Base):
    """Portfólio de fotos do freelancer (obrigatório)"""
    __tablename__ = "portfolio_freelancer"
    
    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("freelancers.id"))
    tipo_servico = Column(String, nullable=False)  # corte, barba, facial
    url_imagem = Column(String, nullable=False)
    descricao = Column(String, nullable=True)
    ordem = Column(Integer, default=0)  # Para ordenação
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    freelancer = relationship("Freelancer", back_populates="portfolio")


class Cadeira(Base):
    """Cadeiras da barbearia (disponíveis para freelancers)"""
    __tablename__ = "cadeiras"
    
    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"))
    chamado_id = Column(Integer, ForeignKey("chamados.id"), nullable=True)  # Qual chamado está usando essa cadeira
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    numero = Column(Integer, nullable=False)  # Número/nome da cadeira
    status = Column(String, default=StatusCadeira.DISPONIVEL)  # disponivel, bloqueada, ocupada
    acionada_em = Column(DateTime, nullable=True)  # Quando foi acionada para barbeiros
    ocupada_em = Column(DateTime, nullable=True)
    liberada_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    barbearia = relationship("Barbearia", back_populates="cadeiras")
    freelancer = relationship("Usuario", foreign_keys=[freelancer_id])
    chamado = relationship("Chamado", foreign_keys=[chamado_id])
    chamado = relationship("Chamado", foreign_keys=[chamado_id])

    @property
    def freelancer_nome(self) -> str | None:
        return self.freelancer.nome if self.freelancer else None

    @property
    def clientes_app_liberado(self) -> bool | None:
        """Estado do cadeado do freelancer presente nesta cadeira (None se não se aplica)."""
        f = self.freelancer
        if not f or not f.presente_em_local or f.barbearia_atual_id != self.barbearia_id:
            return None
        return not freelancer_bloqueado_para_clientes_app(f)


class Assinatura(Base):
    """Assinatura mensal da barbearia com cálculo progressivo por cadeira"""
    __tablename__ = "assinaturas"
    
    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), unique=True)
    quantidade_cadeiras = Column(Integer, default=1)  # Número de cadeiras
    valor_mensal = Column(Float, nullable=False)  # Valor calculado e fixado
    plano = Column(String, default="basico")  # Futuro: planos diferentes
    valor = Column(Float, default=49.90)  # Deprecated: usar valor_mensal
    status = Column(String, default="ativa")  # ativa, cancelada, vencida
    ativa = Column(Boolean, default=True)  # Status simplificado
    proximo_vencimento = Column(DateTime, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizada_em = Column(DateTime, default=datetime.utcnow)  # Atualizado manualmente via API
    cancelado_em = Column(DateTime, nullable=True)
    
    barbearia = relationship("Barbearia")


class Comissao(Base):
    """Comissões do freelancer (10% sobre atendimentos via app)"""
    __tablename__ = "comissoes"
    
    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("freelancers.id"))
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    valor_servico = Column(Float, nullable=False)
    comissao_percentual = Column(Float, default=10.0)  # 10%
    valor_comissao = Column(Float, nullable=False)
    status = Column(String, default="pendente")  # pendente, pago
    pago_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    freelancer = relationship("Freelancer")
    chamado = relationship("Chamado")


class AvaliacaoFreelancer(Base):
    """Avaliações recebidas pelo freelancer (de clientes e barbearias)"""
    __tablename__ = "avaliacoes_freelancer"
    
    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("freelancers.id"))
    avaliador_id = Column(Integer, ForeignKey("usuarios.id"))
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    nota = Column(Integer, nullable=False)  # 1-5
    comentario = Column(String, nullable=True)
    tipo_avaliador = Column(String, nullable=False)  # cliente, barbearia
    # Diária (cadeiras_acionadas.id) que liberou esta avaliação: no máximo 1 por avaliador por diária.
    vaga_id = Column(Integer, nullable=True, index=True)
    # Campos específicos para avaliação de barbeiro
    foto_corte_url = Column(String, nullable=True)  # URL da foto do corte realizado
    tempo_real_servico_min = Column(Integer, nullable=True)  # Tempo em minutos
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    # ✅ CONTROLE ADMIN - Avaliações problemáticas
    bloqueada_por_admin = Column(Boolean, default=False)  # Admin bloqueou esta avaliação
    motivo_bloqueio = Column(String, nullable=True)  # Motivo do bloqueio
    bloqueada_em = Column(DateTime, nullable=True)  # Quando foi bloqueada
    revisada_por_admin_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)  # Qual admin revisou
    
    freelancer = relationship("Freelancer", back_populates="avaliacoes_recebidas")
    avaliador = relationship("Usuario", foreign_keys=[avaliador_id])
    chamado = relationship("Chamado")
    admin_revisor = relationship("Usuario", foreign_keys=[revisada_por_admin_id])


class AvaliacaoBarbearia(Base):
    """Avaliações recebidas pela barbearia (de clientes e freelancers)"""
    __tablename__ = "avaliacoes_barbearia"
    
    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"))
    avaliador_id = Column(Integer, ForeignKey("usuarios.id"))
    chamado_id = Column(Integer, ForeignKey("chamados.id"))
    nota = Column(Integer, nullable=False)  # 1-5
    comentario = Column(String, nullable=True)
    tipo_avaliador = Column(String, nullable=False)  # cliente, freelancer
    # Diária (cadeiras_acionadas.id) que liberou esta avaliação: no máximo 1 por avaliador por diária.
    vaga_id = Column(Integer, nullable=True, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    # ✅ CONTROLE ADMIN - Avaliações problemáticas
    bloqueada_por_admin = Column(Boolean, default=False)  # Admin bloqueou esta avaliação
    motivo_bloqueio = Column(String, nullable=True)  # Motivo do bloqueio
    bloqueada_em = Column(DateTime, nullable=True)  # Quando foi bloqueada
    revisada_por_admin_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)  # Qual admin revisou
    
    barbearia = relationship("Barbearia", back_populates="avaliacoes_recebidas")
    avaliador = relationship("Usuario", foreign_keys=[avaliador_id])
    chamado = relationship("Chamado")
    admin_revisor = relationship("Usuario", foreign_keys=[revisada_por_admin_id])
class HistoricoAnaliseCadastro(Base):
    """Linha do tempo da análise do cadastro pelo ADM: RECUSADO, NOVA_ANALISE, APROVADO."""
    __tablename__ = "historico_analise_cadastro"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    evento = Column(String(20), nullable=False)
    admin_id = Column(Integer, nullable=True)  # quem decidiu (None no pedido de nova análise)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class Notificacao(Base):
    """Notificações do sistema para usuários"""
    __tablename__ = "notificacoes"
    
    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    titulo = Column(String, nullable=False)
    mensagem = Column(String, nullable=False)
    tipo = Column(String, nullable=False)  # novo_chamado, chamado_aceito, perfil_aprovado, etc
    lido = Column(Boolean, default=False, index=True)
    referencia_id = Column(Integer, nullable=True)  # ID do chamado, agendamento, etc
    criado_em = Column(DateTime, default=datetime.utcnow, index=True)
    
    usuario = relationship("Usuario", foreign_keys=[usuario_id])


class InteresseAtendimento(Base):
    """
    Log de demonstracoes de interesse: cliente abriu o perfil de uma
    barbearia sem nenhuma cadeira disponivel no momento. Somente contagem
    agregada para o dono (via notificacao) - nunca vira solicitacao, chamado
    ou qualquer acao real.
    """
    __tablename__ = "interesses_atendimento"

    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, index=True)


class PrecoCustomizado(Base):
    """Preços customizados de barbeiros para serviços"""
    __tablename__ = "precos_customizados"
    
    id = Column(Integer, primary_key=True, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    servico_id = Column(Integer, ForeignKey("servicos.id"), nullable=False, index=True)
    preco_original = Column(Float, nullable=False)
    preco_customizado = Column(Float, nullable=False)
    desconto_percentual = Column(Float, default=0)  # Desconto em %
    ativo = Column(Boolean, default=True, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    servico = relationship("Servico")


# ==========================================
# MODELOS DE RASTREAMENTO FINANCEIRO
# ==========================================

class TipoTransacao(str, enum.Enum):
    """Tipos de transações financeiras no sistema"""
    COMISSAO_FREELANCER = "comissao_freelancer"  # 40% para o barbeiro
    COMISSAO_BARBEARIA = "comissao_barbearia"    # 50% para o dono da barbearia
    TAXA_PLATAFORMA = "taxa_plataforma"          # 10% para a BarberMovie
    PAGAMENTO_ASSINATURA = "pagamento_assinatura"  # Mensalidade das cadeiras
    SAQUE_PROCESSADO = "saque_processado"        # Quando um saque é concluído
    DEVOLUCAO = "devolucao"                      # Devolução por cancelamento


class CarteiraBarbeiro(Base):
    """Saldo virtual do barbeiro para controle de ganhos e débito de comissão."""
    __tablename__ = "carteiras"

    id = Column(Integer, primary_key=True, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, unique=True, index=True)
    saldo = Column(Float, default=0.0, nullable=False)
    limite_negativo = Column(Float, default=-50.0, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    movimentacoes = relationship("HistoricoMovimentacaoFinanceira", back_populates="carteira")


class HistoricoMovimentacaoFinanceira(Base):
    """Auditoria linha a linha de cada crédito/débito aplicado na carteira do barbeiro."""
    __tablename__ = "historico_movimentacoes"

    id = Column(Integer, primary_key=True, index=True)
    carteira_id = Column(Integer, ForeignKey("carteiras.id"), nullable=False, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"), nullable=True, index=True)
    tipo = Column(String, nullable=False, index=True)
    descricao = Column(String, nullable=False)
    valor = Column(Float, nullable=False)
    saldo_antes = Column(Float, nullable=False)
    saldo_depois = Column(Float, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, index=True)
    # Fechamento diário (21:00) em que esta movimentação entrou no valor cobrado
    fechamento_id = Column(Integer, ForeignKey("fechamentos_diarios_freelancer.id"), nullable=True, index=True)

    carteira = relationship("CarteiraBarbeiro", back_populates="movimentacoes")
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    chamado = relationship("Chamado", foreign_keys=[chamado_id])


class Corte(Base):
    """
    Registro de cada serviço realizado na plataforma.
    
    PROPÓSITO: Tabela central que conecta cliente, barbeiro, barbearia e pagamento.
    Quando um cliente finaliza o pagamento no checkout, cria-se um registro aqui.
    
    SEGURANÇA: Snapshot dos valores no momento do serviço (não mudam se regras mudarem depois)
    """
    __tablename__ = "cortes"
    
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    servico_id = Column(Integer, ForeignKey("servicos.id"), nullable=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"), nullable=True)
    
    # --- VALORES (Snapshot do momento do serviço) ---
    valor_total = Column(Float, nullable=False)  # Valor total cobrado do cliente
    metodo_pagamento = Column(String, nullable=False)  # PIX, CARTAO, DINHEIRO
    status_pagamento = Column(String, default="aprovado")  # aprovado, pendente, falhou
    
    # --- TIMESTAMPS ---
    data_criacao = Column(DateTime, default=datetime.utcnow, index=True)
    data_conclusao = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    cliente = relationship("Usuario", foreign_keys=[cliente_id])
    freelancer = relationship("Usuario", foreign_keys=[freelancer_id])
    barbearia = relationship("Barbearia")
    servico = relationship("Servico")
    chamado = relationship("Chamado")
    transacoes = relationship("TransacaoFinanceira", back_populates="corte")


class TransacaoFinanceira(Base):
    """
    Registro de CADA movimentação de dinheiro no sistema.
    
    PROPÓSITO: Para cada "Corte" realizado, o sistema gera AUTOMATICAMENTE 3 transações:
    - 40% para o freelancer (comissão)
    - 50% para o dono da barbearia
    - 10% para a plataforma BarberMovie
    
    AUDITORIA: Se um barbeiro reclamar que não recebeu, você consegue:
    1. Ver qual foi o valor destinado a ele
    2. Ver o status do repasse (concluído, pendente, falhou)
    3. Rastrear problemas no gateway de pagamento
    """
    __tablename__ = "transacoes_financeiras"
    
    id = Column(Integer, primary_key=True, index=True)
    corte_id = Column(Integer, ForeignKey("cortes.id"), nullable=True, index=True)
    
    # --- DESTINATÁRIO ---
    recebedor_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)  # Quem recebe o dinheiro
    tipo = Column(String, nullable=False, index=True)  # comissao_freelancer, comissao_barbearia, taxa_plataforma, etc
    
    # --- VALORES ---
    valor = Column(Float, nullable=False)  # Valor da transação
    percentual = Column(Float, nullable=False)  # Percentual aplicado (70%, 20%, 10%, etc)
    
    # --- STATUS DO REPASSE ---
    status_repasse = Column(String, default="concluido", index=True)  # concluido, pendente, falhou, revertido
    data_repasse = Column(DateTime, nullable=True)  # Quando foi repassado efetivamente
    motivo_falha = Column(String, nullable=True)  # Descrição se falhou
    
    # --- TIMESTAMPS ---
    data_transacao = Column(DateTime, default=datetime.utcnow, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    corte = relationship("Corte", back_populates="transacoes")
    recebedor = relationship("Usuario", foreign_keys=[recebedor_id])


class ContaPagamentoUsuario(Base):
    """Conta de recebimento usada no repasse por usuario."""
    __tablename__ = "contas_pagamento_usuarios"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, unique=True, index=True)
    chave_pix = Column(CampoCriptografado, nullable=True)
    banco = Column(String, nullable=True)
    agencia = Column(CampoCriptografado, nullable=True)
    conta = Column(CampoCriptografado, nullable=True)
    tipo_conta = Column(String, default="corrente")
    titular_nome = Column(String, nullable=True)
    titular_documento = Column(CampoCriptografado, nullable=True)
    ativo = Column(Boolean, default=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    usuario = relationship("Usuario", foreign_keys=[usuario_id])


class ConfiguracaoRepasseUsuario(Base):
    """Preferencia de periodicidade de repasse para cada usuario."""
    __tablename__ = "configuracoes_repasse_usuarios"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, unique=True, index=True)
    frequencia_repasse = Column(String, default="semanal")  # diario | semanal | mensal
    dia_semana_repasse = Column(Integer, default=1)  # 0=segunda ... 6=domingo
    dia_mes_repasse = Column(Integer, default=5)  # 1..28
    ativo = Column(Boolean, default=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    usuario = relationship("Usuario", foreign_keys=[usuario_id])


class ConfiguracaoSplitPagamento(Base):
    """Configuracao de percentuais e conta de deposito da plataforma."""
    __tablename__ = "configuracoes_split_pagamento"

    id = Column(Integer, primary_key=True, index=True)
    percentual_barbeiro = Column(Float, default=40.0)
    percentual_barbearia = Column(Float, default=50.0)
    percentual_barbermove = Column(Float, default=10.0)

    recebedor_plataforma_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)
    deposito_nome = Column(String, nullable=True)
    deposito_chave_pix = Column(String, nullable=True)
    deposito_banco = Column(String, nullable=True)
    deposito_agencia = Column(String, nullable=True)
    deposito_conta = Column(String, nullable=True)

    atualizado_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    atualizado_por = relationship("Usuario", foreign_keys=[atualizado_por_id])
    recebedor_plataforma = relationship("Usuario", foreign_keys=[recebedor_plataforma_id])


class AssinaturaBarbearia(Base):
    """
    Registro mensal da assinatura da barbearia com cálculo progressivo por cadeira.
    
    PROPÓSITO: Armazenar o número de cadeiras ativas (1-20).
    Todo mês, o sistema:
    1. Lê o número de cadeiras
    2. Calcula quanto custa cada cadeira (com desconto progressivo)
    3. Gera a cobrança mensal
    
    TABELA DE PREÇOS (Fixed):
    - 1ª cadeira: R$ 47,90
    - 2ª cadeira: R$ 37,90
    - 3ª cadeira: R$ 30,90
    - 4ª cadeira: R$ 23,90
    - 5ª cadeira: R$ 19,90
    - 6ª em diante: R$ 17,90 (piso mínimo)
    
    Exemplos:
    - 1 cadeira: R$ 47,90/mês
    - 2 cadeiras: R$ 85,80/mês
    - 3 cadeiras: R$ 113,70/mês
    - 5 cadeiras: R$ 152,50/mês
    - 10 cadeiras: R$ 242,00/mês
    """
    __tablename__ = "assinaturas_barbearia"
    
    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), unique=True, nullable=False, index=True)
    
    # --- CADEIRAS (Número ativo) ---
    quantidade_cadeiras = Column(Integer, default=1, nullable=False)  # 1-20
    
    # --- VALORES (Calculado mediante tabela progressiva) ---
    valor_mensalidade = Column(Float, nullable=False)  # Valor total mensal (soma de todas as cadeiras)
    valor_por_cadeira = Column(String, nullable=True)  # JSON com breakdown: [47.90, 37.90, 30.90, ...]
    economia_mensal = Column(Float, default=0.0)  # Quanto economiza vs 1ª cadeira (incentivo)
    
    # --- VENCIMENTO ---
    dia_vencimento = Column(Integer, default=10, nullable=False)  # Dia do mês para cobrar
    proximo_vencimento = Column(DateTime, nullable=False)  # Data exata do próximo vencimento
    
    # --- STATUS ---
    status = Column(String, default="ativa", index=True)  # ativa, inadimplente, cancelada, suspensa
    motivo_suspensao = Column(String, nullable=True)  # Motivo se suspenso
    metodo_pagamento_preferido = Column(String, nullable=True)  # pix, cartao, cartao_credito, cartao_debito, boleto, dinheiro
    
    # --- TIMESTAMPS ---
    ultima_atualizacao = Column(DateTime, default=datetime.utcnow)  # Quando quantidade_cadeiras foi alterado
    criado_em = Column(DateTime, default=datetime.utcnow)
    cancelado_em = Column(DateTime, nullable=True)  # Quando foi cancelado (se foi)
    
    # Relationships
    barbearia = relationship("Barbearia")
    faturas = relationship("FaturaAssinatura", back_populates="assinatura")
    cadeiras_contratadas = relationship("CadeiraContratada", back_populates="assinatura")


class CadeiraContratada(Base):
    """Controle individual de cobrança por cadeira contratada."""
    __tablename__ = "cadeiras_contratadas"

    id = Column(Integer, primary_key=True, index=True)
    assinatura_id = Column(Integer, ForeignKey("assinaturas_barbearia.id"), nullable=False, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)

    numero_referencia = Column(Integer, nullable=False)  # Número sequencial no histórico da barbearia
    origem_contratacao = Column(String, default=OrigemContratacaoCadeira.COMPRA_INICIAL.value, nullable=False)
    valor_mensal = Column(Float, nullable=False)

    data_contratacao = Column(DateTime, nullable=False)  # UTC
    # Fim do período pago (UTC). A cadeira vale até aqui; ver app/vencimento_cadeiras.py.
    data_proxima_cobranca = Column(DateTime, nullable=False, index=True)
    # Início do período em curso (UTC). Só muda quando a cadeira, já vencida, é paga de novo
    # (o novo mês conta do pagamento). None = período ancorado na contratação.
    data_inicio_periodo = Column(DateTime, nullable=True)

    ativa = Column(Boolean, default=True, index=True)
    cancelada_em = Column(DateTime, nullable=True)

    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("barbearia_id", "numero_referencia", name="uq_cadeira_contratada_num_ref"),
    )

    assinatura = relationship("AssinaturaBarbearia", back_populates="cadeiras_contratadas")
    barbearia = relationship("Barbearia")


class GratuidadeCadeira(Base):
    """
    30 dias grátis na 1ª cadeira do proprietário (regras em app/gratuidade_cadeira.py).
    Uma linha por dono e por barbearia, para sempre: é o que impede ganhar o benefício de novo.
    Datas em UTC sem fuso, como o resto do banco.
    """
    __tablename__ = "gratuidades_cadeira"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), unique=True, nullable=False, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), unique=True, nullable=False, index=True)
    # Cadeira beneficiada (a cadeira contratada que nasce com vencimento no fim da gratuidade).
    cadeira_contratada_id = Column(Integer, ForeignKey("cadeiras_contratadas.id"), nullable=True)

    cadastro_concluido_em = Column(DateTime, nullable=False)
    inicio_em = Column(DateTime, nullable=False)
    fim_em = Column(DateTime, nullable=False)

    # GRATUITO | EXPIRADO | CONVERTIDO (em assinatura paga)
    status = Column(String, default="GRATUITO", nullable=False, index=True)
    expirado_em = Column(DateTime, nullable=True)
    convertido_em = Column(DateTime, nullable=True)

    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class FaturaAssinatura(Base):
    """
    Registro de cada fatura mensal gerada para a barbearia.
    
    PROPÓSITO: Histórico de cobranças.
    Todo mês, o sistema gera uma fatura baseado na AssinaturaBarbearia.
    Registra se foi pago, quando vence, se está vencida, etc.
    """
    __tablename__ = "faturas_assinatura"
    
    id = Column(Integer, primary_key=True, index=True)
    assinatura_id = Column(Integer, ForeignKey("assinaturas_barbearia.id"), nullable=False, index=True)
    
    # --- PERÍODO DA FATURA ---
    mes_referencia = Column(String, nullable=False)  # YYYY-MM (ex: 2026-03)
    data_inicio_periodo = Column(DateTime, nullable=False)
    data_fim_periodo = Column(DateTime, nullable=False)
    
    # --- VALORES ---
    valor_fatura = Column(Float, nullable=False)  # Valor cobrado
    quantidade_cadeiras = Column(Integer, nullable=False)  # Snapshot de cadeiras no mês
    descricao_cobrada = Column(String, nullable=True)  # Descrição do que foi cobrado
    
    # --- PAGAMENTO ---
    data_vencimento = Column(DateTime, nullable=False)  # Quando vence a fatura
    data_pagamento = Column(DateTime, nullable=True)  # Quando foi pago
    status = Column(String, default="pendente", index=True)  # pendente, pago, vencido, cancelado
    metodo_pagamento = Column(String, nullable=True)  # Como foi pago (se já foi)
    
    # --- TIMESTAMPS ---
    criada_em = Column(DateTime, default=datetime.utcnow)
    atualizada_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    assinatura = relationship("AssinaturaBarbearia", back_populates="faturas")


# ============================================================================
# 📍 MODELO ON-DEMAND: RADAR EM TEMPO REAL PARA BARBEIROS (ESTILO UBER)
# ============================================================================

class RadarFreelancer(Base):
    """
    Rastreamento em tempo real da localização e disponibilidade de barbeiros.
    
    Funciona como um "radar" - o barbeiro abre o app, clica "Ficar Online"
    e a localização dele é constantemente atualizada via GPS.
    
    O sistema usa isso para fazer matches instantâneos com clientes próximos.
    
    Arquitetura: On-Demand (sob demanda), exatamente como Uber.
    """
    __tablename__ = "radar_freelancer"
    
    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), unique=True, nullable=False, index=True)
    
    # Status: Barbeiro clicou o botão "Ficar Online"?
    is_online = Column(Boolean, default=False, index=True)
    
    # Status: Barbeiro está em atendimento neste momento?
    em_atendimento = Column(Boolean, default=False, index=True)
    
    # ✅ NOVO: Timestamp de quando o barbeiro estará livre (liberação automática)
    ocupado_ate = Column(DateTime, nullable=True, index=True)
    
    # Localização atual (GPS do celular)
    latitude = Column(Float, nullable=True)  # Precisão: até 8 casas decimais
    longitude = Column(Float, nullable=True)  # Precisão: até 8 casas decimais
    
    # Quando a localização foi atualizada pela última vez
    localizacao_atualizada_em = Column(DateTime, nullable=True)
    
    # Qual barbearia ele está atendendo no momento (se em_atendimento = True)
    barbearia_atendimento_id = Column(Integer, ForeignKey("barbearias.id"), nullable=True)
    
    # Cliente que está sendo atendido
    cliente_atendimento_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)
    
    # Timestamps de controle
    criado_em = Column(DateTime, default=datetime.utcnow)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    freelancer = relationship("Usuario", foreign_keys=[freelancer_id], backref="radar")


class SolicitacaoBarbeiro(Base):
    """
    Pedido On-Demand de um cliente buscando barbeiro próximo.
    
    Fluxo:
    1. Cliente ou barbearia clica "Solicitar Barbeiro Agora"
    2. Sistema envia notificações para todos os barbeiros próximos
    3. Primeiro a aceitar ganha o serviço
    4. Status muda de 'aguardando_resposta' para 'aceito' ou 'recusado'
    """
    __tablename__ = "solicitacoes_barbeiro"
    
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=True, index=True)
    
    # Localização onde o serviço será realizado
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    endereco = Column(String, nullable=True)  # Descrição do local (ex: "Rua das Flores, 123")
    
    # Raio de busca em km (quanto mais longe, menos urgente)
    raio_km = Column(Float, default=5.0)  # Padrão: 5 km
    
    # Qual barbeiro aceitou (se houver)
    barbeiro_aceito_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)
    
    # Status do pedido
    status = Column(String, default="aguardando_resposta", index=True)
    # Valores: aguardando_resposta, aceito, recusado_por_todos, cancelado, concluido
    
    # Valor ofertado/acordado
    valor_oferta = Column(Float, nullable=True)
    
    # Detalhes do serviço
    tipo_servico = Column(String, nullable=True)  # "corte", "barba", "combo", etc
    observacoes = Column(String, nullable=True)  # Notas especiais do cliente
    
    # Timestamps
    criado_em = Column(DateTime, default=datetime.utcnow, index=True)
    aceito_em = Column(DateTime, nullable=True)
    concluido_em = Column(DateTime, nullable=True)
    
    # Relacionamentos
    cliente = relationship("Usuario", foreign_keys=[cliente_id], backref="solicitacoes_como_cliente")
    barbearia = relationship("Barbearia", foreign_keys=[barbearia_id])
    barbeiro_aceito = relationship("Usuario", foreign_keys=[barbeiro_aceito_id], backref="solicitacoes_aceitas")
    visualizacoes = relationship("RequestView", back_populates="solicitacao", cascade="all, delete-orphan")


class CadeiraAcionada(Base):
    """
    Evento de vaga relampago acionada pela barbearia para aceite em tempo real.

    Fluxo principal:
    - status='disponivel': vaga aberta para barbeiros/clientes elegiveis. Barbeiros
      podem se candidatar (CadeiraAcionadaCandidatura) sem mudar este status.
    - status='aguardando_desbloqueio': a barbearia escolheu um candidato com a cadeira
      bloqueada; ele so assume a cadeira quando o dono desbloquear (ver app/vagas.py).
    - status='ocupada_por_barbeiro': a barbearia escolheu um candidato, que assumiu
      a cadeira.
    - status='reservada_por_cliente': cliente reservou atendimento imediato.
    - status='expirada': tempo limite encerrado sem aceite valido.
    """

    __tablename__ = "cadeiras_acionadas"

    id = Column(Integer, primary_key=True, index=True)
    barbearia_id = Column(Integer, ForeignKey("barbearias.id"), nullable=False, index=True)
    cadeira_id = Column(Integer, ForeignKey("cadeiras.id"), nullable=True, index=True)

    status = Column(String, default="disponivel", index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)

    raio_km = Column(Float, default=5.0)
    tipo_servico = Column(String, nullable=True)
    valor_oferta = Column(Float, nullable=True)
    observacoes = Column(String, nullable=True)
    # So na vaga de diaria: percentual de cada servico que o dono oferece ao freelancer (0 a 100),
    # definido no anuncio. E so o combinado exibido na vaga: nao entra na divisao financeira.
    percentual_freelancer = Column(Float, nullable=True)
    # Vaga de diaria enviada direto a um freelancer: so ele ve, e avisado e responde.
    # None = anuncio geral (comportamento original).
    convidado_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, index=True)

    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    limite_chegada = Column(DateTime, nullable=True, index=True)
    expira_em = Column(DateTime, nullable=True, index=True)

    barbearia = relationship("Barbearia", foreign_keys=[barbearia_id])
    cadeira = relationship("Cadeira", foreign_keys=[cadeira_id])
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    convidado = relationship("Usuario", foreign_keys=[convidado_id])
    cliente = relationship("Usuario", foreign_keys=[cliente_id])


class CadeiraAcionadaCandidatura(Base):
    """
    Candidatura de um freelancer a uma vaga relampago (CadeiraAcionada) ainda
    disponivel. Registra apenas o interesse - nao muda o status da vaga nem
    coloca o freelancer na cadeira. Somente a barbearia dona da vaga escolhe,
    entre os candidatos, quem assume (ver escolher_freelancer_cadeira_acionada).
    """

    __tablename__ = "cadeiras_acionadas_candidaturas"

    id = Column(Integer, primary_key=True, index=True)
    vaga_id = Column(Integer, ForeignKey("cadeiras_acionadas.id"), nullable=False, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    # CANDIDATURA_ENVIADA | SELECIONADO_AGUARDANDO_CONFIRMACAO | CONFIRMADO | RECUSADO_PELO_FREELANCER
    # | CANCELADO_PELO_PROPRIETARIO | DESISTENCIA_PELO_FREELANCER (constantes em app/vagas_selecao.py).
    # Presença na barbearia continua em Usuario.presente_em_local / vaga ocupada_por_barbeiro.
    status = Column(String(40), nullable=False, default="CANDIDATURA_ENVIADA", index=True)
    status_atualizado_em = Column(DateTime, nullable=True)

    vaga = relationship("CadeiraAcionada")
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])


class CodigoVerificacaoEmail(Base):
    """Código de 6 dígitos do cadastro (app/verificacao_email.py). Só o HMAC, nunca o código."""
    __tablename__ = "codigos_verificacao_email"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), nullable=False, index=True)
    codigo_hash = Column(String(64), nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    expira_em = Column(DateTime, nullable=False)
    usado_em = Column(DateTime, nullable=True)
    invalidado = Column(Boolean, default=False, nullable=False)
    tentativas = Column(Integer, default=0, nullable=False)


class EventoSelecaoVaga(Base):
    """
    Histórico das ações sobre a seleção de um freelancer numa vaga (só inserção, para o ADM):
    seleção, confirmação, recusa, cancelamento pelo proprietário e desistência do freelancer.
    Sem FK em vaga/candidatura: o registro sobrevive à remoção delas.
    """
    __tablename__ = "eventos_selecao_vaga"

    id = Column(Integer, primary_key=True, index=True)
    vaga_id = Column(Integer, nullable=False, index=True)
    barbearia_id = Column(Integer, nullable=True, index=True)
    freelancer_id = Column(Integer, nullable=True, index=True)
    candidatura_id = Column(Integer, nullable=True)
    autor_id = Column(Integer, nullable=False, index=True)  # quem fez a ação (dono ou freelancer)
    tipo = Column(String(40), nullable=False, index=True)
    estado_anterior = Column(String(40), nullable=True)  # status da vaga no momento da ação
    estado_novo = Column(String(40), nullable=True)
    motivo = Column(String(60), nullable=True)
    motivo_detalhe = Column(String(500), nullable=True)
    dia_diaria = Column(Date, nullable=True)
    credito_devolvido = Column(Float, nullable=True)  # valor devolvido ao freelancer nesta ação
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class ConexaoDiaria(Base):
    """
    Histórico de conexões do ADM (app/conexoes_diaria.py): uma linha por diária CONFIRMADA pelo
    freelancer, criada na própria transação da confirmação. Nunca é apagada: cancelamento e
    desistência só mudam o status. Nomes guardados como estavam na confirmação; sem FK, para o
    registro sobreviver à remoção da vaga ou dos usuários.
    """
    __tablename__ = "conexoes_diaria"
    __table_args__ = (UniqueConstraint("vaga_id", "freelancer_id", name="uq_conexao_diaria_vaga_freelancer"),)

    id = Column(Integer, primary_key=True, index=True)
    vaga_id = Column(Integer, nullable=False, index=True)
    candidatura_id = Column(Integer, nullable=True)
    barbearia_id = Column(Integer, nullable=True, index=True)
    proprietario_id = Column(Integer, nullable=True, index=True)
    freelancer_id = Column(Integer, nullable=False, index=True)
    barbearia_nome = Column(String(255), nullable=True)
    proprietario_nome = Column(String(255), nullable=True)
    freelancer_nome = Column(String(255), nullable=True)
    cadeira_numero = Column(Integer, nullable=True)
    dia_diaria = Column(Date, nullable=True, index=True)
    # CONFIRMADA | CANCELADA_PELO_PROPRIETARIO | CANCELADA_PELO_FREELANCER | ENCERRADA_SEM_CHEGADA
    status = Column(String(40), nullable=False, default="CONFIRMADA", index=True)
    confirmada_em = Column(DateTime, nullable=False, index=True)
    chegada_em = Column(DateTime, nullable=True)  # freelancer assumiu a cadeira (vaga ocupada)
    presenca_em = Column(DateTime, nullable=True)  # ficou PRESENTE na barbearia (automático na confirmação)
    saida_em = Column(DateTime, nullable=True)  # presença encerrada (mudou para online/offline)
    cancelada_em = Column(DateTime, nullable=True)
    cancelada_por_id = Column(Integer, nullable=True)
    motivo_cancelamento = Column(String(600), nullable=True)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class MensagemVaga(Base):
    """Chat privado da vaga: dono da barbearia e freelancer escolhido (ver routes_vaga_chat.py)."""

    __tablename__ = "mensagens_vaga"

    id = Column(Integer, primary_key=True, index=True)
    vaga_id = Column(Integer, ForeignKey("cadeiras_acionadas.id"), nullable=False, index=True)
    remetente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    mensagem = Column(String, nullable=False)
    lida = Column(Boolean, default=False, nullable=False, index=True)
    lida_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    vaga = relationship("CadeiraAcionada")
    remetente = relationship("Usuario", foreign_keys=[remetente_id])


class NotificacaoBarbeiro(Base):
    """
    Log de notificações enviadas aos barbeiros.
    
    Cada vez que um cliente solicita um barbeiro próximo, cria registros
    nessa tabela para rastrear quem foi notificado, quem respondeu, etc.
    """
    __tablename__ = "notificacoes_barbeiro"
    
    id = Column(Integer, primary_key=True, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    solicitacao_id = Column(Integer, ForeignKey("solicitacoes_barbeiro.id"), nullable=False)
    
    # Distância entre barbeiro e cliente (em km)
    distancia_km = Column(Float, nullable=True)
    
    # A notificação foi aceitá ou recusada?
    resposta = Column(String, nullable=True)  # None, "aceito", "recusado"
    
    # Timestamps
    enviada_em = Column(DateTime, default=datetime.utcnow)
    respondida_em = Column(DateTime, nullable=True)
    
    # Relacionamentos
    barbeiro = relationship("Usuario", foreign_keys=[barbeiro_id])
    solicitacao = relationship("SolicitacaoBarbeiro")


class RequestView(Base):
    """Registro de visualização/recebimento de uma solicitação on-demand."""

    __tablename__ = "request_views"
    __table_args__ = (
        UniqueConstraint("request_id", "freelancer_id", name="uq_request_views_request_freelancer"),
    )

    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(Integer, ForeignKey("solicitacoes_barbeiro.id"), nullable=False, index=True)
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    viewed_at = Column(DateTime, default=datetime.utcnow, index=True)

    solicitacao = relationship("SolicitacaoBarbeiro", back_populates="visualizacoes")
    freelancer = relationship("Usuario", foreign_keys=[freelancer_id])


class FechamentoDiarioFreelancer(Base):
    """
    Fechamento diário da carteira do freelancer (21:00 de São Paulo).

    Prazo de pagamento via Pix: até 22:00 do mesmo dia. Depois disso, enquanto o
    ADM não confirmar o pagamento, o freelancer fica travado em OFFLINE.
    O bloqueio é derivado desta tabela (status != confirmado e prazo vencido).
    """
    __tablename__ = "fechamentos_diarios_freelancer"
    __table_args__ = (
        UniqueConstraint("freelancer_id", "data_referencia", name="uq_fechamento_freelancer_data"),
    )

    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    data_referencia = Column(Date, nullable=False, index=True)  # dia (calendário de São Paulo)
    valor_devido = Column(Float, nullable=False)
    # pendente | aguardando_confirmacao | recusado | confirmado
    status = Column(String, default="pendente", nullable=False, index=True)
    fechado_em = Column(DateTime, default=datetime.utcnow)
    pagamento_informado_em = Column(DateTime, nullable=True)
    decidido_em = Column(DateTime, nullable=True)
    decidido_por_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True)

    freelancer = relationship("Usuario", foreign_keys=[freelancer_id])
    # Atendimentos/movimentações da carteira considerados neste fechamento
    movimentacoes = relationship("HistoricoMovimentacaoFinanceira",
                                 foreign_keys="HistoricoMovimentacaoFinanceira.fechamento_id")


class ExecucaoPagamentoDiario(Base):
    """
    Registro persistente de cada rotina do pagamento diário, por dia (calendário de São Paulo):
    'fechamento_21h' (comissões + fechamentos + Pix) e 'bloqueio_22h' (restrição de quem não pagou).

    Uma linha por (data, rotina). Também serve de trava entre instâncias: só quem muda o status
    para 'em_execucao' roda a rotina. 'parcial'/'falhou' são retomados automaticamente.
    """
    __tablename__ = "execucoes_pagamento_diario"
    __table_args__ = (
        UniqueConstraint("data_referencia", "rotina", name="uq_execucao_pagamento_diario"),
    )

    id = Column(Integer, primary_key=True, index=True)
    data_referencia = Column(Date, nullable=False, index=True)
    rotina = Column(String, nullable=False)  # fechamento_21h | bloqueio_22h
    fuso_horario = Column(String, nullable=False, default="America/Sao_Paulo")
    # em_execucao | concluido | parcial | falhou
    status = Column(String, nullable=False, default="em_execucao", index=True)
    tentativas = Column(Integer, nullable=False, default=0)
    instancia = Column(String, nullable=True)  # processo que fez a última tentativa
    iniciado_em = Column(DateTime, nullable=True)   # UTC
    atualizado_em = Column(DateTime, nullable=True)  # UTC (última tentativa)
    concluido_em = Column(DateTime, nullable=True)  # UTC
    freelancers_analisados = Column(Integer, nullable=False, default=0)
    atendimentos_contabilizados = Column(Integer, nullable=False, default=0)
    comissoes_calculadas = Column(Integer, nullable=False, default=0)
    valor_comissoes = Column(Float, nullable=False, default=0.0)
    fechamentos_criados = Column(Integer, nullable=False, default=0)
    pix_criados = Column(Integer, nullable=False, default=0)
    pix_reutilizados = Column(Integer, nullable=False, default=0)
    freelancers_bloqueados = Column(Integer, nullable=False, default=0)
    erros = Column(String, nullable=True)


class AlteracaoServicoAtendimento(Base):
    """
    Pedido do freelancer para alterar os serviços de um atendimento com mais de um
    serviço (ex.: Corte + Barba -> Corte). Só passa a valer quando o CLIENTE confirma;
    até lá (ou se recusar) o atendimento segue com os serviços originais.
    """
    __tablename__ = "alteracoes_servico_atendimento"

    id = Column(Integer, primary_key=True, index=True)
    chamado_id = Column(Integer, ForeignKey("chamados.id"), nullable=False, index=True)  # chamado de referência
    grupo_id = Column(Integer, nullable=True, index=True)
    cliente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    barbeiro_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    servicos_originais = Column(String, nullable=False)  # ex.: "Corte + Barba"
    servicos_novos = Column(String, nullable=False)      # ex.: "Corte"
    servicos_novos_ids = Column(String, nullable=False)  # ids separados por vírgula
    valor_original = Column(Float, nullable=True)
    valor_novo = Column(Float, nullable=True)
    # pendente | confirmada | recusada | expirada
    status = Column(String, default="pendente", nullable=False, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow)
    respondido_em = Column(DateTime, nullable=True)


class Cobranca(Base):
    """
    Cobrança enviada a um provedor de pagamento (hoje: Mercado Pago, só Pix).

    Criar a cobrança NÃO libera nada: o efeito (cadeiras, mensalidade, taxa do
    freelancer) só é aplicado quando o provedor confirma a aprovação, uma única
    vez (`liberado_em`). Regras em app/cobrancas/.
    """
    __tablename__ = "cobrancas"

    id = Column(Integer, primary_key=True, index=True)
    # Identificador único nosso: vai como external_reference e X-Idempotency-Key no provedor.
    identificador = Column(String(64), unique=True, nullable=False, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    # ASSINATURA_CADEIRAS | MENSALIDADE_BARBEARIA | TAXA_FREELANCER
    finalidade = Column(String(40), nullable=False, index=True)
    # O que a cobrança libera, em JSON (ex.: {"cadeiras_ativas": 3}).
    referencia = Column(String, nullable=True)
    # Chave de deduplicação: mesma finalidade + mesma referência = mesma cobrança em aberto.
    chave_referencia = Column(String(200), nullable=False, index=True)
    descricao = Column(String(200), nullable=True)
    valor = Column(Float, nullable=False)
    metodo = Column(String(20), nullable=False, default="PIX")
    provedor = Column(String(30), nullable=False, default="mercadopago")
    # AGUARDANDO_PAGAMENTO | PAGO | CANCELADO | EXPIRADO | REJEITADO | ESTORNADO
    status = Column(String(30), nullable=False, default="AGUARDANDO_PAGAMENTO", index=True)
    status_provedor = Column(String(40), nullable=True)
    status_detalhe_provedor = Column(String(80), nullable=True)
    provedor_pagamento_id = Column(String(64), unique=True, nullable=True, index=True)
    pix_copia_cola = Column(String, nullable=True)
    qr_code_base64 = Column(String, nullable=True)
    ticket_url = Column(String, nullable=True)
    expira_em = Column(DateTime, nullable=True)  # UTC
    pago_em = Column(DateTime, nullable=True)  # UTC
    liberado_em = Column(DateTime, nullable=True)  # UTC; efeito aplicado (só uma vez)
    observacao = Column(String, nullable=True)
    ultima_consulta_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    usuario = relationship("Usuario", foreign_keys=[usuario_id])


class HistoricoCadeiraContratada(Base):
    """
    Histórico de cada cadeira contratada: contratação, renovação e cancelamento, com o
    vencimento antes e depois. Só registro; o vencimento vigente fica em cadeiras_contratadas.
    """
    __tablename__ = "historico_cadeiras_contratadas"

    id = Column(Integer, primary_key=True, index=True)
    cadeira_contratada_id = Column(Integer, ForeignKey("cadeiras_contratadas.id"), nullable=False, index=True)
    barbearia_id = Column(Integer, nullable=False, index=True)
    # contratacao | renovacao_antecipada | renovacao_apos_vencimento | cancelamento
    evento = Column(String(40), nullable=False)
    valor = Column(Float, nullable=True)
    vencimento_anterior = Column(DateTime, nullable=True)  # UTC
    vencimento_novo = Column(DateTime, nullable=True)  # UTC
    metodo_pagamento = Column(String(30), nullable=True)
    detalhe = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class CobrancaHistorico(Base):
    """
    Histórico de cada cobrança: uma linha por mudança (criada, status do provedor, liberação).
    Só registro; nenhuma regra lê esta tabela.
    """
    __tablename__ = "cobrancas_historico"

    id = Column(Integer, primary_key=True, index=True)
    cobranca_id = Column(Integer, ForeignKey("cobrancas.id"), nullable=False, index=True)
    status_anterior = Column(String(30), nullable=True)
    status_novo = Column(String(30), nullable=True)
    status_provedor = Column(String(40), nullable=True)
    # criada | webhook | consulta | conciliacao | cancelada | liberada
    origem = Column(String(30), nullable=False)
    detalhe = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class CandidaturaPaga(Base):
    """
    Pix aprovado da taxa de candidatura a uma vaga de diária (finalidade CANDIDATURA_VAGA).

    Cada linha é UM crédito de R$ 3,00 do freelancer (cobranca_id único: um Pix = um crédito).
    O saldo do freelancer é calculado só daqui (app/cobrancas/candidatura_vaga.py):
    - CREDITO: livre; a próxima candidatura usa este crédito em vez de gerar Pix.
    - VINCULADO: preso à candidatura em andamento (vaga_utilizada_id / candidatura_id); ainda
      conta no saldo. Volta a CREDITO se o dono não escolher o freelancer.
    - CONSUMIDO: o dono escolheu o freelancer; saiu do saldo. Se o dono cancelar depois da
      escolha, volta a CREDITO (devolução).
    - CONCLUIDA: estado antigo (antes de 2026-11-17, consumia na candidatura); é tratado como
      VINCULADO e convertido na reconciliação.
    Sem FK em freelancer/vaga/candidatura: a candidatura pode ser apagada e o registro fica.
    Movimentações: MovimentacaoCreditoCandidatura.
    """
    __tablename__ = "candidaturas_pagas"

    id = Column(Integer, primary_key=True, index=True)
    cobranca_id = Column(Integer, ForeignKey("cobrancas.id"), nullable=False, unique=True, index=True)
    freelancer_id = Column(Integer, nullable=False, index=True)
    vaga_id = Column(Integer, nullable=False, index=True)  # vaga para a qual o Pix foi gerado
    valor = Column(Float, nullable=False)
    status = Column(String(20), nullable=False, index=True)  # CREDITO | VINCULADO | CONSUMIDO (| CONCLUIDA legado)
    vaga_utilizada_id = Column(Integer, nullable=True, index=True)
    candidatura_id = Column(Integer, nullable=True)
    observacao = Column(String, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    concluida_em = Column(DateTime, nullable=True)  # último vínculo a uma candidatura
    consumido_em = Column(DateTime, nullable=True)


class MovimentacaoCreditoCandidatura(Base):
    """
    Histórico dos créditos de candidatura (só inserção, nunca editado nem apagado).

    `valor` é o efeito no saldo: +3 (gerado, devolvido), -3 (consumido) ou 0 (Pix confirmado,
    vinculado, desvinculado: só informativos). `chave` única = idempotência: o mesmo evento
    nunca é gravado duas vezes, nem com webhook repetido ou clique duplo.
    Sem FK em vaga/candidatura: o registro sobrevive à remoção delas.
    """
    __tablename__ = "movimentacoes_credito_candidatura"

    id = Column(Integer, primary_key=True, index=True)
    freelancer_id = Column(Integer, nullable=False, index=True)
    credito_id = Column(Integer, ForeignKey("candidaturas_pagas.id"), nullable=False, index=True)
    cobranca_id = Column(Integer, nullable=True, index=True)
    vaga_id = Column(Integer, nullable=True, index=True)
    candidatura_id = Column(Integer, nullable=True)
    tipo = Column(String(30), nullable=False, index=True)
    valor = Column(Float, nullable=False, default=0.0)
    saldo_depois = Column(Float, nullable=False)
    descricao = Column(String, nullable=False)
    chave = Column(String(120), nullable=False, unique=True, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class AceiteDocumento(Base):
    """
    Decisão do usuário sobre um documento legal (Termos de Uso / Política de Privacidade).

    Uma linha por decisão, nunca editada: o histórico mostra quem aceitou (ou recusou) qual
    versão e quando. Se o aceite está vigente é calculado contra a versão publicada atual
    (app/termos/documentos.py). Data/hora sempre do servidor (UTC).
    """
    __tablename__ = "aceites_documentos"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    perfil = Column(String(20), nullable=False)  # cliente | freelancer | proprietario
    documento_codigo = Column(String(60), nullable=False, index=True)  # ex.: termos-freelancer
    tipo_documento = Column(String(30), nullable=False)  # termos_uso | politica_privacidade
    versao = Column(String(20), nullable=False)
    conteudo_sha256 = Column(String(64), nullable=False)  # texto exato que estava publicado
    decisao = Column(String(10), nullable=False)  # aceito | recusado
    confirmacao = Column(String(200), nullable=False)  # frase que o usuário marcou
    registrado_em = Column(DateTime, default=datetime.utcnow, nullable=False)

    usuario = relationship("Usuario", foreign_keys=[usuario_id])


class ChamadoSuporte(Base):
    """
    Conversa única de atendimento/suporte entre um usuário (cliente, freelancer
    ou proprietário) e o ADM. Cada usuário possui no máximo uma conversa ativa
    permanente (`usuario_id` único), preservando todo o histórico sem duplicar
    chamados.
    """
    __tablename__ = "chamados_suporte"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, unique=True, index=True)
    # Identificado automaticamente pela autenticação: 'cliente' | 'barbeiro' | 'barbearia'
    tipo_perfil = Column(String(20), nullable=False, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False, index=True)
    ultima_mensagem_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    usuario = relationship("Usuario", foreign_keys=[usuario_id])
    mensagens = relationship(
        "MensagemSuporte",
        back_populates="chamado_suporte",
        order_by="MensagemSuporte.criado_em.asc(), MensagemSuporte.id.asc()",
        cascade="all, delete-orphan",
    )


class MensagemSuporte(Base):
    """Mensagem enviada em uma conversa de suporte entre usuário e ADM."""
    __tablename__ = "mensagens_suporte"

    id = Column(Integer, primary_key=True, index=True)
    chamado_suporte_id = Column(Integer, ForeignKey("chamados_suporte.id"), nullable=False, index=True)
    remetente_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    # 'cliente' | 'barbeiro' | 'barbearia' | 'admin'
    remetente_tipo = Column(String(20), nullable=False, index=True)
    mensagem = Column(String, nullable=False)
    lida = Column(Boolean, default=False, nullable=False, index=True)
    lida_em = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    chamado_suporte = relationship("ChamadoSuporte", back_populates="mensagens")
    remetente = relationship("Usuario", foreign_keys=[remetente_id])



class RefreshToken(Base):
    """Refresh token de sessão (rotação a cada uso; reuso revoga a família inteira).

    Só o hash SHA-256 fica no banco: o valor aberto existe apenas no aparelho do usuário.
    """
    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, index=True)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    familia = Column(String(36), nullable=False, index=True)  # uma por login
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    expira_em = Column(DateTime, nullable=False, index=True)
    usado_em = Column(DateTime, nullable=True)      # trocado por um novo (rotação)
    revogado_em = Column(DateTime, nullable=True)   # logout, reuso detectado ou conta excluída


class EventoDownload(Base):
    """
    Estatísticas de download do site /baixar (app/estatisticas_download.py), só para o painel ADM.
    Tipos: acesso_pagina | clique_download | download_iniciado | instalacao_confirmada.
    LGPD: sem IP, sem e-mail, sem usuário. `visitante` é um HMAC do identificador aleatório do
    navegador (ou de IP+navegador do dia, quando não há identificador). Não dá para reverter.
    `chave_dedup` UNIQUE: o mesmo visitante conta 1 vez por tipo e por dia de São Paulo
    (instalação: 1 vez por aparelho), então recarregar a página ou clicar de novo não soma.
    """
    __tablename__ = "eventos_download"

    id = Column(Integer, primary_key=True, index=True)
    tipo = Column(String(30), nullable=False, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)  # UTC
    dia_sp = Column(Date, nullable=False, index=True)  # dia de São Paulo em que aconteceu
    origem = Column(String(20), nullable=False, default="link_direto")  # grupo | marketplace | redes_sociais | link_direto | outros
    plataforma = Column(String(20), nullable=False, default="outro")  # android | iphone | computador | outro
    meio = Column(String(10), nullable=True)  # instalação: apk | pwa
    visitante = Column(String(32), nullable=False)
    chave_dedup = Column(String(120), nullable=False, unique=True)


class EnvioNotificacaoAdm(Base):
    """
    Histórico da Central de Notificações do ADM (app/central_notificacoes.py).
    Cada envio grava uma Notificacao (tipo "aviso_adm", referencia_id = id deste envio) por
    destinatário (o sino do app) e depois tenta tempo real + push. Nunca é apagado.
    `chave` UNIQUE: o mesmo formulário enviado duas vezes (duplo clique, rede caindo) vira 1 envio.
    """
    __tablename__ = "envios_notificacao_adm"

    id = Column(Integer, primary_key=True, index=True)
    publico = Column(String(20), nullable=False, index=True)  # freelancers | proprietarios | clientes
    titulo = Column(String(120), nullable=False)
    mensagem = Column(String(1000), nullable=False)
    admin_id = Column(Integer, nullable=True)
    admin_nome = Column(String(255), nullable=True)
    chave = Column(String(64), nullable=False, unique=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)  # UTC
    concluido_em = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False, default="ENVIANDO")  # ENVIANDO | CONCLUIDO
    total_destinatarios = Column(Integer, nullable=False, default=0)  # = avisos gravados no sino
    tempo_real = Column(Integer, nullable=False, default=0)  # estavam com o app conectado
    push_enviados = Column(Integer, nullable=False, default=0)
    push_falhas = Column(Integer, nullable=False, default=0)
    sem_push = Column(Integer, nullable=False, default=0)  # sem aparelho habilitado ou push desligado
    push_situacao = Column(String(300), nullable=True)
