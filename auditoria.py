"""Auditoria de cabos diretos. As duas APIs são consultadas apenas com GET."""
from collections import Counter, defaultdict
from getpass import getpass
import json
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler

from gerar_cabos import CAB, fisica, ler, par, ponta, salvar
from lldp_leitura import SemRedirecionamento

CAMPOS = {
    'devices': 'id,name',
    'interfaces': 'id,device,name,cable,mark_connected',
    'cables': 'id,a_terminations,b_terminations,status',
}


def motivo_http(erro):
    # Não exibir conteúdo bruto, tokens, IPs ou páginas de autenticação.
    try:
        doc = json.loads(erro.read(16384))
    except (ValueError, OSError):
        return 'Resposta sem JSON válido. Verifique proxy, SSO e URL da API.'
    msg = str(doc.get('detail', '') if isinstance(doc,dict) else '').lower()
    causas = {
        'invalid v1 token': 'Token v1 inválido. Se criou um v2, cole nbt_CHAVE.SEGREDO completo.',
        'invalid v2 token': 'Token v2 inválido. Confira a chave e o segredo originais.',
        'invalid authorization header': 'Formato de autenticação inválido.',
        'source ip': 'Origem não permitida. Confira Allowed IPs e o IP de saída visto pelo NetBox.',
        'client ip address could not': 'O NetBox não conseguiu determinar o IP de origem.',
        'token disabled': 'Token desativado.',
        'token expired': 'Token expirado.',
        'user inactive': 'Usuário inativo.',
        'authentication credentials were not provided': 'Credencial não recebida. Verifique o encaminhamento de Authorization pelo proxy.',
        'credenciais de autenticação não foram fornecidas': 'Credencial não recebida. Verifique o proxy.',
        'permission': 'Acesso negado. Verifique a permissão de visualização deste recurso.',
        'permissão': 'Acesso negado. Verifique a permissão de visualização deste recurso.',
    }
    return next((v for k,v in causas.items() if k in msg),
                'Motivo não identificado. Verifique os registros do NetBox e do proxy.')


def consultar(url, ca=None, completo=False, testar=False):
    campos = CAMPOS.copy()
    if completo:
        import inventario
        for recurso, lista in inventario.CAMPOS.items():
            campos[recurso] = ','.join(filter(None,[campos.get(recurso), lista]))
    url = url.rstrip('/')
    u = urlsplit(url)
    if (u.scheme != 'https' or not u.hostname or u.username is not None
            or u.query or u.fragment or '\\' in url):
        raise ValueError('Use a URL HTTPS do NetBox, sem credenciais ou parâmetros.')
    if not sys.stdin.isatty():
        raise ValueError('Use um terminal interativo para informar o token do NetBox.')
    base = url if url.endswith('/api') else url + '/api'
    contexto = ssl.create_default_context()
    if ca:
        contexto.load_verify_locations(cafile=str(ca))
    http = build_opener(ProxyHandler({}), HTTPSHandler(context=contexto), SemRedirecionamento())
    token = getpass(f'Token de leitura do NetBox em {u.hostname} (oculto): ').strip()
    if not token or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError('Token vazio ou inválido. Informe apenas o token.')
    if token.startswith('nbt_') and (token.count('.') != 1 or not all(token[4:].split('.'))):
        raise ValueError('Token v2 incompleto. Cole nbt_CHAVE.SEGREDO sem o prefixo Bearer.')
    auth = ('Bearer ' if token.startswith('nbt_') else 'Token ') + token

    def pagina(recurso, offset):
        query = urlencode(dict(limit=1 if testar else 100, offset=offset, ordering='id', fields=campos[recurso]))
        prefixo = 'ipam' if recurso in ('ip-addresses','vlans') else 'dcim'
        req = Request(f'{base}/{prefixo}/{recurso}/?{query}', method='GET',
                      headers={'Accept': 'application/json', 'Authorization': auth})
        try:
            with http.open(req, timeout=45) as resposta:
                return json.load(resposta)
        except HTTPError as erro:
            with erro:
                motivo = motivo_http(erro)
            raise ValueError(f'NetBox {recurso}: HTTP {erro.code}. {motivo}') from None
        except (URLError, OSError, ValueError):
            raise ValueError(f'Falha em {recurso}. Confira DNS, API e cadeia TLS (--ca).') from None

    if testar:
        for nome in campos:
            resposta = pagina(nome, 0)
            if not isinstance(resposta,dict) or not isinstance(resposta.get('results'),list) or type(resposta.get('count')) is not int:
                raise ValueError(f'NetBox {nome}: resposta inválida.')
            print(f"NetBox {nome}: GET OK, {resposta['count']} visíveis")
        return
    return {nome: paginar(nome, pagina, campos) for nome in campos}


def paginar(nome, obter, campos=CAMPOS):
    # Não encaminha a credencial para URLs fornecidas pela resposta.
    itens, ids, total = [], set(), None
    while True:
        obj = obter(nome, len(itens))
        if not isinstance(obj, dict) or not isinstance(obj.get('results'), list):
            raise ValueError(f'Resposta inválida em {nome}.')
        if total is None:
            total = obj.get('count')
        if type(total) is not int or obj.get('count') != total:
            raise ValueError(f'Contagem instável em {nome}. Repita a coleta.')
        for item in obj['results']:
            if not isinstance(item, dict) or not set(campos[nome].split(',')) <= item.keys():
                raise ValueError(f'Campos incompletos na API de {nome}.')
            if item['id'] in ids:
                raise ValueError(f'Paginação repetida em {nome}.')
            ids.add(item['id'])
            itens.append(item)
        if not obj.get('next'):
            if len(itens) != total:
                raise ValueError(f'Coleta parcial de {nome}.')
            print(f'NetBox: {total} {nome}')
            return itens
        if not obj['results'] or len(itens) >= total:
            raise ValueError(f'Paginação inconsistente em {nome}.')


def curto(nome):
    return (nome or '').strip().split('.')[0].casefold()


def valor(obj):
    return obj.get('value') if isinstance(obj, dict) else obj


def inventario(dados):
    nomes = {d['id']: curto(d['name']) for d in dados['devices']}
    if not any(nomes.values()) or not dados['interfaces']:
        raise ValueError('Inventário vazio. Confira a permissão de leitura do NetBox.')
    portas, ocupacao, cabos = {}, {}, {}
    for i in dados['interfaces']:
        nome = nomes.get(i['device']['id'])
        if not nome:
            continue
        portas[i['id']] = nome, i['name'].strip().casefold()
        cabo = i['cable']
        ocupacao[i['id']] = str(cabo['id']) if cabo else ('reservada' if i['mark_connected'] else '')
    contagem = Counter(nomes.values())
    repetidas = Counter(portas.values())
    unicas = {p: ocupacao[i] for i, p in portas.items()
              if contagem[p[0]] == 1 and repetidas[p] == 1}
    for c in dados['cables']:
        lados = [c['a_terminations'], c['b_terminations']]
        if not all(len(l) == 1 and l[0]['object_type'] == 'dcim.interface' for l in lados):
            continue
        ids = [l[0]['object_id'] for l in lados]
        if not all(portas.get(i) in unicas for i in ids):
            continue
        chave = par(*(portas[i] for i in ids))
        if chave in cabos or any(ocupacao[i] != str(c['id']) for i in ids):
            raise ValueError('Cabos e interfaces inconsistentes. Repita a consulta ao NetBox.')
        cabos[chave] = str(c['id']), valor(c['status'])
    return contagem, repetidas, unicas, cabos


def auditar(pasta, saida, dados=None, arquivos=()):
    campos = [c+'_'+l for l in 'AB' for c in ('device_id','port_id','dispositivo','porta')]
    obs = list(ler(pasta/'02-observacoes.csv', campos+['ativo','situacao','nome_anunciado','porta_anunciada']))
    sem = list(ler(pasta/'03-sem-par-reciproco.csv', ['device_id','dispositivo']))
    if dados is not None:
        nomes, repetidas, livres, cabos = inventario(dados)
    else:
        cabos, livres = {}, {}
        for arquivo in arquivos:
            for n, r in enumerate(ler(arquivo, CAB), 2):
                if any(r[f'side_{l}_type'] != 'dcim.interface' for l in 'ab'):
                    raise ValueError('Use somente CSV de cabos entre interfaces.')
                k = par(*[(curto(r[f'side_{l}_device']), r[f'side_{l}_name'].casefold()) for l in 'ab'])
                if k in cabos or any(p in livres for p in k):
                    raise ValueError('Porta repetida nos lotes de comparação.')
                ref = f'{arquivo.name}:{n}'
                cabos[k] = ref, r['status']
                for p in k:
                    livres[p] = ref

    grafia, sentidos, extras = {}, set(), set()
    viz = defaultdict(set)
    donos = defaultdict(set)
    locais = defaultdict(set)
    logicos = defaultdict(set)
    incompletos, alertas = [], []
    for r in sem:
        logicos[curto(r['dispositivo'])].add(r['device_id'])

    def ponto(x):
        nome, porta = fisica(x)
        p = nome.casefold(), porta.casefold()
        grafia[p] = (nome, porta)
        donos[p].add(x[:2])
        logicos[curto(x[2])].add(x[0])
        return p

    for r in obs:
        if r['ativo'].lower() not in ('1','true'):
            continue
        a, b = ponta(r,'A'), ponta(r,'B')
        x = ponto(a)
        locais[x[0]].add(x)
        if not all(a+b) or r['situacao'].startswith('Ponta sem'):
            extras.add(x)
            remoto = r['nome_anunciado'] or b[2]
            porta = r['porta_anunciada'] or b[3]
            sugestao = par(x, (curto(remoto), porta.casefold()))
            incompletos.append([*grafia[x], remoto, porta, cabos.get(sugestao, ('',))[0],
                                 'Identificação incompleta. Conferir anúncio e cadastro'])
            continue
        y = ponto(b)
        sentidos.add((x,y))
        viz[x].add(y)
        viz[y].add(x)

    escopo = set(logicos) | {p[0] for p in grafia if p[0]}
    rede = {par(x,y) for x,y in sentidos}
    diretos = {k for k in cabos if any(p[0] in escopo for p in k)}
    linhas = []
    for k in sorted(rede | diretos):
        x,y = k
        idc, estado = cabos.get(k, ('',''))
        duplo = (x,y) in sentidos and (y,x) in sentidos and x != y
        evidencia = 'recíproco' if duplo else ('unilateral' if k in rede else 'sem par completo')
        causas = []
        if k not in rede:
            causas.append('SEM_CONFIRMACAO_LLDP')
        if any(len(donos[p]) > 1 or len(logicos.get(p[0], ())) > 1 for p in k):
            causas.append('IDENTIDADE_AMBIGUA')
        if x[0] == y[0]:
            causas.append('REVISAR_MEMBRO')
        if any(len(viz[p]) > 1 or p in extras for p in k):
            causas.append('ANUNCIO_CONCORRENTE' if k in rede else 'OUTRO_ANUNCIO_NA_PORTA')
        if k in rede and not duplo:
            causas.append('UNILATERAL')
        if idc and estado != 'connected':
            causas.append('REVISAR_STATUS')
        for lado,p in zip('AB', k):
            if dados is not None:
                if not nomes[p[0]]:
                    causas.append('DISPOSITIVO_NAO_LOCALIZADO_'+lado)
                elif nomes[p[0]] > 1 or repetidas[p] > 1:
                    causas.append('AMBIGUO_'+lado)
                elif p not in livres:
                    causas.append('INTERFACE_NAO_LOCALIZADA_'+lado)
            if not idc and livres.get(p):
                causas.append('PORTA_OCUPADA_'+lado)
        if not causas:
            if idc:
                causas.append('CONFERE')
            else:
                causas.append('FALTA_CABO' if dados is not None else 'AUSENTE_NO_LOTE')
        linhas.append([*grafia.get(x,x), *grafia.get(y,y), evidencia, idc, estado or '',
                       livres.get(x,''), livres.get(y,''), ' | '.join(causas)])

    for nome in sorted(escopo):
        motivos = []
        if nome in logicos and not locais[nome]:
            motivos.append('Sem observações locais. Verificar discovery e pilha')
        if len(logicos.get(nome, ())) > 1:
            motivos.append('Nome curto repetido no LibreNMS')
        if dados is not None and nomes[nome] != 1:
            motivos.append('Nome ambíguo no NetBox' if nomes[nome] else 'Sem correspondência visível no NetBox')
        if motivos:
            alertas.append([nome, ' | '.join(motivos)])
    saida.mkdir(mode=0o700)
    h = ['dispositivo_A','porta_A','dispositivo_B','porta_B','LLDP','cabo_ou_lote',
         'status_cabo','ocupacao_A','ocupacao_B','resultado']
    salvar(saida,'01-enlaces.csv',h,linhas)
    salvar(saida,'02-revisar.csv',h,[r for r in linhas if r[-1]!='CONFERE'])
    salvar(saida,'03-incompletos.csv',['local','porta','nome_anunciado','porta_anunciada',
                                     'possivel_cabo','motivo'],incompletos)
    salvar(saida,'04-dispositivos.csv',['dispositivo','motivo'],alertas)
    contagens = Counter(r[-1] for r in linhas)
    salvar(saida,'00-resumo.csv',['resultado','quantidade'],
           [[k,str(v)] for k,v in sorted(contagens.items())])
    for k,v in sorted(contagens.items()):
        print(k,v)
    return linhas
