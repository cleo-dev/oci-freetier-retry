"""
Deploy de um servidor TeamSpeak 6 na conta OCI free trial (perfil FREETIER2).

Estrategia: A1.Flex esta com "Out of host capacity" pra qualquer tamanho no
momento (testado com CreateComputeCapacityReport E com launch_instance real
em 2/12, 3/18, 4/24 e 8/48 -- todos falharam igual, entao nao e um throttle
especifico do pool Always Free, e falta de capacidade fisica mesmo).

Por isso a abordagem e:
  1. Fica tentando lancar VM.Standard.A1.Flex ACIMA do teto Always Free
     (3 OCPU / 18 GB) com Docker + TeamSpeak 6 via cloud-init, repetindo em
     "Out of host capacity" ate a capacidade abrir (pode ser ate maior que a
     free, ja que nao sabemos se um pedido menor teria prioridade diferente).
  2. Assim que a instancia estiver RUNNING, reduz a shape_config pra 2 OCPU /
     12 GB via update_instance -- mesma familia de shape (A1.Flex o tempo
     todo, so muda o tamanho), o que e uma operacao de resize normal e
     independente de capacidade nova (esta encolhendo, nao pedindo mais).
     Isso encaixa automaticamente no Always Free.

Custo: entre o lancamento e a reducao, a instancia roda acima do teto free e
cobra (coberto pelo credito de trial de US$100/30 dias) por pouco tempo. Ctrl+C
pra parar a qualquer momento.
"""
import os
import base64
import ctypes
import datetime
import time
import winsound

import oci

from local_env import load_local_env, require_env

load_local_env()

PROFILE = "FREETIER2"
AD = require_env("TS_AD")  # ex.: XXXX:SA-SAOPAULO-1-AD-1
IMAGE_ID = os.environ.get("OCI_IMAGE_ID", "ocid1.image.oc1.sa-saopaulo-1.aaaaaaaan3wnblici7l2kyy4l2k3ukfry22ehibmlal2smnj4x6t73vdxlaa")  # Canonical-Ubuntu-22.04-aarch64
SUBNET_ID = require_env("TS_SUBNET_ID")
SSH_KEY_PATH = os.path.expanduser(os.environ.get("OCI_SSH_PUBKEY", "~/.ssh/ssh-key-2026-08-19.key.pub"))
DISPLAY_NAME = "teamspeak6"

OVERSIZED_OCPUS = 3
OVERSIZED_MEMORY_GBS = 18
TARGET_OCPUS = 2
TARGET_MEMORY_GBS = 12
BOOT_VOLUME_GBS = 200  # teto do Always Free (boot + block volumes combinados)

INTERVAL_CAPACITY_S = 60
INTERVAL_TRANSIENT_S = 15

LOG_PATH = "retry-log.txt"

CLOUD_INIT = """#!/bin/bash
set -e
export DEBIAN_FRONTEND=noninteractive
exec > /var/log/ts6-setup.log 2>&1

apt-get update
apt-get install -y docker.io iptables-persistent
systemctl enable --now docker

iptables -I INPUT -p tcp --dport 9987 -j ACCEPT
iptables -I INPUT -p udp --dport 9987 -j ACCEPT
iptables -I INPUT -p tcp --dport 30033 -j ACCEPT
iptables -I INPUT -p tcp --dport 10011 -j ACCEPT
iptables -I INPUT -p udp --dport 49152:65535 -j ACCEPT
netfilter-persistent save

docker volume create ts6-data
docker run -d \\
  --name teamspeak6 \\
  --restart unless-stopped \\
  --network host \\
  -e TSSERVER_LICENSE_ACCEPTED=accept \\
  -v ts6-data:/var/tsserver/ \\
  teamspeaksystems/teamspeak6-server:latest
"""


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def notify(title: str, body: str) -> None:
    winsound.Beep(1000, 400)
    ctypes.windll.user32.MessageBoxW(0, body, title, 0x40)


def launch_oversized_instance(compute, compartment_id, ssh_key: str):
    details = oci.core.models.LaunchInstanceDetails(
        compartment_id=compartment_id,
        availability_domain=AD,
        display_name=DISPLAY_NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=OVERSIZED_OCPUS, memory_in_gbs=OVERSIZED_MEMORY_GBS
        ),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=IMAGE_ID, boot_volume_size_in_gbs=BOOT_VOLUME_GBS
        ),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=SUBNET_ID, assign_public_ip=True
        ),
        metadata={
            "ssh_authorized_keys": ssh_key,
            "user_data": base64.b64encode(CLOUD_INIT.encode("utf-8")).decode("utf-8"),
        },
    )

    attempt = 0
    while True:
        attempt += 1
        log(f"[lancar A1.Flex {OVERSIZED_OCPUS}/{OVERSIZED_MEMORY_GBS}] Tentativa #{attempt}...")
        try:
            response = compute.launch_instance(details)
            return response.data.id
        except oci.exceptions.ServiceError as e:
            if e.status == 500 and "Out of host capacity" in (e.message or ""):
                log(f"[lancar A1.Flex] Sem capacidade ainda. Esperando {INTERVAL_CAPACITY_S}s...")
                time.sleep(INTERVAL_CAPACITY_S)
                continue
            log(f"[lancar A1.Flex] ERRO INESPERADO: [{e.status}] {e.message}")
            raise
        except (oci.exceptions.ConnectTimeout, oci.exceptions.RequestException) as e:
            log(f"[lancar A1.Flex] Timeout/erro de rede transitorio ({e}). Tentando de novo em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue
        except Exception as e:
            log(f"[lancar A1.Flex] Erro inesperado, mas vou continuar tentando ({e}). Retomando em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue


def shrink_to_free_tier(compute, instance_id: str) -> None:
    update_details = oci.core.models.UpdateInstanceDetails(
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.UpdateInstanceShapeConfigDetails(
            ocpus=TARGET_OCPUS, memory_in_gbs=TARGET_MEMORY_GBS
        ),
    )

    attempt = 0
    while True:
        attempt += 1
        log(f"[reduzir p/ {TARGET_OCPUS}/{TARGET_MEMORY_GBS}] Chamando update_instance (tentativa #{attempt})...")
        try:
            compute.update_instance(instance_id, update_details)
            log("[reduzir] Pedido de resize aceito.")
            return
        except oci.exceptions.ServiceError as e:
            log(f"[reduzir] ERRO: [{e.status}] {e.message}. Tentando de novo em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue
        except (oci.exceptions.ConnectTimeout, oci.exceptions.RequestException) as e:
            log(f"[reduzir] Timeout/erro de rede transitorio ({e}). Tentando de novo em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue
        except Exception as e:
            log(f"[reduzir] Erro inesperado, mas vou continuar tentando ({e}). Retomando em {INTERVAL_TRANSIENT_S}s...")
            time.sleep(INTERVAL_TRANSIENT_S)
            continue


def get_public_ip(compute, network, compartment_id, instance_id) -> str:
    attachments = compute.list_vnic_attachments(compartment_id, instance_id=instance_id).data
    vnic = network.get_vnic(attachments[0].vnic_id).data
    return vnic.public_ip


def main() -> None:
    config = oci.config.from_file(profile_name=PROFILE)
    compartment_id = config["tenancy"]
    compute = oci.core.ComputeClient(config)
    network = oci.core.VirtualNetworkClient(config)

    with open(SSH_KEY_PATH, "r", encoding="utf-8") as f:
        ssh_key = f.read().strip()

    log(f"=== Fase 1: lancando A1.Flex {OVERSIZED_OCPUS} OCPU/{OVERSIZED_MEMORY_GBS}GB (acima do teto free) ===")
    instance_id = launch_oversized_instance(compute, compartment_id, ssh_key)
    log(f"Instancia criada: {instance_id}. Aguardando RUNNING...")
    oci.wait_until(
        compute, compute.get_instance(instance_id), "lifecycle_state", "RUNNING",
        max_wait_seconds=600,
    )
    log("Instancia RUNNING. Cloud-init vai instalar Docker + TeamSpeak 6 em background.")

    log(f"=== Fase 2: reduzindo para {TARGET_OCPUS} OCPU/{TARGET_MEMORY_GBS}GB (Always Free) ===")
    shrink_to_free_tier(compute, instance_id)
    log("Aguardando RUNNING pos-resize...")
    oci.wait_until(
        compute, compute.get_instance(instance_id), "lifecycle_state", "RUNNING",
        max_wait_seconds=600,
    )

    ip = get_public_ip(compute, network, compartment_id, instance_id)
    log(f"SUCESSO! Instancia '{DISPLAY_NAME}' rodando em A1.Flex {TARGET_OCPUS}/{TARGET_MEMORY_GBS} (Always Free). IP publico: {ip}")
    log(f"SSH: ssh -i <chave-privada> ubuntu@{ip}")
    log(f"TeamSpeak: conectar em {ip} (porta 9987/UDP). Transferencia de arquivo: {ip}:30033")
    notify(
        "TeamSpeak 6 pronto!",
        f"Instancia '{DISPLAY_NAME}' reduzida para Always Free e rodando.\n"
        f"IP: {ip}\nTeamSpeak: {ip}:9987",
    )


if __name__ == "__main__":
    main()
