"""
Retry loop for OCI free-tier A1.Flex "Out of host capacity".
Standalone - nao depende do oci CLI (usa o SDK Python direto,
o que evita os problemas de quoting/encoding do PowerShell no Windows).
Ctrl+C pra parar a qualquer momento.
"""
import os
import ctypes
import datetime
import time
import winsound

import oci

from local_env import load_local_env, require_env

load_local_env()

AD = require_env("RETRY_AD")  # ex.: XXXX:SA-SAOPAULO-1-AD-1
IMAGE_ID = os.environ.get("OCI_IMAGE_ID", "ocid1.image.oc1.sa-saopaulo-1.aaaaaaaan3wnblici7l2kyy4l2k3ukfry22ehibmlal2smnj4x6t73vdxlaa")  # Canonical Ubuntu 22.04 aarch64 (imagem publica)
SUBNET_ID = require_env("RETRY_SUBNET_ID")
SSH_KEY_PATH = os.path.expanduser(os.environ.get("OCI_SSH_PUBKEY", "~/.ssh/ssh-key-2026-08-19.key.pub"))
DISPLAY_NAME = "vmnova"

INTERVAL_CAPACITY_S = 60   # padrao da comunidade pra nao martelar a API
INTERVAL_TRANSIENT_S = 15  # erros de rede/timeout, tentar de novo rapido

LOG_PATH = "retry-log.txt"


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main() -> None:
    config = oci.config.from_file()  # le ~/.oci/config, perfil DEFAULT
    compute = oci.core.ComputeClient(config)

    with open(SSH_KEY_PATH, "r", encoding="utf-8") as f:
        ssh_key = f.read().strip()

    details = oci.core.models.LaunchInstanceDetails(
        compartment_id=config["tenancy"],
        availability_domain=AD,
        display_name=DISPLAY_NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=2, memory_in_gbs=12
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=IMAGE_ID, boot_volume_size_in_gbs=200
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=SUBNET_ID, assign_public_ip=True
        ),
        metadata={"ssh_authorized_keys": ssh_key},
    )

    attempt = 0
    while True:
        attempt += 1
        log(f"Tentativa #{attempt}...")
        try:
            response = compute.launch_instance(details)
            instance_id = response.data.id
            log(f"SUCESSO! Instancia criada: {instance_id}")
            log("Aguardando estado RUNNING...")
            oci.wait_until(
                compute,
                compute.get_instance(instance_id),
                "lifecycle_state",
                "RUNNING",
                max_wait_seconds=600,
            )
            log("Instancia RUNNING.")
            winsound.Beep(1000, 400)
            ctypes.windll.user32.MessageBoxW(
                0, f"Instancia '{DISPLAY_NAME}' criada e rodando!\n{instance_id}",
                "OCI Free Tier", 0x40
            )
            break
        except oci.exceptions.ServiceError as e:
            if e.status == 500 and "Out of host capacity" in (e.message or ""):
                log(f"Sem capacidade ainda. Esperando {INTERVAL_CAPACITY_S}s...")
                time.sleep(INTERVAL_CAPACITY_S)
                continue
            log(f"ERRO INESPERADO (nao vou continuar tentando): [{e.status}] {e.message}")
            break
        except (oci.exceptions.ConnectTimeout, oci.exceptions.RequestException) as e:
            log(f"Timeout/erro de rede transitorio ({e}). Tentando de novo em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue
        except Exception as e:
            log(f"Erro inesperado, mas vou continuar tentando ({e}). Retomando em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue


if __name__ == "__main__":
    main()
