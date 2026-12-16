import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

# 数据库连接URL，优先从环境变量读取，默认使用本地PostgreSQL（库名langchain_app）
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/langchain_app",
)

# 创建数据库引擎，pool_pre_ping=True：每次连接前检查可用性，避免失效连接
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)

# 创建数据库会话工厂：绑定引擎、关闭自动刷新/自动提交、提交后不立即过期对象
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False
)

# 声明式基类：所有ORM模型需继承此类，用于统一管理表元数据
Base = declarative_base()


def startup_database_mode() -> str:
    mode = os.environ.get("DATABASE_STARTUP_MODE", "migrate").strip().lower()
    if mode not in {"migrate", "verify"}:
        raise ValueError("DATABASE_STARTUP_MODE must be migrate or verify")
    return mode


def init_db() -> None:
    """
    初始化数据库（创建所有表）
    延迟导入models：避免循环依赖（models依赖Base，若提前导入会导致Base未初始化）
    """
    import models  # noqa: F401（抑制"导入未使用"的语法提示）
    # Serialize table creation and additive account migrations together.
    from account_migrations import migrate_accounts
    migrate_accounts(engine)


def require_existing_schema() -> None:
    """Check the model tables and completed migrations without applying them."""
    import models  # noqa: F401
    from account_migrations import ACCOUNT_SCHEMA_VERSIONS

    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("SET TRANSACTION READ ONLY"))
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        missing = set(Base.metadata.tables) - tables
        if "account_schema_versions" not in tables:
            missing.add("account_schema_versions")
        if missing:
            raise RuntimeError("Existing database is missing tables: " + ", ".join(sorted(missing)))
        missing_columns = []
        for table in Base.metadata.tables.values():
            actual = {column["name"] for column in inspector.get_columns(table.name)}
            missing_columns.extend(f"{table.name}.{column}" for column in set(table.columns.keys()) - actual)
        if missing_columns:
            raise RuntimeError("Existing database is missing columns: " + ", ".join(sorted(missing_columns)))
        applied = set(connection.scalars(text("SELECT version FROM account_schema_versions")))
        if set(ACCOUNT_SCHEMA_VERSIONS) - applied:
            raise RuntimeError("Existing database is missing required account migrations")
        if connection.execute(text("SELECT id FROM account_management_lock WHERE id = 1")).first() is None:
            raise RuntimeError("Existing database is missing the account management lock")
