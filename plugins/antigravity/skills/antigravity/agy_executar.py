r"""
Ponte Claude Code -> Antigravity CLI (agy), para qualquer projeto.

Envia uma tarefa ao agente do Antigravity em modo headless, na pasta do
projeto, e imprime um resumo do resultado em JSON.

Permissões (o agy nega em silêncio qualquer comando não liberado):
  - usa <pasta>/.agent/agy-settings.json se o projeto tiver um;
  - senão, agy-settings-padrao.json (ao lado deste script): nenhum comando
    liberado, só leitura/escrita de arquivos dentro da pasta;
  - --permitir REGEX acrescenta uma regra command(regex:REGEX) só para esta
    chamada (a regex precisa casar com a linha de comando inteira).

Economia de contexto: a resposta impressa é cortada em --max-resposta
caracteres; o texto completo fica em ~/.claude/antigravity/respostas/.
Cada chamada é registrada em ~/.claude/antigravity/uso.jsonl; --uso
mostra o resumo do registro.

Uso:
    python agy_executar.py "tarefa" [--pasta DIR] [--permitir REGEX ...]
                           [--timeout 15m] [--modelo SLUG] [--continuar]
                           [--max-resposta 3000]
    python agy_executar.py --uso [--dias 7]

Código de saída: 0 só quando o agy termina com status SUCCESS e nenhuma
ação foi negada por falta de permissão; 1 nos demais casos.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

AQUI = Path(__file__).resolve().parent
SETTINGS_PADRAO = AQUI / "agy-settings-padrao.json"
DADOS = Path.home() / ".claude" / "antigravity"
REGISTRO = DADOS / "uso.jsonl"
RESPOSTAS = DADOS / "respostas"


def _localizar_agy():
    candidatos = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",  # Windows
        Path.home() / ".local" / "bin" / "agy",                                  # Linux/macOS
    ]
    return shutil.which("agy") or next((str(c) for c in candidatos if c.is_file()), None)


def _carregar_settings(pasta, regras_extras):
    arquivo = pasta / ".agent" / "agy-settings.json"
    origem = arquivo if arquivo.is_file() else SETTINGS_PADRAO
    settings = json.loads(origem.read_text(encoding="utf-8"))
    if regras_extras:
        permissoes = settings.setdefault("permissions", {})
        permissoes.setdefault("allow", []).extend(f"command(regex:{r})" for r in regras_extras)
    return settings, origem


def _registrar(entrada):
    DADOS.mkdir(parents=True, exist_ok=True)
    with REGISTRO.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entrada, ensure_ascii=False) + "\n")


def _resumo_uso(dias):
    limite = datetime.now() - timedelta(days=dias)
    chamadas = []
    if REGISTRO.is_file():
        for linha in REGISTRO.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if datetime.fromisoformat(item["quando"]) >= limite:
                chamadas.append(item)
    por_projeto = {}
    for c in chamadas:
        p = por_projeto.setdefault(Path(c["pasta"]).name, {"chamadas": 0, "tokens_gemini": 0})
        p["chamadas"] += 1
        p["tokens_gemini"] += c.get("tokens") or 0
    print(json.dumps({
        "periodo_dias": dias,
        "chamadas": len(chamadas),
        "sucesso": sum(1 for c in chamadas if c.get("ok")),
        "tokens_gemini": sum(c.get("tokens") or 0 for c in chamadas),
        "minutos": round(sum(c.get("duracao_s") or 0 for c in chamadas) / 60, 1),
        "por_projeto": por_projeto,
    }, ensure_ascii=False, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tarefa", nargs="?", help="instrução enviada ao agente do Antigravity")
    parser.add_argument("--uso", action="store_true", help="mostra o resumo de uso registrado e sai")
    parser.add_argument("--dias", type=int, default=7, help="período do resumo de --uso (padrão: 7)")
    parser.add_argument("--max-resposta", type=int, default=3000,
                        help="corta a resposta impressa neste número de caracteres (padrão: 3000)")
    parser.add_argument("--pasta", default=os.getcwd(), help="raiz do projeto (padrão: pasta atual)")
    parser.add_argument("--permitir", action="append", default=[], metavar="REGEX",
                        help="libera comandos que casem com REGEX só nesta chamada (repetível)")
    parser.add_argument("--timeout", default="15m", help="limite de tempo (ex.: 10m); 0 espera sem limite")
    parser.add_argument("--modelo", help="slug do modelo (veja: agy models)")
    parser.add_argument("--continuar", action="store_true", help="continua a conversa mais recente")
    args = parser.parse_args()

    # No Windows a saída redirecionada usa cp1252 e quebra em caracteres como "→".
    sys.stdout.reconfigure(encoding="utf-8")

    if args.uso:
        return _resumo_uso(args.dias)
    if not args.tarefa:
        parser.error("informe a tarefa (ou use --uso)")

    agy = _localizar_agy()
    if not agy:
        print(json.dumps({"ok": False, "erro": "agy não encontrado; instale o Antigravity CLI "
                          "(https://antigravity.google/docs/install/)"}, ensure_ascii=False))
        return 1

    pasta = Path(args.pasta).resolve()
    settings, origem = _carregar_settings(pasta, args.permitir)

    # Arquivo temporário evita problemas de aspas/barras ao passar JSON na linha de comando.
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tmp:
        json.dump(settings, tmp)
    try:
        comando = [agy, "-p", args.tarefa, "--output-format", "json",
                   "--print-timeout", args.timeout, "--settings", tmp.name]
        if args.modelo:
            comando += ["--model", args.modelo]
        if args.continuar:
            comando.append("--continue")
        proc = subprocess.run(comando, cwd=pasta, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    finally:
        os.unlink(tmp.name)

    try:
        resultado = json.loads(proc.stdout)
    except json.JSONDecodeError:
        resultado = {"status": "INVALID", "response": proc.stdout.strip()}

    # No modo headless, comandos sem permissão são negados em silêncio (status
    # continua SUCCESS); o sinal vem em denied_actions e num aviso no stderr.
    negados = [a.get("display_name") or a.get("action") for a in resultado.get("denied_actions") or []]
    if not negados:
        negados = [linha.strip() for linha in proc.stderr.splitlines()
                   if re.search(r"auto-denied|permission check failed", linha, re.IGNORECASE)]

    ok = proc.returncode == 0 and resultado.get("status") == "SUCCESS" and not negados
    tokens = (resultado.get("usage") or {}).get("total_tokens")

    # A resposta completa vai para arquivo; só um trecho volta para o contexto do Claude.
    resposta = resultado.get("response") or ""
    arquivo_resposta = None
    if len(resposta) > args.max_resposta:
        RESPOSTAS.mkdir(parents=True, exist_ok=True)
        nome = resultado.get("conversation_id") or datetime.now().strftime("%Y%m%d-%H%M%S")
        arquivo_resposta = RESPOSTAS / f"{nome}.md"
        arquivo_resposta.write_text(resposta, encoding="utf-8")
        resposta = resposta[:args.max_resposta] + f"\n[... cortado; {len(resultado['response'])} caracteres no total]"

    _registrar({
        "quando": datetime.now().isoformat(timespec="seconds"),
        "pasta": str(pasta),
        "ok": ok,
        "status": resultado.get("status"),
        "tokens": tokens,
        "duracao_s": resultado.get("duration_seconds"),
        "negados": len(negados),
        "tarefa": args.tarefa[:200],
    })

    resumo = {
        "ok": ok,
        "status": resultado.get("status"),
        "codigo_saida": proc.returncode,
        "resposta": resposta,
        "resposta_completa": str(arquivo_resposta) if arquivo_resposta else None,
        "erro": resultado.get("error"),
        "permissoes_negadas": negados,
        "pasta": str(pasta),
        "permissoes_usadas": str(origem) + (f" + {len(args.permitir)} regra(s) --permitir" if args.permitir else ""),
        "conversation_id": resultado.get("conversation_id"),
        "duracao_s": resultado.get("duration_seconds"),
        "tokens": tokens,
    }
    if not ok and proc.stderr.strip():
        resumo["stderr"] = proc.stderr.strip()[-2000:]
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
