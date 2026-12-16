# ⛄ Bola de Neve — simulador de renda fixa

Executável em Python (só biblioteca padrão) que:

- baixa todo dia, ao abrir, os títulos do **Tesouro Direto** (site oficial; se falhar, o CSV do Tesouro Transparente), as **debêntures** precificadas pela ANBIMA e Selic/CDI/IPCA do **Banco Central**;
- deixa você **cadastrar LCI/LCA** (não existe cotação pública delas);
- **simula** um valor num título até uma data (bruto, IR, IOF, líquido), com a opção de **repetir o mesmo aporte todo mês por X meses**;
- com o check **"Já tenho esse investimento"**, salva a aplicação na carteira a partir da data informada;
- sem o check, você pode **somar a simulação como novo investimento** na bola de neve;
- na aba **Minha bola de neve**: quanto você tem hoje, quanto a carteira e os novos investimentos valem numa data, gráfico de crescimento e o botão **"Informar valor do app"** para usar o saldo que aparece na corretora como ponto de partida.

## Gerar o .exe

- **No seu PC:** dê dois cliques em `build.bat` → sai `dist\BolaDeNeve.exe`.
- **No GitHub:** suba a pasta num repositório e crie uma tag (`git tag v1.0 && git push --tags`). O workflow em `.github/workflows/build.yml` gera o .exe e anexa na Release. Também dá para rodar manualmente em *Actions → build-exe → Run workflow*.

Para rodar sem compilar: `python bola_de_neve.py`.

## Onde ficam os dados

`%APPDATA%\BolaDeNeve\` — `carteira.json` (suas aplicações, simulações, LCI/LCA e premissas) e `mercado.json` (cache das cotações do dia).

## Premissas do cálculo

- Dias úteis com feriados nacionais (base 252).
- Pós-fixados projetados com Selic, CDI e IPCA constantes até a data final (editáveis em **⚙ Premissas**). O IPCA padrão é o acumulado em 12 meses.
- IR regressivo (22,5% → 15%) e IOF nos primeiros 30 dias; LCI/LCA isentas. Debêntures incentivadas: marque **Isento de IR**.
- Taxa de custódia da B3 no Tesouro aplicada pro rata (padrão 0,20% a.a., editável; ponha 0 se não paga).
- Títulos com juros semestrais (NTN-F, NTN-B) são tratados como se os cupons fossem reinvestidos na mesma taxa.
- Depois do vencimento o valor fica parado (o app não reaplica sozinho).
- É uma estimativa, não substitui o extrato da corretora.
