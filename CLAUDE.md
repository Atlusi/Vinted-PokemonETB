# CLAUDE.md — Vinted ETB Bot

## Project
A personal bot that watches Vinted for Pokémon Elite Trainer Box listings and sends a Discord alert (webhook) for each new listing that matches the searches in `config.json`. It runs on Luka's Mac mini as a launchd service. It is also a portfolio project for a June 2027 internship: recruiters will read the code, the README and the commit history.

Owner: Luka (16, learning Python and TypeScript). Luka decides. You implement and explain.

## Working rules (mandatory)
1. **Git: Luka makes every commit and push himself.** Never run `git add`, `git commit`, `git push`, `git stash`, `git reset`, `git checkout`/`git switch`, `git rebase`, `git merge` or anything else that changes the Git state. Read-only commands (`git status`, `git diff`, `git log`) are fine.
2. **Plan first.** Before each phase, use plan mode and show Luka the plan **in French**: the files you will create or change, and why. Wait for his approval.
3. **One small step at a time.** One step = one logical change = one future commit. After each step, stop and give the report below, then wait for Luka to commit before the next step.
4. **End-of-step report (in French):**
   - Ce que j'ai ajouté ou modifié (fichiers)
   - Ce que ça fait
   - Pourquoi c'est bénéfique
   - Comment vérifier (commandes à lancer, ce qu'il doit voir)
   - Commandes que j'ai lancées et leur résultat réel
   - Message de commit proposé (Conventional Commits, en anglais : `fix:`, `feat:`, `refactor:`, `test:`, `docs:`, `chore:`, `ci:`)
5. **Teach.** Luka must be able to explain this code in an interview. When you introduce a new idea (a pattern, a library, a SQL migration, a test mock), explain it in two or three plain French sentences in the report.
6. **Never invent results.** Run the tests and show the real output. If you could not run something, say so.
7. **Ask before deciding** anything listed as "Luka decides" in the prompt, and anything that changes the architecture.

## Data and secrets
- Never read, print, edit or delete `config.json`, `seen.db` or the `*.log` files. They hold real Discord webhook URLs and real data. Use `config.example.json` and temporary paths (`tmp_path` in pytest) instead.
- Never write a real webhook URL anywhere: not in code, tests, logs, the README or a report.
- Any change to the database schema needs a migration that keeps Luka's existing `seen.db` working.

## Network and Vinted
- Tests must never call Vinted or Discord. Mock every HTTP call.
- Do not run the bot against the real Vinted site and do not call a real webhook without asking Luka first. When a decision needs a real Vinted response, write a small script and let Luka run it.
- Keep the bot polite: low frequency, no parallel scraping. **Never add anti-bot evasion** (proxy rotation, fingerprint spoofing, CAPTCHA solving, faked browsers). If Vinted blocks requests, the bot waits and logs it.

## Conventions
- Python 3.11+. Keep dependencies few and pinned.
- New and refactored code: identifiers, comments and docstrings in English. Commit messages in English.
- README: in French, with a short English summary at the top.
- Format and lint with ruff. Tests with pytest.
