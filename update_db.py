from sqlalchemy import text
from database import engine

statements = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_picture TEXT;",
    "ALTER TABLE users ALTER COLUMN profile_picture TYPE TEXT;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS bio TEXT;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS learning_level VARCHAR;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS interests JSON DEFAULT '[]'::json;",
]

with engine.begin() as conn:
    for stmt in statements:
        conn.execute(text(stmt))

print("Users table updated safely — no data cleared!")