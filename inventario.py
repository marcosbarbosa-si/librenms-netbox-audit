"""Verificações de inventário independentes do resultado dos enlaces."""
import re
import ipaddress
from collections import Counter, defaultdict
from auditoria import curto, valor
from gerar_cabos import salvar, fisica

CAMPOS = {
    'devices': 'device_type,serial,site,location,platform,role,tenant,status,primary_ip4,primary_ip6,virtual_chassis,vc_position,rack,position',
    'interfaces': 'enabled,description,type,speed,duplex,mtu,primary_mac_address,lag,untagged_vlan,tagged_vlans',
    'modules': 'id,device,module_type,module_bay,serial,status',
    'vlans': 'id,vid,name,group',
    'ip-addresses': 'id,address,assigned_object_type,assigned_object_id,role,status,dns_name',
}


def txt(x):
    if isinstance(x, dict):
        x = x.get('name') or x.get('display') or x.get('value')
    return '' if x is None else str(x).strip()


def chave(x):
    return txt(x).casefold()


def mac(x):
    s = re.sub('[:. -]', '', chave(x))
    return s if re.fullmatch('[0-9a-f]{12}', s) and s != '0'*12 else ''


def ip(x):
    try:
        return str(ipaddress.ip_interface(txt(x)).ip)
    except ValueError:
        return ''


def portas(nome, p):
    # Uma subinterface de membro mantém a identificação do membro físico.
    base = p.split('.')[0]
    dono = fisica(('', '', nome, base))[0]
    if re.fullmatch(r'Ethernet[2-9]\d*/\d+/\d+', base, re.I):
        dono = nome+'-'+base[8:].split('/')[0]
    return dono, chave(p)


def grupo(itens, fn):
    indice = defaultdict(list)
    for item in itens:
        indice[fn(item)].append(item)
    return indice


def comparar(dev, pts, extra, nb, out):
    resultados, operacao, equipamentos = [], [], []
    def registrar(nome, campo, a='', b='', estado=None, detalhe=''):
        a, b = txt(a), txt(b)
        if not estado:
            if not a:
                estado = 'SEM_EVIDENCIA'
            elif not b:
                estado = 'AUSENTE_NETBOX'
            else:
                estado = 'CONFERE' if chave(a)==chave(b) else 'DIVERGE'
        resultados.append([nome,campo,a,b,estado,detalhe])

    def revisar(nome, campo, a, b):
        # A nomenclatura de catálogo e o texto livre não são provas de erro.
        registrar(nome,campo,a,b,'REVISAR' if txt(a) and txt(b) and chave(a)!=chave(b) else None)

    def nome(d):
        return curto(d.get('sysName') or d.get('hostname'))

    ld = grupo(dev,nome)
    nd = grupo(nb['devices'],lambda n: curto(n['name']))
    por_id = {n['id']: curto(n['name']) for n in nb['devices']}
    def dono(i):
        return por_id.get(i['device']['id'],'')
    ni = grupo(nb['interfaces'],lambda i: (dono(i),chave(i['name'])))
    por_porta = {i['id']:(dono(i),chave(i['name'])) for i in nb['interfaces']}
    por_serial = Counter(chave(d.get('serial')) for d in nb['devices'])
    por_ip = grupo(nb['ip-addresses'],lambda i: ip(i['address']))
    vlan = grupo(nb['vlans'],lambda v: txt(v['vid']))
    ips = grupo(extra.get('ips',[]),lambda i: txt(i.get('port_id')))
    lportas = grupo(pts,lambda p: txt(p['device_id']))
    modulos = grupo(nb['modules'],dono)
    vistas = set()
    if not dev or not pts:
        raise ValueError('Coleta de dispositivos ou portas vazia no LibreNMS. Confira as permissões.')
    for nome_fonte, itens in [('VLANs',extra.get('vlans')),('IPs',extra.get('ips')),
                             ('VLANs NetBox',nb['vlans']), ('IPAM NetBox',nb['ip-addresses'])]:
        if not itens:
            registrar('coleta',nome_fonte,'','','SEM_EVIDENCIA','Sem registros visíveis. Conferir permissões.')
    for falha in extra.get('avisos',[]):
        registrar('coleta','fonte',falha,'','SEM_EVIDENCIA')
    for raiz, itens in ld.items():
        if not raiz or len(itens)!=1 or len(nd[raiz])!=1:
            registrar(raiz,'dispositivo',len(itens),len(nd[raiz]),
                      'AMBIGUO' if len(itens)>1 or len(nd[raiz])>1 else 'NAO_LOCALIZADO')
            continue
        d,n = itens[0],nd[raiz][0]
        did = txt(d['device_id'])
        vistas.add(raiz)
        tipo = n.get('device_type') or {}
        equipamentos.append([raiz,txt(d.get('hostname')),txt(d.get('os')),txt(d.get('version')),
                             txt(d.get('status')),txt(d.get('last_polled')),txt(d.get('last_discovered')),
                             txt(n.get('role')),txt(n.get('tenant')),txt(n.get('rack')),txt(n.get('position'))])
        registrar(raiz,'nome curto',raiz,curto(n['name']))
        revisar(raiz,'modelo',d.get('hardware'),tipo.get('model') or tipo.get('display'))
        revisar(raiz,'fabricante',d.get('vendor'),tipo.get('manufacturer'))
        revisar(raiz,'plataforma',d.get('os'),n.get('platform'))
        revisar(raiz,'localização',d.get('location') or d.get('sysLocation'),
                ' / '.join(filter(None,[txt(n.get('site')),txt(n.get('location'))])))
        if txt(d.get('status'))!='1' or txt(valor(n.get('status')))!='active':
            registrar(raiz,'estado operacional / cadastro',d.get('status'),n.get('status'),'REVISAR')
        end = ip(d.get('ip')) or ip(d.get('hostname'))
        prim = n.get('primary_ip6' if ':' in end else 'primary_ip4') or {}
        registrar(raiz,'IP consultado / primário',end,ip(prim.get('address')),
                  detalhe='O endereço de polling pode ser diferente do IP primário.')
        if not end and prim.get('address'):
            registrar(raiz,'IP de polling','','','SEM_EVIDENCIA','IP de polling indisponível. Conferências de IPAM usam o primário documentado.')
            end = ip(prim['address'])
        if end:
            reg = por_ip[end]
            if len(reg)!=1:
                registrar(raiz,'IPAM',end,len(reg),'AMBIGUO' if reg else 'NAO_LOCALIZADO','Conferir VRF e visibilidade.')
            else:
                item = reg[0]
                if valor(item.get('role'))=='anycast':
                    registrar(raiz,'IP de gerência',end,'anycast','REVISAR')
                if valor(item.get('status'))!='active':
                    registrar(raiz,'estado IPAM',end,item.get('status'),'REVISAR')
                if item.get('dns_name'):
                    revisar(raiz,'DNS curto',raiz,curto(item['dns_name']))
                vinculo = por_porta.get(item.get('assigned_object_id')) if item.get('assigned_object_type')=='dcim.interface' else None
                registrar(raiz,'dono do IP de gerência',raiz,vinculo[0] if vinculo else '',
                          detalhe=txt(vinculo[1] if vinculo else 'Verificar atribuição do IP'))
        observadas = defaultdict(list)
        for p in lportas[did]:
            if txt(p.get('deleted')) in ('1','True'):
                continue
            nome_if = txt(p.get('ifName') or p.get('ifDescr'))
            if nome_if:
                observadas[portas(raiz,nome_if)].append(p)
        membros = {raiz} | {k[0] for k in observadas}
        vc = n.get('virtual_chassis') or {}
        cadastrados = {raiz}
        if vc.get('id'):
            cadastrados.update(por_id[i['id']] for i in nb['devices']
                               if (i.get('virtual_chassis') or {}).get('id')==vc['id'])
        pilha = len(membros | cadastrados)>1 or bool(vc)
        entidades = extra.get('inventario',{}).get(did,[])
        seriais = {chave(e.get('entPhysicalSerialNum')) for e in entidades} - {''}
        chassis = {chave(e.get('entPhysicalSerialNum')) for e in entidades
                   if chave(e.get('entPhysicalClass')) in ('3','chassis')} - {''}
        if not entidades:
            registrar(raiz,'inventário físico','','','SEM_EVIDENCIA','Sem componentes visíveis na coleta.')
        if pilha:
            registrar(raiz,'membros inferidos pelas portas',', '.join(sorted(membros)),', '.join(sorted(cadastrados)),
                      'CONFERE' if membros==cadastrados else 'REVISAR','Inferência pela numeração das portas.')
            if chassis:
                documentados={chave(nd[m][0].get('serial')) for m in cadastrados if len(nd[m])==1} - {''}
                for serie in sorted(chassis-documentados):
                    registrar(raiz,'serial de chassi observado',serie,'','REVISAR')
        for m in sorted(membros | cadastrados):
            vistas.add(m)
            if len(nd[m])!=1:
                registrar(m,'membro',m,len(nd[m]),'AMBIGUO' if nd[m] else 'NAO_LOCALIZADO')
                continue
            membro = nd[m][0]
            serial = chave(membro.get('serial'))
            if serial and por_serial[serial]>1:
                registrar(m,'serial repetido no NetBox','',serial,'AMBIGUO')
            if pilha:
                pos = '1' if m==raiz else m[len(raiz)+1:] if m.startswith(raiz+'-') else ''
                registrar(m,'posição inferida',pos,membro.get('vc_position'))
                registrar(m,'serial na pilha',', '.join(sorted(chassis)),serial,
                          'PRESENTE_NA_PILHA' if serial and serial in chassis else
                          'AUSENTE_NETBOX' if not serial else 'REVISAR' if chassis else 'SEM_EVIDENCIA',
                          'A presença do serial não confirma sua posição.')
            else:
                registrar(m,'serial',d.get('serial'),membro.get('serial'))
            for mod in modulos[m]:
                sn = chave(mod.get('serial'))
                registrar(m,'módulo '+txt(mod.get('module_bay')),sn if sn in seriais else '',sn,
                          'PRESENTE_NO_INVENTARIO' if sn and sn in seriais else
                          'REVISAR' if sn and seriais else 'SEM_EVIDENCIA',txt(mod.get('module_type')))
        for k, ps in observadas.items():
            m, iface = k
            etiqueta = m+' / '+iface
            correspondentes = ni[k]
            if len(ps)!=1 or len(nd[m])!=1 or len(correspondentes)!=1:
                registrar(etiqueta,'interface',len(ps),len(correspondentes),
                          'AMBIGUO' if len(ps)>1 or len(correspondentes)>1 or len(nd[m])>1 else 'NAO_LOCALIZADO')
                continue
            p,i = ps[0],correspondentes[0]
            registrar(etiqueta,'interface',iface,i['name'])
            operacao.append([m,txt(i['name']),txt(p.get('ifAdminStatus')),txt(p.get('ifOperStatus')),
                             txt(p.get('ifSpeed')),txt(i.get('speed')),txt(p.get('ifType')),txt(i.get('type')),
                             txt(p.get('ifDuplex')),txt(i.get('lag')),txt(i.get('untagged_vlan')),
                             ', '.join(txt(v) for v in i.get('tagged_vlans') or [])])
            adm = chave(p.get('ifAdminStatus'))
            if adm in ('up','down'):
                registrar(etiqueta,'administrativo',adm,'up' if i['enabled'] else 'down')
            for campo,a,b in [('descrição',p.get('ifAlias'),i.get('description')),
                              ('MTU',p.get('ifMtu'),i.get('mtu')),
                              ('MAC',mac(p.get('ifPhysAddress')),mac(i.get('primary_mac_address')))]:
                if txt(a) or txt(b):
                    revisar(etiqueta,campo,a,b)
            duplex = chave(p.get('ifDuplex')).replace('duplex','')
            if i.get('duplex') and duplex in ('full','half'):
                revisar(etiqueta,'duplex',duplex,valor(i.get('duplex')))
            if i.get('speed') and txt(p.get('ifSpeed')).isdigit():
                revisar(etiqueta,'velocidade em kb/s',int(p['ifSpeed'])//1000,i['speed'])
            for a in ips[txt(p['port_id'])]:
                addr=ip(a.get('ipv4_address') or a.get('ipv6_address'))
                if not addr or ipaddress.ip_address(addr).is_link_local:
                    continue
                reg=por_ip[addr]
                if len(reg)!=1:
                    registrar(etiqueta,'endereço IP',addr,len(reg),'AMBIGUO' if reg else 'NAO_LOCALIZADO')
                    continue
                b=reg[0]
                ok=b.get('assigned_object_type')=='dcim.interface' and b.get('assigned_object_id')==i['id']
                registrar(etiqueta,'atribuição IP',addr,b['address'],'CONFERE' if ok else 'REVISAR')
                mask=txt(a.get('ipv4_prefixlen') if ':' not in addr else a.get('ipv6_prefixlen'))
                if mask:
                    registrar(etiqueta,'prefixo '+addr,mask,b['address'].partition('/')[2])
        for k in ni:
            if k[0] in cadastrados and k not in observadas and ni[k]:
                registrar(k[0]+' / '+k[1],'interface','',k[1],'SEM_EVIDENCIA','Somente NetBox. Verificar coleta e interfaces virtuais.')
    for nome_nb in sorted(set(nd)-vistas):
        if nome_nb and nd[nome_nb]:
            registrar(nome_nb,'dispositivo','',nome_nb,'FORA_DA_COLETA','Pode estar fora do escopo monitorado.')
    principais={txt(d['device_id']):nome(d) for d in dev}
    for v in extra.get('vlans',[]):
        vid=txt(v.get('vlan_vlan'))
        if not vid:
            continue
        candidatas=vlan[vid]
        titulo=principais.get(txt(v.get('device_id')),'')+' / VLAN '+vid
        if len(candidatas)!=1:
            registrar(titulo,'VID',vid,len(candidatas),'AMBIGUO' if candidatas else 'NAO_LOCALIZADO','Verificar grupo e escopo.')
        else:
            registrar(titulo,'VID no catálogo',vid,candidatas[0]['vid'])
            revisar(titulo,'nome VLAN',v.get('vlan_name'),candidatas[0]['name'])
    h=['objeto','campo','LibreNMS','NetBox','resultado','observação']
    salvar(out,'05-inventario.csv',h,resultados)
    salvar(out,'06-revisar-inventario.csv',h,[r for r in resultados if r[4] not in ('CONFERE','PRESENTE_NA_PILHA','PRESENTE_NO_INVENTARIO')])
    salvar(out,'07-portas.csv',['membro','interface','admin','oper','Libre_bps','NetBox_kbps','ifType','tipo_NetBox','duplex','LAG_NetBox','VLAN_nativa_NetBox','VLANs_tagged_NetBox'],operacao)
    salvar(out,'08-equipamentos.csv',['nome','host','OS','versão','status_Libre','polling','discovery','função_NetBox','inquilino','rack','posição'],equipamentos)
    resumo=Counter(r[4] for r in resultados)
    salvar(out,'09-resumo-inventario.csv',['resultado','verificações'],[[k,str(v)] for k,v in sorted(resumo.items())])
    return resultados
