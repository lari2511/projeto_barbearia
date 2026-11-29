import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

# Carrega variáveis do .env para garantir uso do DATABASE_URL correto
load_dotenv()

# DATABASE_URL pode ser PostgreSQL ou SQLite; default para SQLite local
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./barbearia.db")

# Sem driver explícito, versões recentes do SQLAlchemy tentam importar o
# psycopg (v3) para "postgresql://", que não está instalado (só temos
# psycopg2-binary no requirements.txt) e derruba o app no boot. Fixa o
# driver pra não depender da resolução automática do SQLAlchemy.
if SQLALCHEMY_DATABASE_URL.startswith("postgresql://"):
    SQLALCHEMY_DATABASE_URL = SQLALCHEMY_DATABASE_URL.replace(
        "postgresql://", "postgresql+psycopg2://", 1
    )

# Se usar SQLite, habilitar check_same_thread
engine_kwargs = {"connect_args": {"check_same_thread": False}} if SQLALCHEMY_DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(SQLALCHEMY_DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    """Dependency para obter sessão do banco de dados"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Inicialização do banco de dados
def init_db():
    """Cria as tabelas do banco de dados"""
    _init_db_tabelas()
    # LGPD: cifra dados pessoais que ainda estejam em texto aberto (só com DADOS_CRIPTO_KEY)
    from .cripto_campos import criptografar_dados_existentes
    criptografar_dados_existentes(engine)


def _init_db_tabelas():
    # Importa os modelos para registrar as tabelas no metadata
    try:
        from . import models  # noqa: F401
    except Exception:
        pass
    Base.metadata.create_all(bind=engine)

    inspector = inspect(engine)

    # ✅ Verificar e criar coluna email_verificado na tabela usuarios
    if "usuarios" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("usuarios")}

        # Adicionar email_verificado se não existir
        if "email_verificado" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN email_verificado BOOLEAN DEFAULT 0"))
                print("✅ Coluna email_verificado criada")

        # Adicionar token_verificacao se não existir
        if "token_verificacao" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN token_verificacao VARCHAR(255)"))
                print("✅ Coluna token_verificacao criada")

        # LGPD: exclusão de conta pelo próprio usuário
        if "excluido_em" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN excluido_em TIMESTAMP"))
                print("[migracao] Coluna excluido_em criada")

        # Etapa 7: saída pendente do freelancer presente (aguardando concluir atendimentos)
        if "saida_pendente" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN saida_pendente VARCHAR(20)"))
                print("[migracao] Coluna saida_pendente criada")

        # Cadeado do proprietário: libera freelancer PRESENTE para clientes do app
        if "clientes_app_liberado_barbearia_id" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN clientes_app_liberado_barbearia_id INTEGER"))
                print("[migracao] Coluna clientes_app_liberado_barbearia_id criada")

        # Tempo de experiência do freelancer, informado no cadastro
        if "tempo_experiencia" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN tempo_experiencia VARCHAR(30)"))
                print("[migracao] Coluna tempo_experiencia criada")

        # Cadastro rápido (só e-mail + senha): dados do perfil completados depois, dentro do app
        if "cadastro_pendente" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN cadastro_pendente BOOLEAN DEFAULT FALSE"))
                print("[migracao] Coluna cadastro_pendente criada")

        # Recusa do cadastro pelo ADM (status RECUSADO sem apagar o usuário)
        if "perfil_recusado_em" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN perfil_recusado_em TIMESTAMP"))
                print("[migracao] Coluna perfil_recusado_em criada")

        # Freelancer: data de nascimento declarada (18 anos completos)
        if "data_nascimento" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE usuarios ADD COLUMN data_nascimento DATE"))
                print("[migracao] Coluna data_nascimento criada")

    if "condicoes_estrutura_barbearia" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("condicoes_estrutura_barbearia")}
        # Estrutura oferecida ao freelancer: equipamentos e textos livres do dono
        colunas_esperadas = {
            "secador_disponivel": "BOOLEAN",
            "cadeira_disponivel": "BOOLEAN",
            "bancada_disponivel": "BOOLEAN",
            "espelho_disponivel": "BOOLEAN",
            "outros_recursos": "VARCHAR(500)",
            "observacoes": "VARCHAR(1000)",
        }

        with engine.begin() as connection:
            for nome_coluna, definicao in colunas_esperadas.items():
                if nome_coluna not in colunas_existentes:
                    connection.execute(text(f"ALTER TABLE condicoes_estrutura_barbearia ADD COLUMN {nome_coluna} {definicao}"))

    if "chamados" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("chamados")}
        colunas_esperadas = {
            "cancelado_em": "TIMESTAMP",
            "tempo_cancelamento_minutos": "INTEGER",
            "valor_taxa_cancelamento": "FLOAT",
            "motivo_cancelamento": "VARCHAR(255)",
            "horario_match": "TIMESTAMP",  # ✅ Novo: timestamp quando freelancer aceita (inicia 5 min)
            "cliente_chegou": "BOOLEAN DEFAULT 0",
            "barbeiro_chegou": "BOOLEAN DEFAULT 0",
            "pausado_em": "TIMESTAMP",  # ✅ Novo: timestamp de quando o atendimento foi pausado
            "pausa_acumulada_segundos": "INTEGER DEFAULT 0",  # ✅ Novo: soma das pausas deste atendimento
            "grupo_id": "INTEGER",  # ✅ Novo: liga chamados de uma mesma selecao de multiplos servicos
        }

        with engine.begin() as connection:
            for nome_coluna, definicao in colunas_esperadas.items():
                if nome_coluna not in colunas_existentes:
                    connection.execute(text(f"ALTER TABLE chamados ADD COLUMN {nome_coluna} {definicao}"))

    if "barbearias" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("barbearias")}
        # Horário de funcionamento (texto livre, só exibição no perfil)
        if "horario_funcionamento" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE barbearias ADD COLUMN horario_funcionamento VARCHAR(200)"))
                print("[migracao] Coluna horario_funcionamento criada")

    if "historico_movimentacoes" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("historico_movimentacoes")}
        # Fechamento diário (21:00) que considerou a movimentação
        if "fechamento_id" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE historico_movimentacoes ADD COLUMN fechamento_id INTEGER"))
                print("[migracao] Coluna historico_movimentacoes.fechamento_id criada")

    if "radar_freelancer" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("radar_freelancer")}
        colunas_esperadas = {
            "ocupado_ate": "TIMESTAMP",
            "localizacao_atualizada_em": "TIMESTAMP",
            "barbearia_atendimento_id": "INTEGER",
            "cliente_atendimento_id": "INTEGER",
        }

        with engine.begin() as connection:
            for nome_coluna, definicao in colunas_esperadas.items():
                if nome_coluna not in colunas_existentes:
                    connection.execute(text(f"ALTER TABLE radar_freelancer ADD COLUMN {nome_coluna} {definicao}"))

    if "cadeiras_acionadas" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("cadeiras_acionadas")}
        if "percentual_freelancer" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE cadeiras_acionadas ADD COLUMN percentual_freelancer FLOAT"))
                print("[migracao] Coluna cadeiras_acionadas.percentual_freelancer criada")
        if "convidado_id" not in colunas_existentes:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE cadeiras_acionadas ADD COLUMN convidado_id INTEGER REFERENCES usuarios(id)"))
                print("[migracao] Coluna cadeiras_acionadas.convidado_id criada")

    if "cadeiras_contratadas" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("cadeiras_contratadas")}
        if "data_inicio_periodo" not in colunas_existentes:
            with engine.begin() as connection:
                # TIMESTAMP (não DATETIME): o Postgres de produção não aceita DATETIME.
                connection.execute(text("ALTER TABLE cadeiras_contratadas ADD COLUMN data_inicio_periodo TIMESTAMP"))
                print("[migracao] Coluna cadeiras_contratadas.data_inicio_periodo criada")

    if "candidaturas_pagas" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("candidaturas_pagas")}
        if "consumido_em" not in colunas_existentes:
            with engine.begin() as connection:
                # TIMESTAMP (não DATETIME): o Postgres de produção não aceita DATETIME.
                connection.execute(text("ALTER TABLE candidaturas_pagas ADD COLUMN consumido_em TIMESTAMP"))
                print("[migracao] Coluna candidaturas_pagas.consumido_em criada")

    if "cadeiras_acionadas_candidaturas" in inspector.get_table_names():
        colunas_existentes = {coluna["name"] for coluna in inspector.get_columns("cadeiras_acionadas_candidaturas")}
        if "status" not in colunas_existentes:
            with engine.begin() as connection:
                # Candidaturas existentes nascem como enviadas; quem já estava escolhido sob a
                # regra antiga (vaga aguardando_desbloqueio/ocupada) passa a contar como CONFIRMADO.
                connection.execute(text(
                    "ALTER TABLE cadeiras_acionadas_candidaturas "
                    "ADD COLUMN status VARCHAR(40) NOT NULL DEFAULT 'CANDIDATURA_ENVIADA'"
                ))
                connection.execute(text(
                    "UPDATE cadeiras_acionadas_candidaturas SET status = 'CONFIRMADO' WHERE EXISTS ("
                    " SELECT 1 FROM cadeiras_acionadas v WHERE v.id = cadeiras_acionadas_candidaturas.vaga_id"
                    " AND v.barbeiro_id = cadeiras_acionadas_candidaturas.barbeiro_id"
                    " AND v.status IN ('aguardando_desbloqueio', 'ocupada_por_barbeiro'))"
                ))
                print("[migracao] Coluna cadeiras_acionadas_candidaturas.status criada")
        if "status_atualizado_em" not in colunas_existentes:
            with engine.begin() as connection:
                # TIMESTAMP (não DATETIME): o Postgres de produção não aceita DATETIME.
                connection.execute(text(
                    "ALTER TABLE cadeiras_acionadas_candidaturas ADD COLUMN status_atualizado_em TIMESTAMP"
                ))
                print("[migracao] Coluna cadeiras_acionadas_candidaturas.status_atualizado_em criada")

    # Diária: presença automática na confirmação e avaliações vinculadas à diária.
    # TIMESTAMP (não DATETIME): o Postgres de produção não aceita DATETIME.
    for tabela, coluna, tipo in (
        ("conexoes_diaria", "presenca_em", "TIMESTAMP"),
        ("conexoes_diaria", "saida_em", "TIMESTAMP"),
        ("avaliacoes_freelancer", "vaga_id", "INTEGER"),
        ("avaliacoes_barbearia", "vaga_id", "INTEGER"),
    ):
        if tabela in inspector.get_table_names():
            if coluna not in {c["name"] for c in inspect(engine).get_columns(tabela)}:
                with engine.begin() as connection:
                    connection.execute(text(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}"))
                    print(f"[migracao] Coluna {tabela}.{coluna} criada")
    # Última barreira contra avaliação duplicada da mesma diária (NULL não conflita).
    for tabela, indice in (("avaliacoes_freelancer", "uq_aval_freelancer_vaga_avaliador"),
                           ("avaliacoes_barbearia", "uq_aval_barbearia_vaga_avaliador")):
        if tabela in inspector.get_table_names():
            try:
                with engine.begin() as connection:
                    connection.execute(text(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS {indice} ON {tabela} (vaga_id, avaliador_id)"))
            except Exception as exc:  # não impede o app de subir
                print(f"[migracao] Falha ao criar indice {indice}: {exc}")

    # Histórico de conexões do ADM: confirmações reais anteriores à tabela (idempotente).
    try:
        from .conexoes_diaria import preencher_historico
        db = SessionLocal()
        try:
            criadas = preencher_historico(db)
            if criadas:
                print(f"[migracao] {criadas} conexao(oes) de diaria preenchidas a partir do historico")
        finally:
            db.close()
    except Exception as exc:  # não impede o app de subir
        print(f"[migracao] Falha ao preencher conexoes_diaria: {exc}")

    print("--- Banco de dados inicializado com sucesso ---")