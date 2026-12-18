# Audit reports: cleaning and sections

Fonte: CVM (ODbL), DFP 2025, file `parecer`.

## What is indexed (RN-21)

| Kind | Reports |
|---|---:|
| audit_committee | 278 |
| auditor_report | 674 |
| fiscal_council | 231 |

`TP_RELAT_AUD` (filterable metadata, auditor's report only):

| Opinion | Reports |
|---|---:|
| adverse | 2 |
| disclaimer | 9 |
| qualified | 20 |
| unqualified | 643 |

## Glued words: approaches compared

1,183 reports. Residual = glue that a second pass would still split, over all reports.

| Approach | Boundary glue left | Lower-case glue left |
|---|---:|---:|
| none (raw) | 26,712 | 1,558 |
| A: regex | 462 | 1,570 |
| B: vocabulary | 26,712 | 0 |
| A + B (chosen) | 462 | 0 |

### Precision on 30 hand-judged changes per approach

| Approach | correct | incomplete | wrong |
|---|---:|---:|---:|
| regex | 29 | 1 | 0 |
| vocabulary | 28 | 0 | 2 |

Wrong splits changed by a later rule (the sample was judged before it):

- `provisiona`: judged `provision a`, now `provisiona`

## Sections of the auditor's report

Reports with at least 3 named sections: **654 of 674 (97.0%)**.

| Named sections | Reports |
|---:|---:|
| 0 | 9 |
| 2 | 11 |
| 3 | 33 |
| 4 | 69 |
| 5 | 194 |
| 6 | 291 |
| 7 | 60 |
| 8 | 7 |

### The 20 reports below the threshold (window fallback used)

| CNPJ | opinion | sections found | chars | starts with |
|---|---|---:|---:|---|
| 00.000.000/0001-91 | unqualified | 0 | 47,157 | KPMG Auditores Independentes Ltda.SAI/SO, Área 6580 - Bloco 02, 3º and |
| 00.336.701/0001-04 | unqualified | 2 | 13,813 | RELATÓRIO DOS AUDITORES INDEPENDENTES SOBRE AS DEMONSTRAÇÕES CONTÁBEIS |
| 07.820.907/0001-46 | unqualified | 0 | 727 | Declaração dos Diretores sobre as Demonstrações financeiras da Companh |
| 08.213.823/0001-07 | unqualified | 2 | 11,520 | Relatório dos auditores independentes sobre as demonstrações financeir |
| 08.560.444/0001-93 | qualified | 2 | 21,683 | AosAcionistas, Conselheiros e Administradores daCompanhia CELG de Part |
| 08.773.135/0001-00 | disclaimer | 2 | 23,715 | Aos Administradores e Acionistas da2W Ecobank S.A. - Em recuperação ju |
| 09.112.685/0001-32 | disclaimer | 2 | 16,131 | Relatório do Auditor Independente sobre as demonstrações financeiras i |
| 14.776.142/0001-50 | unqualified | 2 | 1,756 | OpiniãoExaminamos as demonstrações financeiras da Westwing Comércio Va |
| 15.385.166/0001-40 | unqualified | 0 | 32,517 | Relatório dos auditores independentes sobre as demonstrações financeir |
| 16.233.389/0001-55 | disclaimer | 2 | 5,516 | KPMG Auditores Independentes Ltda.Rua do Passeio, 38 - Setor 2 - 17º a |
| 33.050.071/0001-58 | unqualified | 2 | 16,035 | Relatório do auditor independente sobre as demonstrações financeirasAo |
| 40.593.395/0001-06 | qualified | 0 | 1,760 | Conforme notas explicativas nº 1 e 18 às demonstrações financeiras fin |
| 42.233.757/0001-75 | unqualified | 0 | 3,272 | ÀAlvarez & Marsal Investimentos I S.A. Rua da Quitanda, 86 - 4° andar  |
| 43.335.774/0001-86 | disclaimer | 2 | 3,905 | Aos Administradores e Acionistas daTravessia Securitizadora de Crédito |
| 52.017.473/0001-03 | unqualified | 0 | 15,915 | Relatório do auditor independente sobre as demonstrações financeiras i |
| 61.080.313/0001-91 | disclaimer | 0 | 409 | DECLARAÇÃO DOS DIRETORESDemonstrações FinanceirasA Administração da Co |
| 61.082.004/0001-50 | qualified | 2 | 16,401 | AosAcionistas e administradoresMANUFATURA DE BRINQUEDOS ESTRELA S.AREL |
| 82.982.075/0001-80 | unqualified | 0 | 12,618 | AosAdministradores e Acionistas deTÊXTIL RENAUXVIEW S/A.Brusque - SC - |
| 86.375.425/0001-09 | unqualified | 2 | 16,554 | RELATÓRIO DOS AUDITORES INDEPENDENTES SOBRE AS DEMONSTRAÇÕES CONTÁBEIS |
| 95.426.862/0001-97 | unqualified | 0 | 11,630 | Relatório dos auditores independentes sobre as demonstrações contábeis |
