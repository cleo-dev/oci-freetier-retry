# oci-freetier-retry

Scripts em Python que ficam tentando criar uma VM ARM (VM.Standard.A1.Flex) na **Oracle Cloud (OCI)**, região São Paulo, até conseguir. Elas contornam o erro *"Out of host capacity"*, comum no plano Always Free.

| Script | O que faz |
|---|---|
| `retry_launch.py` | Repete `launch_instance` a cada 60 s até a VM `vmnova` ser criada. Toca um som e mostra um aviso no Windows quando dá certo. |
| `deploy_teamspeak.py` | Variante para a conta trial (perfil `FREETIER2`): cria a VM **acima** do limite free (3 OCPU / 18 GB) com Docker + TeamSpeak 6 via cloud-init e, quando ela estiver RUNNING, reduz para 2 OCPU / 12 GB (dentro do Always Free). O docstring do arquivo explica a estratégia. |

## Como rodar
```powershell
pip install oci
python retry_launch.py          # Ctrl+C para parar
python deploy_teamspeak.py
```

## Pré-requisitos (fora do git)
- **`~/.oci/config`**: credenciais da API da OCI (user, fingerprint, tenancy, region, key_file). O `config.txt` desta pasta é só uma cópia local e não é versionado.
- **Chave privada da API** (`*.pem`): fica na pasta, mas é ignorada pelo git. Se perder, gere outra no Console da OCI > Perfil > API Keys.
- **Chave SSH pública da VM**: por padrão `~/.ssh/ssh-key-2026-08-19.key.pub` (só a parte pública é enviada para a VM). Outro caminho pode ser passado pela variável de ambiente `OCI_SSH_PUBKEY`.
- Windows (os scripts usam `winsound` e `ctypes` para o aviso).

## Configuração (`.env`)
Os IDs da conta ficam num `.env` local (fora do git). Copie o modelo e preencha:
```powershell
copy .env.example .env
```
| Variável | Usada por | O que é |
|---|---|---|
| `RETRY_AD`, `RETRY_SUBNET_ID` | `retry_launch.py` | Availability domain e subnet da conta do perfil `DEFAULT` |
| `TS_AD`, `TS_SUBNET_ID` | `deploy_teamspeak.py` | Os mesmos dados para o perfil `FREETIER2` |
| `OCI_IMAGE_ID` (opcional) | ambos | Imagem da VM; o padrão é Ubuntu 22.04 aarch64 |

A tenancy (compartimento raiz) é lida do próprio `~/.oci/config`.
