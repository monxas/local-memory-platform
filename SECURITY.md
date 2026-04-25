# Security / Privacy

This tool indexes local Markdown memory. Your memory may contain secrets, private chat logs, IP addresses, tokens, credentials, personal notes, or operational data.

Before publishing or sharing a repo:

- Do not commit real `memory/*.md` files unless intentionally public.
- Do not commit generated `vector_memory/` databases or indexes.
- Do not commit `.env`, API keys, private Telegram/Gmail exports, or production runbooks with secrets.
- Run a secret scan before pushing.
- Prefer example/synthetic memory files for public repos.

Suggested check:

```bash
grep -RInE "TOKEN|SECRET|API_KEY|password|passwd|Bearer|192\.168\.|@gmail|telegram" . \
  --exclude-dir=.git --exclude-dir=vector_memory --exclude='*.pyc'
```
