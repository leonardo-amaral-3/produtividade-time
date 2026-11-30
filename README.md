# Produtividade do time: os números da semana

`coletar.py` lê o GitHub da `ICSF-Solutions` (PRs, commits e o board, Project 19) e grava um
`dados.json` com as séries semanais que a página do painel lê. Só lê: não mexe em card, board nem PR.

## O que tem aqui

- `coletar.py`: lê o GitHub e grava `dados.json`.
- `partes.mjs`: a parte do Peso de cada pessoa em cada PR, com o motor do Peso.
- `exportar.py`: quebra o `dados.json` nos arquivos que a página lê.
- `regras.json`: as regras da ICSF para o Peso (o que é tela, api, regra de negócio, área sensível).
  Calibradas em 13/11/2026 com 15 cards sorteados.
- `pagina/index.html`: a página do relatório.

O **cálculo do Peso** (a régua de 1 a 8, o previsto, o entregue e a divisão por pessoa) é genérico e
fica no claude-brain: <https://github.com/leonardo-amaral-3/claude-brain/tree/dev/peso>. Este repo
só tem o que é da ICSF: as regras e o relatório.

## Como rodar de novo

```sh
git clone -b dev https://github.com/leonardo-amaral-3/claude-brain motor-src
ln -s motor-src motor          # ou: export PESO_DIR=/caminho/do/claude-brain/peso
python3 -I coletar.py --desde 2026-05-04 --saida dados.json
python3 -I exportar.py dados.json saida
```

Leva de 3 a 6 minutos, quase todo o tempo é o cálculo do peso. Precisa do `gh` logado e do `node`.
Opções: `--ate AAAA-MM-DD` fecha a conta numa data (sem ela, vai até a segunda-feira desta semana);
`--sem-peso` pula o peso (fica em segundos); `--cache PASTA` guarda as respostas do GitHub para
rodar de novo sem buscar tudo outra vez (apague a pasta para buscar dado novo).

## O que cada número quer dizer

A semana vai de segunda a domingo, no horário de Brasília. **Virada** é 07/09/2026, quando
entraram o board novo, o brain e a esteira; "antes" é de 04/05 a 30/08 e "depois" é da virada até
a última semana inteira. A semana de 31/08 fica fora das duas contas, por ser a da troca.

- **Entrega**: uma mudança revisada que chegou ao cliente. Conta na semana em que entrou em
  produção, não na semana em que foi feita. Uma mudança pronta e ainda não publicada não conta.
- **Entregas por semana** e **por pessoa**: quantas mudanças chegaram ao cliente naquela semana.
  "Por dev ativo" divide só entre quem fez pelo menos 5 entregas no período.
- **Fila**: mudanças prontas e aprovadas que ainda esperam publicação, contadas na segunda-feira de
  manhã. Fila alta quer dizer trabalho feito que o cliente ainda não recebeu.
- **Prazo**: dias, na mediana, entre abrir a mudança e ela chegar ao cliente. Metade das mudanças
  chega em menos tempo que isso.
- **Correções urgentes a cada 100 entregas** (`hotfix`): quantas vezes foi preciso consertar algo
  direto em produção, fora do caminho normal, para cada 100 entregas. Quanto menor, melhor.
- **Bugs**: para os bugs do board, quantos dias até o conserto chegar ao
  cliente, na mediana, separado por gravidade (S1 é o mais grave).
- **IA**: em quantos por cento das alterações gravadas no código o Claude aparece como coautor.
- **Peso**: o tamanho do trabalho entregue, numa régua de 1 (trocar um texto de tela) a 8 (fase de
  épico com migração de dados). Só existe a partir da virada. Na página, a semana do peso é a da
  data em que a mudança foi aprovada (segunda-feira no horário de Greenwich), e não a da produção.
- **Distribuição do peso**: quantos cards do board têm cada peso (1, 2, 3, 5 ou 8) e quantos ainda
  estão sem peso.

## O que fica de fora ou pode mudar

- Robôs (publicação automática de pacotes) não contam como entrega.
- Os dados gerados (`dados.json`, `saida/`) não ficam no repo: têm números por pessoa.
- Uma semana já fechada só muda se alguém editar uma PR antiga (base, título ou branch) ou se um
  card mudar no board. Publicar depois não muda as entregas das semanas passadas: só muda a fila.
- O número de bugs e a porcentagem de IA podem andar um pouco ao rodar de novo, porque cards entram
  e saem do board e o histórico de commits é lido do GitHub na hora.

## Página "Produtividade do time"

https://claude.ai/artifact/RDUtip1JcY6yPspZWgBBYg (dashboard; os números vêm de seis arquivos anexos).

A página mostra cada número por **semana** e por **mês**. O mês junta as semanas cuja segunda-feira
(horário de Brasília) cai nele: a semana de 29/09 a 05/10, por exemplo, é de setembro inteira. Assim
todo número do mês é a soma (entregas, hotfix, commits, peso) ou a mediana (prazo, bugs) das linhas
das semanas dele, e a fila do mês é a da última segunda-feira dele.

Arquivos que o `exportar.py` grava em `saida/`, cada um `{"rows": [...], "meta": [...]}`:

- `semanas.json`: uma linha por semana (entregas, fila, hotfix, releases, peso, iaPct, commits e
  commitsClaude, que somados no mês dão a % de IA do mês).
- `pessoas.json`: entregas e peso por pessoa e semana.
- `entregas.json`: uma linha por entrega, com a semana em que chegou ao cliente e os dias desde a PR
  aberta. A mediana do prazo usa só as linhas com `noPrazo` verdadeiro.
- `bugs.json`: uma linha por bug do board cujo conserto chegou ao cliente, com a gravidade, a semana
  e os dias desde o card aberto (de qualquer data, não só depois da virada).
- `cards.json`: uma linha por card com Peso no board, com o peso previsto e o entregue, a semana da
  última PR ligada a ele, a data e a semana em que foi fechado como concluído e quem fez PR nele.
  A página conta **cards fechados**, não PRs: um card vale 1 não importa em quantas PRs saiu.
- `partes.json`: cada PR que deu peso a uma pessoa (e cada desconto por bug), com o card, o peso do
  card e a conta da divisão ("3 de 7"); somadas por pessoa e semana, dão o peso de `pessoas.json`.

Para atualizar, peça ao Claude "atualiza o resumo de produtividade". Ele faz:

1. `python3 -I coletar.py --desde 2026-05-04 --saida dados.json`
2. `python3 -I exportar.py dados.json saida`
3. Sobe os seis arquivos na página (upload de asset) e troca o `url` e o `updated` de cada dataset.

A página em si (`pagina/index.html`) só muda se você pedir outro gráfico ou texto.
