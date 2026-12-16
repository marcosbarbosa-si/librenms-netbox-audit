"""Gera CSVs de cabos do NetBox a partir da coleta lldp_leitura.py. Apenas arquivos locais."""
import argparse
import csv
import re
from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime

BASE = Path(__file__).resolve().parent
CAB = 'side_a_device,side_a_type,side_a_name,side_b_device,side_b_type,side_b_name,status'.split(',')
INFO = ['dispositivo_A','porta_A','dispositivo_B','porta_B','motivo']
def ler(path, campos):
    with path.open(encoding='utf-8-sig', newline='') as f:
        sep = ';' if ';' in f.readline() else ','
        f.seek(0)
        rows = csv.DictReader(f, delimiter=sep)
        faltam = set(campos)-set(rows.fieldnames or [])
        if faltam:
            raise ValueError(f'{path}: faltam {faltam}')
        for r in rows:
            if None in r or None in r.values():
                raise ValueError(f'{path}: linha {rows.line_num} inválida')
            yield {k:v.strip() for k,v in r.items()}

def salvar(pasta, nome, campos, linhas):
    def seguro(v):
        return "'"+v if v.lstrip().startswith(('=', '+', '-', '@')) else v
    with (pasta/nome).open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(campos)
        for row in linhas:
            w.writerow(map(seguro,row))
    print(nome, len(linhas))

def par(a,b):
    return tuple(sorted((a,b)))

def ponta(r,l):
    return tuple(r[c+'_'+l] for c in ('device_id','port_id','dispositivo','porta'))

def fisica(x):
    _,_,nome,porta=x
    nome=nome.split('.')[0].lower()
    m=re.fullmatch(r'(?:(?:Ten-)?GigabitEthernet|FortyGigE)?(\d+)/\d+(?:/\d+)?',porta)
    if m and int(m[1])>1:
        nome+='-'+m[1]
    return nome,porta

def gerar(args):
    entrada=args.pasta
    if entrada is None:
        entrada=next((p for p in [BASE,BASE/'coleta'] if (p/'02-observacoes.csv').exists()),None)
    if not entrada:
        raise ValueError('Informe a pasta com os três CSVs como primeiro argumento.')
    campos=[c+'_'+l for l in 'AB' for c in ('device_id','port_id','dispositivo','porta')]
    rec={par(ponta(r,'A'),ponta(r,'B')) for r in ler(entrada/'01-reciprocos.csv',campos)}
    obs=list(ler(entrada/'02-observacoes.csv',campos+['ativo','situacao']))
    sem=list(ler(entrada/'03-sem-par-reciproco.csv',['device_id','dispositivo']))
    print('Coleta',entrada.resolve(),'| pares externos',len(rec),'| observações',len(obs))
    print('Sem par externo:',', '.join(r['dispositivo'] for r in sem))
    # Cadastro local das interfaces já conferidas na auditoria.
    permitidos={}
    for r in ler(BASE/'referencia.csv',INFO):
        k=par((r['dispositivo_A'],r['porta_A']),(r['dispositivo_B'],r['porta_B']))
        permitidos[k]=r['motivo']
    existentes=set()
    for path in [BASE/'cadastrados.csv',*args.existentes]:
        for r in ler(path,CAB[:-1]):
            if any(r['side_'+l+'_type']!='dcim.interface' for l in 'ab'):
                raise ValueError('Use CSV de cabos entre interfaces no formato de importação.')
            existentes.add(par(*[(r['side_'+l+'_device'].lower(),r['side_'+l+'_name']) for l in 'ab']))
    ocupadas={p for k in existentes for p in k}
    sentidos=set()
    pares={}
    incompletos=[]
    extras=set()
    viz=defaultdict(set)
    for r in obs:
        if r['ativo'].lower() not in ('1','true'):
            continue
        a,b=ponta(r,'A'),ponta(r,'B')
        if not all(a+b) or r['situacao'].startswith('Ponta sem'):
            for lado in (a,b):
                if lado[2] and lado[3]:
                    extras.add(fisica(lado))
            incompletos.append([*fisica(a),b[2] or r.get('nome_anunciado',''),b[3] or r.get('porta_anunciada',''),r['situacao']])
            continue
        sentidos.add((a,b))
        pares.setdefault(par(a,b),(a,b))
        for x,y in [(a,b),(b,a)]:
            viz[fisica(x)].add(y)
    for k in sorted(rec):
        pares.setdefault(k,k)
    usados=Counter(par(fisica(a),fisica(b)) for a,b in pares.values())
    externos,internos,pendentes,ja=[],[],[],[]
    for chave,(a,b) in pares.items():
        x,y=fisica(a),fisica(b)
        k=par(x,y)
        interno=a[0]==b[0]
        motivo=permitidos.get(k,'Par fora da referência auditada')
        if k in existentes:
            ja.append([*x,*y,'Já cadastrado'])
            continue
        if x in ocupadas or y in ocupadas:
            motivo='Porta já ocupada por outro cabo'
        elif (a,b) not in sentidos or (b,a) not in sentidos:
            motivo='Sem reciprocidade ativa'
        elif x[0]==y[0] or usados[k]!=1 or any(len(viz[p])!=1 or p in extras for p in k):
            motivo='Conflito de porta ou anúncio concorrente'
        elif not interno and chave not in rec:
            motivo='Ausente da lista de recíprocos'
        if motivo!=('interno' if interno else 'externo'):
            pendentes.append([*x,*y,motivo])
            continue
        (internos if interno else externos).append([x[0],'dcim.interface',x[1],y[0],'dcim.interface',y[1],'connected'])
    out=args.saida or Path.cwd()/datetime.now().strftime('cabos-%Y%m%d-%H%M%S-%f')
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    for nome,header,rows in [('01-cabos-externos.csv',CAB,externos),('02-cabos-internos.csv',CAB,internos),
        ('03-pendencias.csv',INFO,pendentes),('04-ja-cadastrados.csv',INFO,ja),('05-incompletos.csv',INFO,incompletos)]:
        salvar(out,nome,header,rows)
    salvar(out,'00-todos-candidatos.csv',CAB,externos+internos)
    print('Saída',out.resolve())

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('pasta',nargs='?',type=Path,help='Pasta de coleta LLDP')
    p.add_argument('--saida',type=Path,help='Nova pasta de saída')
    p.add_argument('--existentes',action='append',type=Path,default=[],help='CSV adicional já importado. Pode repetir.')
    try:
        gerar(p.parse_args())
    except (OSError,ValueError,csv.Error) as e:
        p.error(str(e))
