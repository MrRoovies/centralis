"""
Webhook que recebe os Call Events da GoTo, atualiza a Chamada e avisa o agente
pelo WebSocket.

    GoTo --POST--> /webhooks/goto/<segredo>/  (esta view)
                      |-> atualiza Chamada (banco)
                      '-> enviar("chamada_status", {...}, user_id=agente)  -> ws_server -> navegador

Onde colocar: <seu_app>/goto_webhook.py

urls.py:
    from .goto_webhook import webhook_goto
    path("webhooks/goto/<str:segredo>/", webhook_goto, name="webhook_goto"),

settings.py:
    GOTO_WEBHOOK_SECRET = os.environ["GOTO_WEBHOOK_SECRET"]   # texto longo e aleatório
    GOTO_WEBHOOK_DEBUG = False   # True = loga o JSON cru de cada requisição (útil no 1º teste)

No model Chamada, adicione (e rode makemigrations/migrate):
    ultimo_sequence = models.IntegerField(null=True, blank=True)

Atenção: a rota precisa estar liberada de login e de qualquer middleware que
exija autenticação ou tenant, porque quem chama é a GoTo.
"""

import hmac
import json
import logging
import re

from django.conf import settings
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from ws_push import enviar
from apps.campanhas.models import Chamada  # <-- AJUSTE o nome do app

log = logging.getLogger(__name__)


def _diagnostico(msg, *args):
    """
    Explica por que um evento foi ignorado. Só aparece com GOTO_WEBHOOK_DEBUG = True:
    a assinatura é da conta inteira, então em produção isso seria só ruído.
    """
    nivel = logging.WARNING if getattr(settings, "GOTO_WEBHOOK_DEBUG", False) else logging.DEBUG
    log.log(nivel, msg, *args)


# ──────────────────────────────────────────────────────────────
# Helpers de leitura do evento
# ──────────────────────────────────────────────────────────────
def extrair_evento(corpo):
    """
    Procura o objeto com "metadata" + "state" nos lugares prováveis do envelope.
    Ative GOTO_WEBHOOK_DEBUG no primeiro teste real para confirmar o formato.
    """
    content = corpo.get("content") if isinstance(corpo, dict) else None
    candidatos = [
        corpo,
        content,
        content.get("payload") if isinstance(content, dict) else None,
        corpo.get("payload") if isinstance(corpo, dict) else None,
    ]
    for c in candidatos:
        if isinstance(c, dict) and "state" in c and "metadata" in c:
            return c
    return None


def so_digitos(s):
    return re.sub(r"\D", "", s or "")


def mesmo_numero(a, b):
    """Compara pelos últimos 8 dígitos (tolera +55, DDD, formatação)."""
    a, b = so_digitos(a), so_digitos(b)
    return bool(a) and bool(b) and a[-8:] == b[-8:]


def participantes_por_tipo(state):
    linha, telefone = None, None
    for p in state.get("participants", []):
        tipo = (p.get("type") or {}).get("value")
        if tipo == "LINE" and linha is None:
            linha = p
        elif tipo == "PHONE_NUMBER" and telefone is None:
            telefone = p
    return linha, telefone


# ──────────────────────────────────────────────────────────────
# Push para o navegador
# ──────────────────────────────────────────────────────────────
def destino_ws(chamada):
    """
    Id do destinatário no WebSocket. Tem que ser IGUAL ao usado em gerar_token().
    Se você prefixar o cliente (multi-tenant), faça aqui também:
        return f"{schema}:{chamada.usuario_id}"
    """
    return chamada.usuario_id


def notificar(chamada):
    if not chamada.usuario_id:
        return
    dados = {
        "chamada_id": chamada.pk,
        "status": chamada.status,
        "ativa": chamada.chamada_ativa,
        "numero": chamada.numero,
        "cliente_id": getattr(chamada, "cliente_id", None),  # None se o model não tem o campo
    }
    destino = destino_ws(chamada)

    def _push():
        try:
            enviar("chamada_status", dados, user_id=destino)
        except Exception:  # noqa: BLE001 - o banco já está certo; o push é "best effort"
            log.exception("Falha ao enviar push da chamada %s", dados["chamada_id"])

    transaction.on_commit(_push)  # só avisa depois que o banco gravou


# ──────────────────────────────────────────────────────────────
# Regras de atualização da Chamada
# ──────────────────────────────────────────────────────────────
@transaction.atomic
def processar(evento):
    metadata = evento["metadata"]
    state = evento["state"]
    csid = metadata.get("conversationSpaceId")
    tipo = state.get("type")                      # STARTING | ACTIVE | ENDING
    seq = state.get("sequenceNumber")
    quando = parse_datetime(state.get("timestamp") or "") or timezone.now()
    linha, telefone = participantes_por_tipo(state)

    # ── STARTING: liga o evento à Chamada criada pelo nosso discar() ──
    if tipo == "STARTING":
        if metadata.get("direction") != "OUTBOUND":
            _diagnostico("STARTING ignorado: direction=%s (só OUTBOUND)", metadata.get("direction"))
            return  # ignora recebidas e chamadas de outras pessoas da conta

        line_id = ((linha or {}).get("type") or {}).get("lineId")
        numero = ((telefone or {}).get("type") or {}).get("number")

        candidatas = Chamada.objects.select_for_update().filter(
            chamada_ativa=True, conversation_space_id__isnull=True
        )
        if line_id:
            candidatas = candidatas.filter(line_id=line_id)

        chamada = None
        for c in candidatas.order_by("-data_hora_inicio")[:10]:
            if numero is None or mesmo_numero(c.numero, numero):
                chamada = c
                break
        if not chamada:
            _diagnostico(
                "STARTING sem Chamada correspondente: line_id=%s numero=%s csid=%s. "
                "Precisa existir uma Chamada ativa, sem conversation_space_id, com esse line_id "
                "e número terminando igual.", line_id, numero, csid,
            )
            return  # chamada que não foi disparada pelo CRM

        chamada.conversation_space_id = csid
        chamada.leg_id = (linha or {}).get("legId")
        chamada.status = "RINGING"
        chamada.ultimo_sequence = seq
        chamada.raw_payload = evento
        chamada.save()
        notificar(chamada)
        return

    # ── ACTIVE / ENDING: já conhecemos a chamada pelo conversationSpaceId ──
    chamada = (
        Chamada.objects.select_for_update().filter(conversation_space_id=csid).first()
    )
    if not chamada:
        _diagnostico("%s sem Chamada para conversationSpaceId=%s (STARTING não casou antes?)", tipo, csid)
        return

    # Repetido ou fora de ordem: ignora
    if seq is not None and chamada.ultimo_sequence is not None and seq <= chamada.ultimo_sequence:
        _diagnostico("%s ignorado: sequenceNumber %s <= último %s", tipo, seq, chamada.ultimo_sequence)
        return

    status_anterior = chamada.status
    chamada.ultimo_sequence = seq
    chamada.raw_payload = evento

    if tipo == "ACTIVE":
        status_cliente = ((telefone or {}).get("status") or {}).get("value")
        if status_cliente == "CONNECTED" and chamada.status != "CONNECTED":
            chamada.status = "CONNECTED"
            chamada.data_hora_atendida = quando

    elif tipo == "ENDING" and chamada.chamada_ativa:
        chamada.status = "COMPLETED" if chamada.status == "CONNECTED" else "NO_ANSWER"
        chamada.chamada_ativa = False
        chamada.data_hora_fim = quando

    chamada.save()
    if chamada.status != status_anterior:
        notificar(chamada)


# ──────────────────────────────────────────────────────────────
# View
# ──────────────────────────────────────────────────────────────
@csrf_exempt
def webhook_goto(request, segredo):
    esperado = getattr(settings, "GOTO_WEBHOOK_SECRET", "")
    if not esperado or not hmac.compare_digest(segredo.encode(), esperado.encode()):
        raise Http404  # 404 em vez de 403: não revela que a rota existe

    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    corpo = request.body
    if not corpo.strip():
        return HttpResponse(status=200)  # ping vazio que a GoTo manda ao criar o canal

    if getattr(settings, "GOTO_WEBHOOK_DEBUG", False):
        log.warning("GOTO RAW: %s", corpo[:5000])

    try:
        evento = extrair_evento(json.loads(corpo))
        if evento:
            processar(evento)
        else:
            _diagnostico("Formato de evento não reconhecido (sem metadata/state): %s", corpo[:500])
    except Exception:  # noqa: BLE001
        # Responde 200 mesmo assim: a política de reenvio da GoTo não está documentada
        # e um erro nosso não deve virar tempestade de reenvios. O erro fica no log.
        log.exception("Erro ao processar webhook da GoTo")

    return HttpResponse(status=200)