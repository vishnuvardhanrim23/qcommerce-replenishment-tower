import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL not found. Check your .env file.")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# prepare_threshold=None prevents DuplicatePreparedStatement errors on Supabase PgBouncer (port 6543)
engine = create_engine(
    DATABASE_URL,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
    connect_args={"prepare_threshold": None},
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def test_connection():
    """Verifies live connection to Supabase PostgreSQL and lists existing tables."""
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version();")).scalar()
        tables = conn.execute(text("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
            ORDER BY table_name;
        """)).scalars().all()
        print("Connected to Supabase successfully!")
        print(f"PostgreSQL Version: {version.split(',')[0]}")
        print(f"Tables found ({len(tables)}): {', '.join(tables)}")

if __name__ == "__main__":
    test_connection()
