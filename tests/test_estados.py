"""Testes dos estados de execução/cobertura e da combinação de cobertura."""
from __future__ import annotations

from api_juridica.estados import EstadoCobertura, EstadoExecucao, combinar_cobertura


def test_vazio_e_nao_verificado():
    assert combinar_cobertura([]) is EstadoCobertura.NAO_VERIFICADO


def test_unico_estado_mantem_se_a_si_mesmo():
    for estado in EstadoCobertura:
        assert combinar_cobertura([estado]) is estado
        assert combinar_cobertura([estado, estado]) is estado


def test_qualquer_nao_verificado_na_mistura_domina():
    misturas = [
        [EstadoCobertura.COMPLETO_NO_ESCOPO, EstadoCobertura.NAO_VERIFICADO],
        [EstadoCobertura.INDISPONIVEL, EstadoCobertura.NAO_VERIFICADO],
        [EstadoCobertura.SIGILOSO, EstadoCobertura.NAO_VERIFICADO, EstadoCobertura.PARCIAL],
    ]
    for mistura in misturas:
        assert combinar_cobertura(mistura) is EstadoCobertura.NAO_VERIFICADO


def test_qualquer_nao_autorizado_domina_mistura_efetiva():
    assert (
        combinar_cobertura([EstadoCobertura.COMPLETO_NO_ESCOPO, EstadoCobertura.NAO_AUTORIZADO])
        is EstadoCobertura.NAO_AUTORIZADO
    )


def test_mistura_efetiva_qualquer_e_parcial():
    pares = [
        (EstadoCobertura.COMPLETO_NO_ESCOPO, EstadoCobertura.NAO_LOCALIZADO_NO_ESCOPO),
        (EstadoCobertura.COMPLETO_NO_ESCOPO, EstadoCobertura.INDISPONIVEL),
        (EstadoCobertura.SIGILOSO, EstadoCobertura.INDISPONIVEL),
        (EstadoCobertura.PARCIAL, EstadoCobertura.COMPLETO_NO_ESCOPO),
    ]
    for a, b in pares:
        assert combinar_cobertura([a, b]) is EstadoCobertura.PARCIAL


def test_valores_sao_estaveis_para_api():
    assert EstadoExecucao.PENDENTE.value == "pendente"
    assert EstadoExecucao.EM_EXECUCAO.value == "em_execucao"
    assert EstadoExecucao.CONCLUIDA.value == "concluida"
    assert EstadoExecucao.FALHOU.value == "falhou"
    assert EstadoExecucao.CANCELADA.value == "cancelada"
    assert EstadoCobertura.NAO_LOCALIZADO_NO_ESCOPO.value == "nao_localizado_no_escopo"
    assert EstadoCobertura.SIGILOSO.value == "sigiloso_anonimizado"
    assert EstadoCobertura.COMPLETO_NO_ESCOPO.value == "completo_no_escopo"
