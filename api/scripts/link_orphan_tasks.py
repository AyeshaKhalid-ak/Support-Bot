"""
scripts/link_orphan_tasks.py — S6-13: link ClickUp tasks (Postgres mirror) to issue clusters.

Read-only against ClickUp: this only touches the local clickup_tasks / clusters tables.
Each unlinked task name is embedded (Voyage) and compared with active/resolved
cluster embeddings. A link is made when the best match is clear:
    sim >= STRONG (0.60)                      or
    sim >= WEAK (0.45) and best - second >= MARGIN (0.08)
and neither the task nor the cluster is already linked (one task per cluster).

    python scripts/link_orphan_tasks.py          # dry run: prints proposals
    python scripts/link_orphan_tasks.py --apply  # writes the links
"""
import os
import sys

import db_pg
import voyageai

STRONG, WEAK, MARGIN = 0.60, 0.45, 0.08


def main(apply: bool) -> None:
    tasks = db_pg.query("""SELECT task_id, name FROM clickup_tasks
                           WHERE cluster_id IS NULL AND COALESCE(status,'') <> 'deleted'""")
    if not tasks:
        print("No unlinked tasks."); return
    vo = voyageai.Client(api_key=os.environ["VOYAGE_API_KEY"])
    embs = vo.embed([t["name"] or "" for t in tasks],
                    model=os.environ.get("EMBEDDING_MODEL", "voyage-3.5"), input_type="query").embeddings
    proposals = []
    for t, e in zip(tasks, embs):
        v = db_pg.to_pgvector(e)
        rows = db_pg.query("""SELECT cluster_id, title, clickup_task_id,
                                     1 - (embedding <=> %s::vector) AS sim
                              FROM clusters
                              WHERE state IN ('active','resolved') AND embedding IS NOT NULL
                              ORDER BY embedding <=> %s::vector LIMIT 2""", (v, v))
        if not rows:
            continue
        best, second = float(rows[0]["sim"]), float(rows[1]["sim"]) if len(rows) > 1 else 0.0
        ok = best >= STRONG or (best >= WEAK and best - second >= MARGIN)
        proposals.append((ok, best, best - second, t, rows[0]))
    taken = set()
    linked = 0
    for ok, best, margin, t, c in sorted(proposals, key=lambda p: -p[1]):
        reason = "already has a task" if c["clickup_task_id"] or c["cluster_id"] in taken else ("" if ok else "low confidence")
        print(f"{'LINK ' if ok and not reason else 'skip '} {best:.3f} (+{margin:.3f})  {t['name'][:45]!r:48} -> {c['title'][:45]!r}  {reason}")
        if ok and not reason:
            taken.add(c["cluster_id"])
            if apply:
                db_pg.execute("UPDATE clickup_tasks SET cluster_id=%s, last_synced_at=NOW() WHERE task_id=%s",
                              (c["cluster_id"], t["task_id"]))
                db_pg.execute("UPDATE clusters SET clickup_task_id=%s, updated_at=NOW() WHERE cluster_id=%s",
                              (t["task_id"], c["cluster_id"]))
            linked += 1
    print(f"\n{'Linked' if apply else 'Would link'} {linked} of {len(proposals)} unlinked tasks.")


if __name__ == "__main__":
    main("--apply" in sys.argv)
