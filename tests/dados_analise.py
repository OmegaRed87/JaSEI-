"""Cartão fictício válido para simulações de publicação."""


def cartao(**campos):
    return {"pedido": "Pedido", "classificacao": "Outros", "prioridade": "média",
            "provavel_resposta": "Responder ao pedido.", "pendencias": [], "profundidade": "completa",
            "resposta": {"modelo_id": "", "tipo_sei": "Despacho", "destinatario": "UNIDADE",
                         "motivo": "Responder ao pedido."}, **campos}
