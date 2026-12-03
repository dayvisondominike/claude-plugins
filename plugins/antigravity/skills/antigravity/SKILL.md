---
name: antigravity
description: Delegar trabalho ao agente do Google Antigravity (CLI agy, modo headless) para economizar o limite de uso do Claude - executar scripts, testes e pipelines, ler logs e arquivos grandes, varrer o código, gerar rascunhos. Use quando o usuário pedir algo "no Antigravity"/"com o agy", e por conta própria quando a política de economia abaixo indicar delegar.
---

# Delegar ao Antigravity (agy)

O Claude Code orquestra; o agente do Antigravity executa. A chamada passa sempre pela ponte `agy_executar.py`, que fica na pasta desta skill (o diretório base informado quando a skill é carregada). Ela roda o `agy` na pasta do projeto com permissões restritas e devolve um resumo em JSON.

```
python <pasta desta skill>/agy_executar.py "<tarefa>" [--pasta DIR] [--permitir REGEX ...] [--timeout 15m] [--modelo SLUG] [--continuar]
```

- Use `python3` onde `python` não existir (Linux/macOS). A ponte só usa a biblioteca padrão.
- `--pasta` é a raiz do projeto; o padrão é a pasta atual.
- Rode em segundo plano (`run_in_background`) quando a tarefa puder passar de ~2 minutos.

## Quando delegar (política de economia)

O objetivo é gastar menos do limite de uso do Claude: o Antigravity faz o trabalho pesado em tokens; o Claude decide, escreve a instrução curta e confere o resultado. Delegar custa ~1–3 mil tokens do Claude (instrução + resumo de volta); só vale quando fazer aqui custaria bem mais.

1. Consulte o consumo com a ferramenta `get_usage` (limites do plano) no início de um trabalho grande e a cada ~1 hora de sessão. Use a maior porcentagem entre a janela de 5 horas e a semanal.
2. Escolha o modo:

| Consumo | Modo | O que vai para o Antigravity |
| --- | --- | --- |
| abaixo de 50% | Normal | Só o que é pesado e mecânico: execuções longas (pipeline, testes, build), leitura de logs/saídas grandes, varreduras amplas no código. |
| 50% a 80% | Econômico | Também: exploração e leitura de muitos arquivos para entender o código, rascunhos de código repetitivo (testes, boilerplate, scripts), correções simples de lint/tipos, conferência de resultados. |
| acima de 80% | Crítico | Quase toda execução e escrita de código. O Claude fica com: decidir o que fazer, instruir, revisar o diff (`git diff --stat` e só os trechos que importam) e falar com o usuário. |

3. Nunca delegue: decisões de design ou de negócio; o que depende de muito contexto desta conversa (explicar custaria mais que fazer); tarefas pequenas (poucas chamadas de ferramenta); nada que envolva segredos, credenciais, `.env`, deploy, push ou ações irreversíveis.
4. Ao trocar de modo, avise o usuário em uma linha (ex.: "Limite semanal em 82%: passo a delegar a execução ao Antigravity").
5. O usuário pode fixar um modo ("modo econômico", "não use o Antigravity"); o pedido dele vale sobre a tabela.

Para conferir quanto já foi delegado: `python <pasta desta skill>/agy_executar.py --uso [--dias 7]`.

## Economizando na volta

- A ponte corta a resposta em `--max-resposta` caracteres (padrão 3000) e salva o texto completo em `resposta_completa`. Leia esse arquivo só se o trecho não bastar, e só a parte necessária.
- Peça na tarefa o formato de volta que você precisa: "responda em até 10 linhas", "liste só os arquivos alterados", "em caso de erro, só o traceback". Isso economiza mais do que qualquer corte.
- Para tarefas que alteram arquivos, peça que o agente não faça commit; confira com `git diff --stat` antes de ler o diff completo.

## Antes da primeira chamada no ambiente

Se a ponte responder `agy não encontrado`, o CLI não está instalado neste ambiente. Peça autorização ao usuário antes de instalar (o instalador baixa e executa um script):

- Windows: `irm https://antigravity.google/cli/install.ps1 | iex`
- Linux/macOS: `curl -fsSL https://antigravity.google/cli/install.sh | bash`

Autenticação:
- Máquina com navegador: o usuário roda `agy` uma vez no terminal e faz login com a conta Google (você não faz o login).
- Ambiente sem navegador (nuvem, SSH, CI): precisa da variável `GEMINI_API_KEY` definida no ambiente **e** de `{"modelProvider": "gemini"}` em `~/.gemini/antigravity-cli/settings.json`. Se a chave não estiver no ambiente, diga ao usuário onde configurá-la; nunca peça que ele cole a chave no chat.

## Permissões

O `agy` em modo headless **nega em silêncio** qualquer comando não liberado (o status continua `SUCCESS`). A ponte resolve as regras assim:

1. Se o projeto tem `.agent/agy-settings.json`, usa esse arquivo.
2. Senão, usa `agy-settings-padrao.json` (ao lado da ponte): nenhum comando liberado, só leitura e escrita de arquivos dentro da pasta; `git push/commit/reset...`, remoções em massa e escrita no `.env` negados.
3. `--permitir REGEX` libera um comando só para aquela chamada.

Regras de regex: precisam casar com a linha de comando **inteira** (termine com `( .*)?` para aceitar argumentos). Exemplos para `--permitir`:
- `\.venv[\\/]Scripts[\\/]python(\.exe)?( .*)?` - Python de um venv no Windows
- `(\.venv/bin/)?python3?( .*)?` - Python no Linux/macOS
- `npm (test|run build)( .*)?`

Libere só o que a tarefa precisa. Liberar o interpretador (python, node) equivale a permitir qualquer código; diga isso ao usuário quando for o caso. Nunca use `--dangerously-skip-permissions`. Para um projeto usado com frequência, sugira criar o `.agent/agy-settings.json` dele em vez de repetir `--permitir`.

## Escrevendo a tarefa

O agente do Antigravity não vê esta conversa. A tarefa precisa ser autocontida: diga o comando exato, o que observar e o que relatar. Ele lê o `AGENTS.md` do projeto, se existir. Exemplo:

> Rode `.venv\Scripts\python.exe App.py` na raiz do projeto. Relate quais etapas concluíram, o nome do arquivo gerado e, se houver erro, o traceback completo. Não altere nenhum arquivo.

## Lendo o resultado

- `ok: true` só quando o status é `SUCCESS` e nada foi negado.
- `permissoes_negadas` não vazio: o comando não rodou. Não trate como sucesso; mostre ao usuário o que foi negado e pergunte se deve liberar.
- A `resposta` é o relato do outro agente, não prova: confira arquivos gerados ou saídas antes de afirmar ao usuário que deu certo.
- Para seguir a mesma conversa, use `--continuar`.
- `authentication required` no stderr: falta login ou `GEMINI_API_KEY` (veja acima).
