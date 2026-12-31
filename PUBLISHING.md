# Publishing the TRS connector

## 1. GitHub
1. On github.com, create a **public** repository named `trs-mcp` under `strumbullarcorp`, with no README, licence or .gitignore.
2. In this folder:
   ```
   git init -b main
   git add .
   git commit -m "TRS connector 0.4.2"
   git remote add origin https://github.com/strumbullarcorp/trs-mcp.git
   git push -u origin main
   ```
3. On the repository page: About (the gear icon) -> add a description and the topics
   `mcp`, `mcp-server`, `claude`, `cursor`, `ai-agents`, `context-engineering`, `token-reduction`.

## 2. PyPI (so `pip install trs-mcp` works)
1. Make an account on pypi.org and turn on two-factor authentication.
2. PyPI -> Your account -> Publishing -> add a **pending publisher**: project `trs-mcp`, owner `strumbullarcorp`,
   repository `trs-mcp`, workflow `publish.yml`, environment `pypi`.
3. On GitHub: Settings -> Environments -> New environment -> `pypi`.
4. On GitHub: Releases -> Draft a new release -> tag `v0.4.2` -> Publish. The "publish to PyPI" workflow uploads it.
   If PyPI refuses because the name `trs-mcp` is taken, choose another name in `pyproject.toml`, `server.json` and
   the README's install lines, and release again.

## 3. MCP Registry (so AI tools can find it)
After the PyPI release is live:
1. Download `mcp-publisher` for your system from https://github.com/modelcontextprotocol/registry/releases
2. In this folder: `mcp-publisher login github`, then `mcp-publisher publish`.
   It checks that the README on PyPI contains `mcp-name: io.github.strumbullarcorp/trs-mcp` (it does, as a hidden comment).
The registry is in preview: its data can still change or be reset.

## 4. The homepage on Cloudflare (free)
`site/` is the TRS homepage and `wrangler.jsonc` tells Cloudflare to publish it as a static site.
1. Cloudflare dashboard -> Workers & Pages -> Create -> import this GitHub repository.
2. Name the project `trs` (the same as `"name"` in `wrangler.jsonc`). Keep the deploy command `npx wrangler deploy`.
3. Every push to `main` publishes the site again, at `https://trs.<your-account>.workers.dev`. To use your own address,
   add a custom domain in the project's settings (the domain's DNS must be on Cloudflare).

## Later releases
Raise `version` in `pyproject.toml`, `trs_mcp/__init__.py` and both places in `server.json` (in the private
repository, then export again), publish a GitHub release, then `mcp-publisher publish` again.
