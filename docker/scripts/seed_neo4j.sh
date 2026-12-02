#!/usr/bin/env bash
# seed_neo4j.sh — Seeds audit cluster data into Neo4j
# Run from the docker/ directory after `docker compose up -d`
#
# Usage:
#   cd docker && bash scripts/seed_neo4j.sh

set -euo pipefail

NEO4J_CONTAINER="asaar-neo4j"
NEO4J_USER="neo4j"
NEO4J_PASS="${NEO4J_PASSWORD:-AsaarLocal2024!}"
CYPHER_FILE="$(dirname "$0")/../init/neo4j_seed.cypher"

echo "⏳ Waiting for Neo4j to be ready..."
for i in $(seq 1 30); do
  if docker exec "$NEO4J_CONTAINER" cypher-shell \
      -u "$NEO4J_USER" -p "$NEO4J_PASS" \
      "RETURN 1" &>/dev/null; then
    echo "✅ Neo4j is ready"
    break
  fi
  echo "   attempt $i/30 — retrying in 5s..."
  sleep 5
done

echo "🌱 Running seed..."
docker exec -i "$NEO4J_CONTAINER" cypher-shell \
  -u "$NEO4J_USER" \
  -p "$NEO4J_PASS" \
  --format plain \
  < "$CYPHER_FILE"

echo "🎉 Neo4j seed complete. 11 audit clusters loaded."
