# Secrets policy
1. Secrets come only from environment variables or `.env`, loaded through `rca_copilot.config.Settings`.
2. Never in code, notebooks, prompts, test fixtures or commit messages. gitleaks blocks commits that contain them.
3. Every secret field is `SecretStr`, so it never prints.
4. Cloud kets never live on this laptop's dev environment; deploy credentials come later via CI secrets.
5. If a key leaks: revoke it first, then clean history.
