@AGENTS.md

## Claude Code Notes

- Project skills live in `.agents/skills/`. `.claude/skills` is a symlink to that folder, so edit the originals.
- The Drift MCP server is configured in `.mcp.json`. Run `drift init -y` and `drift scan backend frontend tests --force` once per fresh clone, because `.drift/` is not committed.
- Create `backend/.venv` with `python3.11 -m venv`. `uv venv` writes a `.gitignore` containing `*` inside the environment, and Drift then skips all backend files. If the environment came from uv, delete `backend/.venv/.gitignore` before scanning.
- The backend suite needs both `backend/requirements.txt` and `livekit_agent/requirements.txt`.
- If pstack is not installed, follow the Default Implementation Workflow in `AGENTS.md`.
