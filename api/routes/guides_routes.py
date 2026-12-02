from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, BackgroundTasks, Query
from typing import List, Optional
from datetime import datetime, timezone
from pydantic import BaseModel

from auth import get_current_user, resolve_tenant_id
import storage
import rag

router = APIRouter()


def _get_tenant_id(user: dict, tenant_id: Optional[str] = None) -> str:
    """Resolve tenant_id from query param or user context."""
    return resolve_tenant_id(user, tenant_id)


@router.get("")
def list_guides(
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """List all user guides in the MinIO bucket for this tenant."""
    tid = _get_tenant_id(user, tenant_id)
    raw = storage.list_guides(tid)
    filenames = [f["filename"] if isinstance(f, dict) else f for f in raw]
    return {"files": filenames}


@router.post("/upload")
async def upload_guide(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Upload a new guide or overwrite an existing one."""
    tid = _get_tenant_id(user, tenant_id)
    contents = await file.read()
    success = storage.upload_guide(tid, file.filename, contents)
    if not success:
        raise HTTPException(500, "Failed to upload guide to MinIO")

    # Trigger vector DB sync in the background
    background_tasks.add_task(rag.sync_document_to_db, file.filename, contents)

    return {"status": "success", "filename": file.filename}


@router.get("/{filename}")
def get_guide(
    filename: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Get the text content of a guide. Extracts text from .docx files automatically."""
    tid = _get_tenant_id(user, tenant_id)
    lower = filename.lower()
    if lower.endswith(".docx") or lower.endswith(".doc"):
        raw_bytes = storage.get_guide_raw_bytes(tid, filename)
        if raw_bytes is None:
            raise HTTPException(404, "Guide not found")
        try:
            text = rag.extract_text(filename, raw_bytes)
            return {"content": text or "", "extracted_from": "docx"}
        except Exception as e:
            print(f"docx extraction failed for {filename}: {e}")
            raise HTTPException(500, f"Could not extract text from {filename}: {e}")
    content = storage.get_guide_content(tid, filename)
    if content is None:
        raise HTTPException(404, "Guide not found or could not be read as text")
    return {"content": content}


@router.delete("/{filename}")
def delete_guide(
    filename: str,
    background_tasks: BackgroundTasks,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Delete a user guide from the MinIO bucket."""
    tid = _get_tenant_id(user, tenant_id)
    success = storage.delete_guide(tid, filename)
    if not success:
        raise HTTPException(500, "Failed to delete guide from MinIO")

    background_tasks.add_task(rag.remove_document_from_db, filename)
    return {"status": "success"}


# ── Inline editor save ──────────────────────────────────────────────────────

class GuideUpdateRequest(BaseModel):
    content: str


@router.put("/{filename}/content")
async def update_guide_content(
    filename: str,
    body: GuideUpdateRequest,
    background_tasks: BackgroundTasks,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Save guide content directly as text (inline editor save)."""
    tid = _get_tenant_id(user, tenant_id)
    contents = body.content.encode("utf-8")
    success = storage.upload_guide(tid, filename, contents)
    if not success:
        raise HTTPException(500, "Failed to save guide to MinIO")
    background_tasks.add_task(rag.sync_document_to_db, filename, contents)
    from db import log_action
    log_action(
        tenant_id=tid,
        user_id=user.get("sub", ""),
        action_type="guide_updated",
        item_id=filename,
        details={"char_count": len(body.content)},
    )
    return {"status": "saved", "filename": filename}


# ── Guide suggestions ───────────────────────────────────────────────────────

@router.get("/{filename}/suggestions")
def get_guide_suggestions(
    filename: str,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Return guide suggestions linked to this guide (Postgres)."""
    import db_pg
    suggestions = db_pg.query(
        """
        SELECT g.suggestion_id, g.summary, g.source_type, g.guide_name,
               g.suggested_text, g.created_at,
               g.cluster_id, c.title AS cluster_title
        FROM guide_suggestions g
        LEFT JOIN clusters c ON c.cluster_id = g.cluster_id
        WHERE g.guide_name = %s AND g.state IN ('pending','active')
        ORDER BY g.created_at DESC
        LIMIT 20
        """,
        (filename,),
    )
    return {"suggestions": suggestions, "guide": filename}


class SuggestionActionRequest(BaseModel):
    action: str  # "add" | "dismiss"
    cluster_id: Optional[str] = None


@router.post("/{filename}/suggestions/{suggestion_id}")
async def action_suggestion(
    filename: str,
    suggestion_id: str,
    body: SuggestionActionRequest,
    background_tasks: BackgroundTasks,
    tenant_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    """Add suggestion to guide or dismiss it."""
    import db_pg
    from db import log_action

    tid = _get_tenant_id(user, tenant_id)

    def _resolve_cluster(cluster_id: str):
        db_pg.execute(
            """
            UPDATE clusters SET state = 'resolved', resolved_at = NOW(), updated_at = NOW()
            WHERE cluster_id = %s
            """,
            (cluster_id,),
        )

    if body.action == "dismiss":
        db_pg.execute(
            "UPDATE guide_suggestions SET state = 'dismissed', reviewed_by = %s WHERE suggestion_id = %s",
            (user.get("sub", ""), suggestion_id),
        )
        if body.cluster_id:
            _resolve_cluster(body.cluster_id)
        log_action(tid, user.get("sub", ""), "suggestion_dismissed", suggestion_id, {})
        return {"status": "dismissed"}

    if body.action == "add":
        suggestion = db_pg.query_one(
            "SELECT * FROM guide_suggestions WHERE suggestion_id = %s", (suggestion_id,)
        ) or {}
        suggested_text = suggestion.get("suggested_text") or suggestion.get("summary", "")

        current_content = storage.get_guide_content(tid, filename) or ""
        new_content = current_content + f"\n\n---\n\n{suggested_text}"
        contents = new_content.encode("utf-8")
        storage.upload_guide(tid, filename, contents)
        background_tasks.add_task(rag.sync_document_to_db, filename, contents)

        db_pg.execute(
            "UPDATE guide_suggestions SET state = 'accepted', reviewed_by = %s WHERE suggestion_id = %s",
            (user.get("sub", ""), suggestion_id),
        )
        if body.cluster_id:
            _resolve_cluster(body.cluster_id)
            # accepting a suggestion means this topic is now documented
            db_pg.execute(
                "UPDATE clusters SET documented = TRUE WHERE cluster_id = %s",
                (body.cluster_id,),
            )
        log_action(tid, user.get("sub", ""), "suggestion_added_to_guide", suggestion_id, {"guide": filename})
        return {"status": "added", "guide": filename}

    raise HTTPException(400, "action must be 'add' or 'dismiss'")
