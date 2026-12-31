#!/usr/bin/env python3
"""Collaudo di FreeToken con eventi simulati. Uso: python3 tests/test_freetoken.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent / "plugins" / "freetoken" / "scripts"
TMP = Path(tempfile.mkdtemp())
ENV = {c: v for c, v in os.environ.items()
       if c not in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_REMOTE", "FREETOKEN_MAI_BLOCCARE")}
ENV["FREETOKEN_HOME"] = str(TMP / "dati")
ok = fail = 0


def gira(script, dati, *args):
    r = subprocess.run([sys.executable, str(RADICE / script), *args], input=json.dumps(dati),
                       capture_output=True, text=True, env=ENV, timeout=20)
    if r.returncode != 0:
        print(r.stderr)
    return r.stdout.strip()


def verifica(nome, cond, dettaglio=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ✓ {nome}")
    else:
        fail += 1
        print(f"  ✗ {nome}  {dettaglio}")


base = {"session_id": "prova1", "cwd": str(TMP), "transcript_path": str(TMP / "t.jsonl")}

print("Incolla enorme")
log = "\n".join(f"2026-11-21 10:00:{i%60:02d} ERROR qualcosa è andato storto riga {i}" for i in range(800))
out = gira("freetoken.py", {**base, "hook_event_name": "UserPromptSubmit", "prompt": log}, "hook")
verifica("blocca il log", '"decision": "block"' in out, out[:200])
out = gira("freetoken.py", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "!!" + log}, "hook")
verifica("lascia passare con !!", out == "", out[:200])

print("Attività pianificate e agenti: avvisa, mai blocca")
def gira_con(extra, dati):
    r = subprocess.run([sys.executable, str(RADICE / "freetoken.py"), "hook"], input=json.dumps(dati),
                       capture_output=True, text=True, env={**ENV, **extra}, timeout=20)
    return r.stdout.strip()
evento = {**base, "hook_event_name": "UserPromptSubmit", "prompt": log}
out = gira_con({"CLAUDE_CODE_SESSION_ATTENDED": "0"}, {**evento, "session_id": "pianificata"})
verifica("sessione non presidiata: non blocca", "block" not in out and "Stai incollando" in out, out[:200])
out = gira_con({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, {**evento, "session_id": "claude-p"})
verifica("claude -p: non blocca", "block" not in out, out[:200])
out = gira_con({"CLAUDE_CODE_REMOTE": "true"}, {**evento, "session_id": "cloud-primo"})
verifica("cloud, primo messaggio (attività pianificata): non blocca", "block" not in out, out[:200])
out = gira_con({"CLAUDE_CODE_REMOTE": "true"}, {**evento, "session_id": "cloud-primo"})
verifica("cloud, messaggi dopo il primo: blocca come prima", '"decision": "block"' in out, out[:200])
out = gira_con({}, {**evento, "session_id": "sottoagente", "agent_id": "a1"})
verifica("sottoagente: non blocca", "block" not in out, out[:200])

print("Barra di stato e cache fredda")
barra = {"session_id": "prova1", "model": {"id": "claude-opus-5-5"},
         "context_window": {"total_input_tokens": 140000, "context_window_size": 200000, "used_percentage": 70},
         "prompt_cache": {"expires_at": int(time.time()) - 20 * 60, "recache_tokens_if_cold": 140000,
                          "requests": 10, "last_miss_at": int(time.time()) - 30,
                          "last_miss_cause": {"causes": ["tools_changed"]}},
         "cost": {"total_cost_usd": 1.23}}
out = gira("barra.py", barra)
verifica("mostra cache fredda", "sconto scaduto" in out, out)
verifica("mostra causa", "app collegate cambiate" in out, out)
out = gira("freetoken.py", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "continua col punto 3"}, "hook")
verifica("blocca a cache fredda", '"decision": "block"' in out and "sconto" in out, out[:200])
out = gira("freetoken.py", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "continua col punto 3"}, "hook")
verifica("al secondo invio passa", "block" not in out, out[:300])

print("Barra vecchia ma chat appena usata (bug dei 126 minuti)")
vecchia = {**barra, "session_id": "prova126"}
vecchia["prompt_cache"] = {**barra["prompt_cache"], "expires_at": int(time.time()) - 126 * 60}
gira("barra.py", vecchia)
tr = TMP / "t126.jsonl"
from datetime import datetime, timezone
tr.write_text(json.dumps({"type": "assistant", "timestamp": datetime.now(timezone.utc).isoformat(),
                          "message": {"model": "claude-opus-5-5", "usage": {"input_tokens": 10,
                          "cache_read_input_tokens": 300000}}}) + "\n")
out = gira("freetoken.py", {**base, "session_id": "prova126", "transcript_path": str(tr),
                           "hook_event_name": "UserPromptSubmit", "prompt": "sì, procedi"}, "hook")
verifica("non blocca se l'IA ha appena risposto", "block" not in out, out[:300])
vecchio = (datetime.now(timezone.utc).timestamp() - 20 * 60)
tr.write_text(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(vecchio, timezone.utc).isoformat(),
                          "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 300000}}}) + "\n")
out = gira("freetoken.py", {**base, "session_id": "prova126b", "transcript_path": str(tr),
                           "hook_event_name": "UserPromptSubmit", "prompt": "sì, procedi"}, "hook")
verifica("blocca dopo una pausa vera, con minuti giusti ed euro", "block" in out and "Pausa di 20 min" in out
         and "€" in out and "Modifica prompt" in out, out[:400])

print("Ripartenza pulita misurata")
out = gira("freetoken.py", {"session_id": "prova2", "cwd": str(TMP), "hook_event_name": "SessionStart",
                        "source": "clear"}, "hook")
verifica("registra il risparmio", "Ripartenza pulita" in out, out[:200])

print("Grazie costoso")
barra["prompt_cache"]["expires_at"] = int(time.time()) + 200
gira("barra.py", {**barra, "session_id": "prova3"})
out = gira("freetoken.py", {**base, "session_id": "prova3", "hook_event_name": "UserPromptSubmit",
                        "prompt": "grazie!"}, "hook")
verifica("avvisa sul grazie", "grazie" in out.lower() and "block" not in out, out[:300])

print("Lettura di file enorme")
grande = TMP / "grande.py"
grande.write_text("\n".join(f"def funzione_{i}(x):\n    return x * {i}  # commento lungo per pesare" for i in range(3000)))
pre = {**base, "hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": str(grande)}}
out = gira("freetoken.py", pre, "hook")
verifica("nega la lettura intera", '"permissionDecision": "deny"' in out, out[:200])
out = gira("freetoken.py", pre, "hook")
verifica("al secondo tentativo passa", "deny" not in out, out[:200])
out = gira("freetoken.py", {**pre, "tool_input": {"file_path": str(grande), "offset": 1, "limit": 200}}, "hook")
verifica("con offset e limit passa muto", out == "", out)
nm = TMP / "node_modules" / "x" / "index.js"
nm.parent.mkdir(parents=True)
nm.write_text("x")
out = gira("freetoken.py", {**pre, "tool_input": {"file_path": str(nm)}}, "hook")
verifica("nega node_modules", "deny" in out, out[:200])

print("Uscita pesante")
out = gira("freetoken.py", {**base, "session_id": "uscita1", "hook_event_name": "PostToolUse", "tool_name": "mcp__Meta_ADS__x",
                        "tool_response": {"dati": "x" * 80000}}, "hook")
verifica("avvisa uscita pesante", "connettore" in out, out[:200])

print("Regole sempre attive all'avvio")
out = gira("freetoken.py", {"session_id": "prova9", "cwd": str(TMP), "hook_event_name": "SessionStart",
                           "source": "startup"}, "hook")
verifica("mette le regole nel contesto", '"additionalContext"' in out and "FreeToken è attivo" in out, out[:200])

print("Consiglio del modello, in euro")
m = {"cwd": str(TMP), "hook_event_name": "UserPromptSubmit"}
out = gira("freetoken.py", {**m, "session_id": "mod1", "model": "claude-opus-5-5",
                           "prompt": "riscrivi questa mail in modo più formale"}, "hook")
verifica("Opus su una mail: suggerisce Sonnet", "/model sonnet" in out and "€" in out, out[:300])
out = gira("freetoken.py", {**m, "session_id": "mod1", "model": "claude-opus-5-5", "prompt": "ora traducila"}, "hook")
verifica("un solo consiglio per sessione", out == "", out[:200])
out = gira("freetoken.py", {**m, "session_id": "mod2", "model": {"id": "claude-sonnet-5-5"},
                           "prompt": "progetta l'architettura del modulo fatture su più file"}, "hook")
verifica("Sonnet su un lavoro difficile: suggerisce Opus", "/model opus" in out and "€" in out, out[:300])
for testo in ("non funziona ancora", "stesso errore, riprova"):
    out = gira("freetoken.py", {**m, "session_id": "mod3", "model": "claude-haiku-5-5", "prompt": testo}, "hook")
verifica("due tentativi falliti: suggerisce di salire", "/model sonnet" in out, out[:300])
out = gira("freetoken.py", {**m, "session_id": "mod4", "model": "claude-sonnet-5-5",
                           "prompt": "riassumi questo paragrafo"}, "hook")
verifica("Sonnet su un riassunto: nessun avviso", out == "", out[:200])
r = subprocess.run([sys.executable, str(RADICE / "freetoken.py"), "modello"], capture_output=True, text=True, env=ENV)
verifica("comando modello in euro", "Claude Opus → Claude Sonnet" in r.stdout and "€" in r.stdout, r.stderr)

print("Consigli nuovi: argomento, ricerca, piano, pausa economica")
caldo = {**barra, "session_id": "nuovi", "context_window": {"total_input_tokens": 60000, "context_window_size": 1000000, "used_percentage": 6},
         "prompt_cache": {**barra["prompt_cache"], "expires_at": int(time.time()) + 200}}
gira("barra.py", caldo)
nb = {**base, "session_id": "nuovi", "transcript_path": "", "hook_event_name": "UserPromptSubmit"}
out = gira("freetoken.py", {**nb, "prompt": "ok, adesso passiamo alla newsletter"}, "hook")
verifica("cambio argomento: /compact o /nota con euro", "/compact" in out and "€" in out, out[:300])
out = gira("freetoken.py", {**nb, "prompt": "esplora la cartella api e dimmi come usiamo stripe"}, "hook")
verifica("subito dopo un avviso: silenzio", out.strip() == "", out[:300])
gira("barra.py", {**caldo, "session_id": "nuovi2"})
out = gira("freetoken.py", {**nb, "session_id": "nuovi2", "prompt": "esplora la cartella api e dimmi come usiamo stripe"}, "hook")
verifica("ricerca: sottoagente haiku", "model: haiku" in out, out[:300])
out = gira("freetoken.py", {**nb, "hook_event_name": "PostToolUse", "tool_name": "ExitPlanMode", "tool_response": "ok"}, "hook")
verifica("piano approvato: /compact", "/compact" in out and "Piano approvato" in out, out[:300])
out = gira("freetoken.py", {**base, "session_id": "gh1", "hook_event_name": "PostToolUse", "tool_name": "mcp__github__list_issues",
                           "tool_response": {"dati": "x" * 80000}}, "hook")
verifica("connettore GitHub pesante: suggerisce gh", "gh o glab" in out, out[:300])
piccola = {**barra, "session_id": "economica", "context_window": {"total_input_tokens": 60000, "context_window_size": 200000, "used_percentage": 30},
           "model": {"id": "claude-haiku-5-5"},
           "prompt_cache": {**barra["prompt_cache"], "expires_at": int(time.time()) - 600, "recache_tokens_if_cold": 60000}}
gira("barra.py", piccola)
out = gira("freetoken.py", {**base, "session_id": "economica", "transcript_path": "", "hook_event_name": "UserPromptSubmit",
                           "prompt": "continua"}, "hook")
verifica("pausa che costa pochi centesimi: avvisa senza fermare", "block" not in out and "Pausa" in out, out[:300])

print("Chat lunga: primo avviso, poi un promemoria ogni 10 messaggi")
lunga = {**barra, "session_id": "cadenza", "context_window": {"total_input_tokens": 150000, "context_window_size": 1000000, "used_percentage": 15},
         "prompt_cache": {**barra["prompt_cache"], "expires_at": int(time.time()) + 250}}
gira("barra.py", lunga)
cb = {**base, "session_id": "cadenza", "transcript_path": "", "hook_event_name": "UserPromptSubmit", "prompt": "ok procedi"}
uscite = [gira("freetoken.py", cb, "hook") for _ in range(21)]
con_avviso = [i for i, o in enumerate(uscite) if o.strip()]
verifica("21 messaggi in pochi minuti: un avviso solo", con_avviso == [0], str(con_avviso))
fst = next((TMP / "dati").rglob("cadenza*.json"))
dst = json.loads(fst.read_text()); dst["ultimo_avviso_ts"] -= 31 * 60; fst.write_text(json.dumps(dst))
out = gira("freetoken.py", cb, "hook")
verifica("passata mezz'ora: arriva il promemoria", "Promemoria" in out, out[:200])
verifica("il primo avviso spiega come zittirlo", "basta avvisi" in uscite[0], uscite[0][:200])
gira("freetoken.py", {**cb, "prompt": "basta avvisi"}, "hook")
uscite = [gira("freetoken.py", cb, "hook") for _ in range(12)]
verifica("dopo 'basta avvisi' nessun promemoria", not any(o.strip() for o in uscite), str([o[:60] for o in uscite if o.strip()]))

print("Cortesia: solo il grazie vero, una volta")
gr = {**barra, "session_id": "cortesia", "context_window": {"total_input_tokens": 90000, "context_window_size": 1000000, "used_percentage": 9},
      "prompt_cache": {**barra["prompt_cache"], "expires_at": int(time.time()) + 250}}
gira("barra.py", gr)
gb = {**base, "session_id": "cortesia", "transcript_path": "", "hook_event_name": "UserPromptSubmit"}
out = gira("freetoken.py", {**gb, "prompt": "sì, procedi con pm-ai"}, "hook")
verifica("'sì, procedi' non è un grazie", "galateo" not in out, out[:200])
out1 = gira("freetoken.py", {**gb, "prompt": "perfetto grazie!"}, "hook")
out2 = gira("freetoken.py", {**gb, "prompt": "grazie"}, "hook")
verifica("il grazie si segnala una volta sola", "galateo" in out1 and "galateo" not in out2, out2[:200])

print("Fine sessione e conto")
gira("freetoken.py", {**base, "hook_event_name": "SessionEnd"}, "hook")
r = subprocess.run([sys.executable, str(RADICE / "freetoken.py"), "conto"], capture_output=True, text=True, env=ENV)
print(r.stdout)
verifica("il conto ha un totale in euro", "TOTALE" in r.stdout and "€" in r.stdout and " $" not in r.stdout)
r = subprocess.run([sys.executable, str(RADICE / "freetoken.py"), "pagella", str(TMP)], capture_output=True, text=True, env=ENV)
verifica("pagella vede node_modules", "node_modules" in r.stdout, r.stdout)
r = subprocess.run([sys.executable, str(RADICE / "freetoken.py"), "audit"], capture_output=True, text=True, env=ENV)
verifica("audit gira", "audit" in r.stdout, r.stderr)

print(f"\n{ok} superati, {fail} falliti")
sys.exit(1 if fail else 0)
