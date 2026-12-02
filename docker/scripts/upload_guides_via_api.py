"""
upload_guides_via_api.py
─────────────────────────
Uploads all Asaar .docx guide files through the platform API.
This is preferred over upload_files.py because it triggers pgvector
embedding automatically — guides become searchable via RAG immediately.

Usage:
    cd Asaar                           # project root
    pip install requests python-dotenv
    python docker/scripts/upload_guides_via_api.py

Requires:
    docker compose up -d               # all services must be healthy
"""

import os
import sys
import json
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass  # .env values come from shell environment if dotenv missing

# ── Config ────────────────────────────────────────────────────────────────────
API_BASE   = os.getenv("API_BASE", "http://localhost:8000")
ADMIN_USER = os.getenv("SEED_ADMIN_EMAIL", "admin@craftbentsolutions.com")
ADMIN_PASS = os.getenv("SEED_ADMIN_PASSWORD", "AsaarAdmin2026!")

PROJECT_ROOT = Path(__file__).parent.parent.parent  # → Asaar/

# Guide files to upload — relative to PROJECT_ROOT
# Excluded: sprint roadmap and "Copy of" duplicates (not operational guides)
GUIDE_FILES = [
    "ASAAR Process Overview.docx",
    "ASAAR Medical — Sales Flow V2.docx",
    "ASAAR Medical — User Guide 1.0.docx",
    "ASAAR Medical — User Guide.docx",
    "ASSAR Medical - Guide to HubSpot CRM and Contract Updates.docx",
    "ASSAR Medical - Guide.docx",
    "CCNC Contract Workflow.docx",
    "Contract Automations.docx",
    "DocuSign Integration.docx",
    "General LEAD Contract Workflow.docx",
    "MSMP Contract Workflow.docx",
    "PPIPA Contract Workflow.docx",
    "SigMD Contract Workflow.docx",
    "Target Health Contract Workflow.docx",
]

# ── Auth ──────────────────────────────────────────────────────────────────────
def get_token() -> str:
    print(f"🔑 Authenticating as {ADMIN_USER} ...")
    try:
        r = requests.post(
            f"{API_BASE}/api/auth/login",
            data={"username": ADMIN_USER, "password": ADMIN_PASS},
            timeout=10,
        )
        r.raise_for_status()
        token = r.json().get("access_token")
        if not token:
            print(f"❌ No access_token in response: {r.text[:300]}")
            sys.exit(1)
        print("✅ Auth OK\n")
        return token
    except requests.exceptions.ConnectionError:
        print(f"❌ Cannot connect to API at {API_BASE}")
        print("   Make sure docker compose is running: docker compose up -d")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Auth failed: {e}")
        sys.exit(1)


# ── Upload ────────────────────────────────────────────────────────────────────
def upload_guide(token: str, filepath: Path) -> bool:
    try:
        with open(filepath, "rb") as f:
            r = requests.post(
                f"{API_BASE}/api/guides/upload",
                headers={"Authorization": f"Bearer {token}"},
                files={"file": (filepath.name, f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                timeout=120,  # embedding can take a while
            )
        if r.status_code == 200:
            print(f"  ✅ {filepath.name}  (uploaded + embedding queued)")
            return True
        elif r.status_code == 409:
            print(f"  ⏭  {filepath.name}  (already uploaded — skipped)")
            return True
        else:
            print(f"  ❌ {filepath.name}  — HTTP {r.status_code}: {r.text[:200]}")
            return False
    except Exception as e:
        print(f"  ❌ {filepath.name}  — {e}")
        return False


def main():
    print("\n🚀 Asaar Medical — Uploading guides via API (with pgvector embedding)\n")
    print(f"   API      : {API_BASE}")
    print(f"   Root     : {PROJECT_ROOT}\n")

    token = get_token()

    success = failed = skipped = 0
    for name in GUIDE_FILES:
        fp = PROJECT_ROOT / name
        if not fp.exists():
            print(f"  ⚠  SKIP (not found): {name}")
            skipped += 1
            continue
        ok = upload_guide(token, fp)
        if ok:
            success += 1
        else:
            failed += 1

    print(f"\n{'─'*55}")
    print(f"  Uploaded : {success}")
    print(f"  Skipped  : {skipped} (file not found)")
    print(f"  Failed   : {failed}")
    print(f"{'─'*55}")

    if success > 0:
        print(f"\n🎉 Guides are now in MinIO and embedded into pgvector.")
        print(f"   View in Knowledge Hub: http://localhost:5173 → User Guides tab")
        print(f"   Inspect embeddings:    http://localhost:5050 (pgAdmin)")
        print()

    if failed > 0:
        print("⚠  Some uploads failed. Check API logs:")
        print("   docker compose logs -f platform-api\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
