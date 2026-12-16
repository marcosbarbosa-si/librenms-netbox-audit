"""Inventário LLDP local, API LibreNMS v0. Python 3.9+, sem dependências."""
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime
from getpass import getpass
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError, URLError

class SemRedirecionamento(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def coletar(extra=None):
    if not sys.stdin.isatty():
        raise SystemExit("Execute em um terminal interativo da VM.")
    token = getpass("Token do LibreNMS (oculto): ").strip()
    if not token:
        raise SystemExit("Token vazio.")
    http = build_opener(ProxyHandler({}), SemRedirecionamento())
    def ler(rota, chave):
        req = Request("http://127.0.0.1:8000/api/v0/" + rota,
                      headers={"X-Auth-Token": token, "Accept": "application/json"}, method="GET")
        try:
            with http.open(req, timeout=45) as resposta:
                obj = json.load(resposta)
        except HTTPError as e:
            raise SystemExit(f"{chave}: HTTP {e.code}. Confira permissões, token, porta e redirecionamento.") from None
        except (URLError, OSError, ValueError):
            raise SystemExit(f"{chave}: confira se a API responde em 127.0.0.1:8000 na VM.") from None
        if not isinstance(obj, dict) or obj.get("status") not in (None, "ok") or not isinstance(obj.get(chave), list):
            raise SystemExit(f"Resposta inesperada em {chave}. Nenhum relatório gerado.")
        return obj[chave]
    links = ler("resources/links", "links")
    dev = ler("devices", "devices")
    colunas = "port_id,device_id,ifName,ifDescr"
    if extra is not None:
        colunas += ",ifAlias,ifSpeed,ifType,ifMtu,ifAdminStatus,ifOperStatus,ifPhysAddress,ifDuplex,deleted"
    pts = ler("ports?columns="+colunas.replace(",", "%2C"), "ports")
    if extra is not None:
        extra.update(avisos=[],inventario={})
        def opcional(rota, campo):
            try:
                return ler(rota,campo)
            except SystemExit as e:
                aviso = f"{rota}: {e}"
                print(aviso)
                extra["avisos"].append(aviso)
                return []
        extra["ips"] = opcional("resources/ip/addresses","ip_addresses")
        extra["vlans"] = opcional("resources/vlans","vlans")
        for d in dev:
            did = str(int(d["device_id"]))
            extra["inventario"][did] = opcional(f"inventory/{did}/all","inventory")
    return dev, pts, links

def ident(x):
    return str(x) if x and str(x) != "0" else ""

def analisar(dev, pts, links):
    nomes = {ident(d["device_id"]):d.get("sysName") or d.get("hostname") for d in dev}
    portas = {ident(p["port_id"]):p for p in pts}
    viz = defaultdict(set)
    dados = []
    for l in links:
        if str(l.get("protocol")).lower().strip() != "lldp":
            continue
        def ponta(lado):
            pid = ident(l.get(lado+"_port_id"))
            p = portas.get(pid, {})
            dono = ident(p.get("device_id"))
            did = ident(l.get(lado+"_device_id")) or dono
            nome = nomes.get(did) or (l.get("remote_hostname") if lado=="remote" else "") or ""
            porta = p.get("ifName") or p.get("ifDescr") or (l.get("remote_port") if lado=="remote" else "") or ""
            return (did,pid,nome,porta), bool(did and pid and dono == did and nomes.get(did) and porta)
        a,ok1 = ponta("local")
        b,ok2 = ponta("remote")
        ativo = str(l.get("active","")).lower()
        if ativo not in ("1","true"):
            motivo = "Inativo" if ativo in ("0","false") else "Atividade desconhecida"
        elif not (ok1 and ok2):
            motivo = "Ponta sem identificação completa"
        elif a[0] == b[0]:
            motivo = "Mesmo dispositivo lógico"
        else:
            motivo = ""
            viz[a[:2]].add(b[:2])
            viz[b[:2]].add(a[:2])
        dados.append((a,b,motivo,l))
    sentidos = {(a[:2],b[:2]) for a,b,m,l in dados if not m}
    pares, saida, vistos, cobertos = [], [], set(), set()
    for a,b,m,l in dados:
        x,y = a[:2],b[:2]
        if not m:
            if len(viz[x])>1 or len(viz[y])>1:
                m="Múltiplos vizinhos"
            elif (y,x) not in sentidos:
                m="Unilateral"
            else:
                m="Recíproco"
                k=tuple(sorted((x,y)))
                if k not in vistos:
                    vistos.add(k)
                    pares.append((*a,*b))
                    cobertos.update((x[0],y[0]))
        saida.append((*a,*b,m,l.get("active",""),l.get("remote_hostname",""),l.get("remote_port","")))
    return pares,saida,[(i,n) for i,n in nomes.items() if i not in cobertos]

def salvar(dev,pts,links):
    pares,linhas,fora=analisar(dev,pts,links)
    pasta=Path("lldp-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    pasta.mkdir(mode=0o700)
    def seguro(x):
        s="" if x is None else str(x)
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) else s
    def gravar(nome,campos,registros):
        with (pasta/nome).open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f,delimiter=";")
            w.writerow(campos)
            for r in registros:
                w.writerow([seguro(v) for v in r])
    cab=[c+"_"+lado for lado in ("A","B") for c in ("device_id","port_id","dispositivo","porta")]
    gravar("01-reciprocos.csv",cab,pares)
    gravar("02-observacoes.csv",cab+["situacao","ativo","nome_anunciado","porta_anunciada"],linhas)
    gravar("03-sem-par-reciproco.csv",["device_id","dispositivo"],fora)
    print(f"{len(dev)} dispositivos visíveis | {len(pts)} interfaces | {len(linhas)} observações LLDP")
    print(f"{len(pares)} pares recíprocos únicos | {len(fora)} dispositivos sem par recíproco")
    for k,v in Counter(r[8] for r in linhas).items():
        print(k, v)
    print("Relatórios:",pasta.resolve())
    return pasta.resolve()

if __name__=="__main__":
    os.umask(0o077)
    salvar(*coletar())
