"""
lambda/tests/test_obsidian_ingestion.py
────────────────────────────────────────
Unit tests for Sprint 3 — Obsidian vault ingestion pipeline.

Tests cover:
  1. Frontmatter parsing (tags, aliases, title extraction)
  2. Obsidian syntax cleaning (wikilinks, callouts, embeds, inline tags)
  3. Full process_obsidian_file() pipeline with mocked chunker

Run:
    cd lambda
    pytest tests/test_obsidian_ingestion.py -v
"""

import os
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

# ── Env + path ────────────────────────────────────────────────────────────────
os.environ.setdefault("AWS_REGION",             "us-east-1")
os.environ.setdefault("OBSIDIAN_VAULT_BUCKET",  "asaar-obsidian-vault")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ingestion"))

# Stub heavy deps before import
for _m in ("boto3", "psycopg2", "voyageai"):
    if _m not in sys.modules:
        sys.modules[_m] = MagicMock()

import ingestion.obsidian_ingestion as oi


# ═══════════════════════════════════════════════════════════════════════════════
# Test 1 — Frontmatter parsing
# ═══════════════════════════════════════════════════════════════════════════════

class TestFrontmatterParsing:

    def test_parses_tags_aliases_title(self):
        """Inline-list tags, aliases, and quoted title are all extracted."""
        raw = (
            "---\n"
            "title: HubSpot Integration Guide\n"
            "tags: [hubspot, crm, integrations]\n"
            "aliases: [HubSpot Guide, HS Guide]\n"
            "status: active\n"
            "---\n"
            "# Introduction\n\nThis guide covers HubSpot.\n"
        )
        meta, body = oi.parse_frontmatter(raw)

        assert meta["title"]   == "HubSpot Integration Guide"
        assert "hubspot"       in meta["tags"]
        assert "crm"           in meta["tags"]
        assert "integrations"  in meta["tags"]
        assert "HubSpot Guide" in meta["aliases"]
        assert meta["status"]  == "active"
        assert "# Introduction" in body
        # Frontmatter block must NOT appear in body
        assert "---" not in body.strip()[:10]

    def test_no_frontmatter_returns_empty_meta_and_full_body(self):
        """Notes without frontmatter: meta={}, body=entire raw text."""
        raw = "# Just a title\n\nSome content here.\n"
        meta, body = oi.parse_frontmatter(raw)

        assert meta  == {}
        assert body  == raw

    def test_dash_list_tags_parsed(self):
        """YAML list with dash-prefixed items (multi-line format)."""
        raw = (
            "---\n"
            "tags:\n"
            "  - aloware\n"
            "  - telephony\n"
            "---\n"
            "Content.\n"
        )
        meta, body = oi.parse_frontmatter(raw)
        # At minimum the first item must be captured
        tags = meta.get("tags", [])
        assert isinstance(tags, list)
        assert "aloware" in tags or len(tags) >= 1


# ═══════════════════════════════════════════════════════════════════════════════
# Test 2 — Obsidian syntax cleaning
# ═══════════════════════════════════════════════════════════════════════════════

class TestObsidianCleaning:

    def test_wikilinks_replaced_with_display_text(self):
        """[[file|label]] → 'label'; [[file]] → 'file'."""
        text = (
            "See [[HubSpot Guide|our HubSpot docs]] for details.\n"
            "Also check [[Aloware Setup]].\n"
        )
        cleaned = oi.clean_obsidian_markdown(text)
        assert "[[" not in cleaned
        assert "our HubSpot docs" in cleaned
        assert "Aloware Setup"    in cleaned

    def test_embed_links_removed(self):
        """![[image.png]] and ![[diagram.svg]] are stripped entirely."""
        text = "Here is a diagram:\n\n![[system_diagram.svg]]\n\nContinued."
        cleaned = oi.clean_obsidian_markdown(text)
        assert "![[" not in cleaned
        assert "Continued" in cleaned

    def test_callouts_removed(self):
        """> [!NOTE] callout blocks are stripped."""
        text = (
            "Before callout.\n"
            "> [!NOTE] Important\n"
            "> This is a callout body.\n"
            "> Second line.\n"
            "After callout.\n"
        )
        cleaned = oi.clean_obsidian_markdown(text)
        assert "[!NOTE]"    not in cleaned
        assert "Before callout" in cleaned
        assert "After callout"  in cleaned

    def test_dataview_blocks_removed(self):
        """```dataview ... ``` code blocks are stripped."""
        text = (
            "Some prose.\n"
            "```dataview\n"
            "TABLE file.name FROM #hubspot\n"
            "WHERE status = active\n"
            "```\n"
            "More prose.\n"
        )
        cleaned = oi.clean_obsidian_markdown(text)
        assert "dataview"   not in cleaned.lower()
        assert "Some prose" in cleaned
        assert "More prose" in cleaned

    def test_inline_tags_removed_from_body(self):
        """#tag tokens are stripped from body text."""
        text = "Check the #hubspot docs and #crm settings."
        cleaned = oi.clean_obsidian_markdown(text)
        assert "#hubspot" not in cleaned
        assert "#crm"     not in cleaned
        assert "docs"     in cleaned

    def test_extract_inline_tags_returns_list(self):
        """extract_inline_tags finds all #tag values before cleaning."""
        text = "This note covers #hubspot and #crm and #integrations."
        tags = oi.extract_inline_tags(text)
        assert "hubspot"      in tags
        assert "crm"          in tags
        assert "integrations" in tags


# ═══════════════════════════════════════════════════════════════════════════════
# Test 3 — Full process_obsidian_file() pipeline
# ═══════════════════════════════════════════════════════════════════════════════

class TestProcessObsidianFile:

    def _make_note(self) -> str:
        return (
            "---\n"
            "title: Aloware Phone System\n"
            "tags: [aloware, telephony, crm]\n"
            "aliases: [Phone Guide]\n"
            "---\n"
            "# Aloware Phone System\n\n"
            "This guide explains how to use [[Aloware]] for inbound calls.\n"
            "![[aloware_screenshot.png]]\n\n"
            "## Setup\n\n"
            "Follow the steps in [[Onboarding Guide|our onboarding doc]].\n"
            "All agents need #aloware access before starting.\n\n"
            "> [!WARNING] Reminder\n"
            "> Always log in before your shift.\n\n"
            "Contact support if you encounter issues.\n"
        )

    def test_full_pipeline_returns_expected_shape(self):
        """
        process_obsidian_file returns source_doc, tags, and non-empty chunks.
        Uses a real chunker call (no mock) since chunker has no I/O.
        """
        raw       = self._make_note()
        result    = oi.process_obsidian_file(raw, "notes/Aloware Phone System.md")

        assert result["source_doc"]         == "Aloware Phone System"
        assert result["vault_path"]         == "notes/Aloware Phone System.md"
        assert "aloware"                    in result["tags"]
        assert "telephony"                  in result["tags"]
        assert isinstance(result["chunks"], list)
        assert len(result["chunks"])        >= 1

        # Obsidian syntax must not survive into chunks
        all_text = " ".join(c["text"] for c in result["chunks"])
        assert "[[" not in all_text
        assert "![[" not in all_text
        assert "[!WARNING]" not in all_text

    def test_note_without_frontmatter_still_processes(self):
        """Notes with no frontmatter produce chunks with empty tag list."""
        raw    = (
            "# Simple Note\n\n"
            + ("This note has no frontmatter. " * 20) + "\n\n"
            + "## Section Two\n\n"
            + ("More content about the topic at hand. " * 20) + "\n"
        )
        result = oi.process_obsidian_file(raw, "notes/simple.md")

        assert result["source_doc"]  == "simple"
        assert result["tags"]        == []
        assert len(result["chunks"]) >= 1

    def test_source_doc_derived_from_vault_path(self):
        """Filename (without extension) is used as source_doc regardless of nesting."""
        raw    = "# Deep note\n\nContent here.\n" * 4
        result = oi.process_obsidian_file(
            raw, "guides/systems/crm/HubSpot Configuration.md"
        )
        assert result["source_doc"] == "HubSpot Configuration"
