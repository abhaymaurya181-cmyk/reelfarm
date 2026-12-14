#!/usr/bin/env bash
# The API is the contract: export FastAPI's OpenAPI schema from the code and
# generate the UI's TypeScript types from it. Run after changing API models.
# The UI build fails if it uses a field the API no longer has.
set -euo pipefail
cd "$(dirname "$0")/.."
(cd api && uv run --quiet python -c '
import json, sys
from reelfarm_api.main import app
json.dump(app.openapi(), sys.stdout, indent=1)
') > ui/openapi.json
(cd ui && pnpm run --silent gen:api)
echo "wrote ui/openapi.json and ui/src/lib/schema.d.ts"
