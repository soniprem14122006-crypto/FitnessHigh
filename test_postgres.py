import os
import traceback

import psycopg
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

print("Starting Supabase connection test...")

if not DATABASE_URL:
    print("ERROR: DATABASE_URL not found in .env")
    raise SystemExit(1)

try:
    print("Connecting to Supabase...")

    with psycopg.connect(
        DATABASE_URL,
        connect_timeout=15
    ) as conn:

        print("SUCCESS: Connected to Supabase!")

        with conn.cursor() as cur:
            cur.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name;
            """)

            tables = cur.fetchall()

            print("\nTables in your Supabase database:")

            for table in tables:
                print("-", table[0])

            cur.execute("""
                SELECT COUNT(*)
                FROM public.audit_events;
            """)

            count = cur.fetchone()[0]
            print("\nAudit events count:", count)

except Exception as e:
    print("\nCONNECTION OR QUERY FAILED:")
    print(type(e).__name__, str(e))
    traceback.print_exc()