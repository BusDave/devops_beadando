# Architektúra-döntések (ADR)

| # | Döntés |
|---|---|
| [0001](0001-python-fastapi.md) | Python + FastAPI, egy image több szereppel |
| [0002](0002-postgres-as-queue.md) | Feladatsor PostgreSQL-ben (SKIP LOCKED + lease) |
| [0003](0003-rule-language.md) | Saját, biztonságos szabálynyelv |
| [0004](0004-supply-chain.md) | Artifact: GHCR, Trivy-kapu publikálás előtt, SPDX SBOM |
| [0005](0005-kubernetes-kind-helm.md) | Kubernetes: kind + Helm, values környezetenként, titkok a Giten kívül |
| [0006](0006-migrations-and-rollback.md) | Expand/contract migrációk, visszaállítás Git reverttel |
| [0007](0007-iac-and-config.md) | IaC és konfiguráció: OpenTofu + bootstrap script + Argo CD (Ansible helyett) |
