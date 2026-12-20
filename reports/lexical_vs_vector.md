# Lexical vs vector (F2-07)

Relevant chunks in the top-5 (text matches the query's `must_contain` regex).

| kind | query | lexical any | lexical all | vector | winner (any vs vector) |
|---|---|---|---|---|---|
| acronym | JCP | 5/5 | 5/5 | 5/5 | tie |
| acronym | CBIOs | 5/5 | 5/5 | 5/5 | tie |
| acronym | ESG | 5/5 | 5/5 | 3/5 | lexical |
| proper name | Novonor | 5/5 | 5/5 | 0/5 | lexical |
| proper name | Jalles Machado | 5/5 | 5/5 | 5/5 | tie |
| regulation number | Resolução CVM 44 | 0/5 | 5/5 | 5/5 | vector |
| regulation number | Lei 6.404 | 5/5 | 5/5 | 2/5 | lexical |
| synonym | pagamento de proventos aos acionistas | 5/5 | 5/5 | 5/5 | tie |
| synonym | o diretor pediu demissão | 1/5 | 0/5 | 4/5 | vector |
| paraphrase | a empresa vai devolver dinheiro aos acionistas comprando as próprias ações | 0/5 | 0/5 | 5/5 | vector |

Lexical wins 3, vector wins 3, ties 4.
Relevant chunks summed over the queries (max 50): lexical any 36, lexical all 40, vector 39.

## Top-2 of each (first characters around the match)

**JCP**
- lexical: por ação2,3 JCP trimestral 31.05.2023 03.07.2023 R$ 2
- lexical: re o capital (JCP) No trimestre, o Conselho de Administração aprovou o pagamento de
- vector: Dividendos/JCP por Ação – ON (Após IR) - R$ (1)
- vector: or ação2,3 JCP 25.07.2023 08.03.2024 R$ 499,6

**CBIOs**
- lexical: ais favoráveis ao longo da entressafra CBIO Volume (mil CBIO) e Preço Médio (R$/CBIO)
- lexical: CBIO Volume (mil CBIO) e Preço Médio (R$/CBIO) - Comparativo 2024/25 e 130,00
- vector: sured in kilograms of TRS per hectare. CBIO: Decarbonization Credit (CBIO), biofuel producers, once certified
- vector: sured in kilograms of ATR per hectare. CBIO: Decarbonization Credit (CBIO). Certified biofuel producers are e

**ESG**
- lexical: últimos 120 dias. ESTRATÉGIA ESG
- lexical: hamento de 29.02.2024. ESTRATÉGIA ESG
- vector: Ratings de ESG: melhores resultados reconhecendo o progresso sólido MSCI
- vector: Ratings de ESG: melhores resultados reconhecendo o progresso sólido MSCI

**Novonor**
- lexical: forma que foi notificada pela Novonor S.A. – Em Recuperação Judicial (“Novonor”) e a NSP Investiment
- lexical: a das ações da NSP Inv., subsidiária da Novonor S.A. (“Novonor”) que detém o controle da Braskem S.A., por Nel
- vector: NPS NPS Prime | 1T26 x 1T25
- vector: Individuals NPL and Coverage Ratio (%) Loan Port

**Jalles Machado**
- lexical: 7.868,5 7.350,1 -10,1% Jalles Machado 2.671,3
- lexical: 29,1 2.842,5 10,1% Jalles Machado 1.152,3
- vector: Jalles Machado S.A. Co
- vector: Jalles Machado S.A. .

**Resolução CVM 44**
- lexical: Glossário de Regulamentos • Circular BACEN 3.644, de 04 de março de 2013 • Circular BACEN 3.646, de
- lexical: Glossário de Regulamentos • Circular BACEN 3.644, de 04 de março de 2013 • Circular BACEN 3.646, de
- vector: ssunto de Fato Relevante, nos termos da Resolução CVM nº 44/21. 3. Tal manifestação deverá incluir cópia des
- vector: . Destacamos também que o artigo 8º da Resolução CVM nº 44/21 dispõe que cumpre aos acionistas controladores,

**Lei 6.404**
- lexical: ias, nos termos do artigo 195 da Lei nº 6.404/76; c) uma parcela, por proposta dos órgãos da administraçã
- lexical: ias, nos termos do artigo 195 da Lei nº 6.404/76; c) uma parcela, por proposta dos órgãos da administraçã
- vector: Art. 109 - Os dispostos no item “d” do artigo 6º deste
- vector: (v) Ativos e Passivos fiscais diferidos A expectativa de realização dos ativos fiscais diferidos (Nota 22.f) f

**pagamento de proventos aos acionistas**
- lexical: declaração dos Proventos Adicionais é faculdade da Copel e não deverá, em nenhuma hipótese, ser considerada co
- lexical: u à Assembleia Geral, a distribuição de Proventos Adicionais, a efetiva declaração dos Proventos Adicionais é
- vector: Sendo assim, serão pagos os seguintes proventos aos acionistas:
- vector: Dividendos e Juros sobre Capital Próprio A partir de 13 de agosto, realizamos o pagamento aos acionistas dos p

**o diretor pediu demissão**
- lexical: Art. 8º - DIRETORIA – A Diretoria será composta de 3 (três) a 10 (dez) membros, eleitos pelo Conselho de Admin
- lexical: Art. 8º - DIRETORIA – A Diretoria será composta de 3 (três) a 10 (dez) membros, eleitos pelo Conselho de Admin
- vector: os que a fundamentam. A formalização da demissão ocorrerá na próxima reunião do Conselho de Administração. As
- vector: Additionally, the statutory position held by Mr. Eduardo will cease to exist and the operations will now repor

**a empresa vai devolver dinheiro aos acionistas comprando as próprias ações**
- lexical: Os modelos de pagamentos baseados em ações estão alinhados aos interesses do Emissor e dos administradores, um
- lexical: A fim de limitar a diluição máxima a que os acionistas poderão estar sujeitos: a soma das (i) ações a serem ut
- vector: Novo programa de recompra de ações
- vector: 0 de seu Estatuto Social, o Programa de Recompra de Ações, visando à aquisição de até 75.000.000 (setenta e ci
