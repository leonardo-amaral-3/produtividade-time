#!/usr/bin/env node
// Lançamentos de peso por PR, com a base da divisão, para o partes.json do resumo de produtividade.
// Só lê: chama o `apurar` do motor do peso (o mesmo que o `peso.mjs relatorio` usa) e NUNCA grava no
// Project (não passa por `gravarNoProject`). Repete a regra de `lancamentosDe` do peso.mjs: PR mergeada
// antes de `--desde` não lança; o desconto de bug cai na semana da PR do conserto.
//
// Uso: node partes.mjs --regras <arq> --org <dono> --project <n> --desde <AAAA-MM-DD> [--ate <AAAA-MM-DD>]
// Saída (stdout): JSON {desde, ate, linhas:[{login, semana, tipo, owner, repo, pr, mergedAt, card, avulso,
//                  pesoCard, pesoPrevisto, pesoEntregue, parte, k, total}]}
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { resolve, dirname } from "node:path";
// O motor do Peso vem do claude-brain (pasta peso/). PESO_DIR aponta para ela; o padrão é motor/peso ao lado deste script.
const PESO_DIR = resolve(process.env.PESO_DIR ?? resolve(dirname(new URL(import.meta.url).pathname), "motor/peso"));
const { apurar, lerArgumentos } = await import(pathToFileURL(resolve(PESO_DIR, "peso.mjs")).href);
const { carregarRegras, dimensoes, somaDe } = await import(pathToFileURL(resolve(PESO_DIR, "regua.mjs")).href);
const gh = await import(pathToFileURL(resolve(PESO_DIR, "github.mjs")).href);

const o = lerArgumentos(["relatorio", ...process.argv.slice(2)]);
gh.definirDetalhe(process.env.PARTES_DETALHE === "1");
gh.definirParalelo(o.paralelo);
const regras = carregarRegras(readFileSync(o.regras, "utf8"));
const ap = await apurar(o, regras);

const linhas = [];
for (const card of ap.cards) {
  // mesma ordem de card.prs que o dividirCredito usou
  const ks = card.prs.map((pr) => somaDe(dimensoes(pr.arquivos, regras)) + 1);
  const total = ks.reduce((a, b) => a + b, 0);
  const comum = { card: card.chave, avulso: Boolean(card.avulso), pesoCard: card.peso, pesoPrevisto: card.previsto, pesoEntregue: card.entregue };
  card.partes.forEach((p, i) => {
    if (p.pr.mergedAt.slice(0, 10) < o.desde) return;
    const pr = { owner: p.pr.owner, repo: p.pr.repo, pr: p.pr.number, mergedAt: p.pr.mergedAt };
    linhas.push({ login: p.autor, semana: p.semana, tipo: "pr", ...pr, ...comum, parte: p.parteDoAutor ?? p.parte, k: ks[i], total });
    for (const d of p.descontos ?? []) {
      linhas.push({ login: d.autor, semana: p.semana, tipo: "desconto", ...pr, ...comum, parte: d.valor, k: null, total: null });
    }
  });
}
await gh.drenar();
process.stdout.write(JSON.stringify({ desde: o.desde, ate: o.ate, linhas }) + "\n", () => process.exit(0));
