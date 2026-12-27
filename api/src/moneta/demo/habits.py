"""What the synthetic household pays and receives every month."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Habit:
    """One line that comes back every month, or every few months.

    `spread` moves the amount by up to that many cents, always the same way for the same month.
    `half` is the scope that carries half of the line, and `child` marks a cost of the child.
    """

    day: int
    text: str
    cents: int
    spread: int
    scope: str
    category: str
    every: int = 1
    half: str | None = None
    child: bool = False
    tag: str | None = None


HOUSE = (
    Habit(1, "TRF SEPA DE ADA EXEMPLO", 145000, 0, "joint", "transferencias"),
    Habit(1, "TRF SEPA DE BIA EXEMPLO", 120000, 0, "joint", "transferencias"),
    Habit(2, "DD BANCO HABITACAO TESTE", -61240, 0, "joint", "casa"),
    Habit(4, "COMPRA MERCADO AZUL", -8630, 2400, "joint", "alimentacao"),
    Habit(6, "DD ELETRICIDADE TESTE", -5820, 2100, "joint", "casa"),
    Habit(8, "DD AGUA MUNICIPAL TESTE", -2410, 600, "joint", "casa", every=2),
    Habit(9, "DD FIBRA TESTE", -3990, 0, "joint", "casa"),
    Habit(10, "DD COLEGIO TESTE", -28500, 0, "joint", "child_1", child=True),
    Habit(11, "COMPRA MERCADO AZUL", -9470, 2600, "joint", "alimentacao"),
    Habit(12, "COMPRA POSTO COMBUSTIVEL", -5630, 900, "joint", "carro"),
    Habit(14, "COMPRA FARMACIA CENTRAL", -1870, 1100, "joint", "saude"),
    Habit(15, "COMPRA MERCEARIA DO BAIRRO", -2140, 800, "joint", "alimentacao"),
    Habit(18, "COMPRA MERCADO AZUL", -10250, 3000, "joint", "alimentacao", half="ada"),
    Habit(20, "DD SEGURO AUTO TESTE", -9640, 0, "joint", "carro", every=3),
    Habit(21, "COMPRA LOJA INFANTIL", -3320, 1500, "joint", "child_1", every=2, child=True),
    Habit(24, "LEV ATM CENTRO", -6000, 0, "joint", "levantamento"),
    Habit(26, "COMPRA MERCADO AZUL", -7980, 2200, "joint", "alimentacao"),
)
OWN = (
    Habit(1, "TRF IMEDIATA P/ CONTA CASA", -145000, 0, "ada", "transferencias"),
    Habit(3, "DD GINASIO TESTE", -3490, 0, "ada", "saude"),
    Habit(7, "COMPRA LIVRARIA TESTE", -1960, 900, "ada", "entretenimento"),
    Habit(13, "COMPRA CAFE DA ESQUINA", -640, 280, "ada", "alimentacao"),
    Habit(16, "NET-SUB.FUNDOS TESTE", -15000, 0, "ada", "investimentos"),
    Habit(19, "COMPRA LOJA INFORMATICA", -4590, 3100, "ada", "informatica", every=3),
    Habit(27, "TRF SEPA DE EMPRESA TESTE", 214000, 0, "ada", "receitas"),
)
CARD = (
    Habit(5, "RESTAURANTE DO RIO", -3860, 1700, "joint", "entretenimento"),
    Habit(9, "CINEMA TESTE", -1580, 300, "joint", "entretenimento"),
    Habit(12, "COMBOIOS TESTE", -2370, 900, "joint", "transportes"),
    Habit(17, "HOTEL MIRADOURO", -14200, 5200, "joint", "entretenimento", every=4, tag="Férias"),
    Habit(22, "LOJA DE ROUPA TESTE", -4980, 2300, "joint", "varias"),
)
# Merchants that only the last month holds, so the inbox has lines without a history.
NEW = (
    Habit(17, "COMPRA OFICINA DO PORTO", -18450, 0, "joint", "carro"),
    Habit(23, "COMPRA JARDIM BOTANICO", -1200, 0, "joint", "entretenimento"),
)
DEBIT = "DD CARTAO TESTE"
