"""
Cria (ou apaga) o canal de Webhook e a assinatura de Call Events na GoTo.

Onde colocar: <seu_app>/management/commands/criar_canal_goto.py

Antes de criar:
  - A view do webhook já precisa estar no ar e alcançável pela internet
    (produção, ou um túnel tipo ngrok no localhost). Ao criar o canal, a GoTo
    manda uma requisição vazia para a URL.
  - settings: GOTO_CLIENT_ID, GOTO_CLIENT_SECRET, GOTO_PAT
    (PAT de um SUPER ADMIN, com os scopes de Notification Channel e Call Events;
    a doc exige que o MESMO token crie o canal e a assinatura).

Criar:
    python manage.py criar_canal_goto --url https://SEU_DOMINIO/webhooks/goto/SEGREDO/

Apagar (use o resourceURL que o comando imprimiu ao criar):
    python manage.py criar_canal_goto --apagar <resourceURL>

ATENÇÃO: o canal e a assinatura valem para a CONTA INTEIRA da GoTo. Se a URL do túnel
mudar, o canal antigo continua existindo apontando para uma URL morta: apague-o.
O canal de Webhook tem validade praticamente permanente (channelLifetime = 2147483647).
"""

import base64

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

AUTH_URL = "https://authentication.logmeininc.com/oauth/token"
ADMIN_ME_URL = "https://api.getgo.com/admin/rest/v1/me"
CHANNELS_URL = "https://api.goto.com/notification-channel/v1/channels"
SUBSCRIPTIONS_URL = "https://api.goto.com/call-events/v1/subscriptions"


def checar(resp, contexto):
    if not resp.ok:
        raise CommandError(f"{contexto} falhou (HTTP {resp.status_code}): {resp.text}")
    return resp


class Command(BaseCommand):
    help = "Cria o canal Webhook + assinatura de Call Events na GoTo, ou apaga um canal."

    def add_arguments(self, parser):
        parser.add_argument("--url", help="URL pública do webhook (com o segredo)")
        parser.add_argument("--apelido", default="crm-webhook", help="Apelido do canal")
        parser.add_argument("--apagar", metavar="RESOURCE_URL", help="Apaga o canal desse resourceURL")

    def _access_token(self):
        cred = f"{settings.GOTO_CLIENT_ID}:{settings.GOTO_CLIENT_SECRET}"
        basic = base64.b64encode(cred.encode()).decode()
        resp = checar(requests.post(
            AUTH_URL,
            headers={
                "Authorization": f"Basic {basic}",
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"grant_type": "personal_access_token", "pat": settings.GOTO_PAT},
            timeout=20,
        ), "Troca do PAT por access_token")
        return resp.json()["access_token"]

    def handle(self, *args, **opts):
        if opts["apagar"]:
            return self._apagar(opts["apagar"])
        if not opts["url"]:
            raise CommandError("Informe --url (para criar) ou --apagar (para remover um canal).")
        self._criar(opts["url"], opts["apelido"])

    def _apagar(self, resource_url):
        token = self._access_token()
        resp = requests.delete(resource_url, headers={"Authorization": f"Bearer {token}"}, timeout=20)
        checar(resp, "Remoção do canal")
        self.stdout.write(self.style.SUCCESS(f"Canal removido (HTTP {resp.status_code})."))

    def _criar(self, url, apelido):
        token = self._access_token()
        auth = {"Authorization": f"Bearer {token}"}

        # accountKey
        resp = checar(requests.get(ADMIN_ME_URL, headers=auth, timeout=20), "Consulta do accountKey")
        contas = resp.json().get("accounts", [])
        if not contas:
            raise CommandError("Nenhuma conta encontrada para o usuário do token.")
        account_key = contas[0]["key"]

        # Canal de webhook (a GoTo manda um POST vazio para a URL ao criar)
        resp = checar(requests.post(
            f"{CHANNELS_URL}/{apelido}",
            headers={**auth, "Content-Type": "application/json"},
            json={"channelType": "Webhook", "webhookChannelData": {"webhook": {"url": url}}},
            timeout=20,
        ), "Criação do canal de webhook")
        canal = resp.json()
        channel_id = canal["channelId"]
        self.stdout.write(self.style.SUCCESS(f"Canal criado: {channel_id}"))

        # Assinatura de Call Events nesse canal (conta inteira)
        checar(requests.post(
            SUBSCRIPTIONS_URL,
            headers={**auth, "Content-Type": "application/json"},
            json={
                "channelId": channel_id,
                "accountKeys": [{"id": account_key, "events": ["STARTING", "ENDING"]}],
            },
            timeout=20,
        ), "Criação da assinatura de Call Events")
        self.stdout.write(self.style.SUCCESS("Assinatura de Call Events criada."))

        self.stdout.write(f"channelId  : {channel_id}")
        self.stdout.write(f"resourceURL: {canal.get('resourceURL', '(não retornado)')}")
        self.stdout.write("Guarde o resourceURL: é ele que o --apagar usa para remover este canal.")