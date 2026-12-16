"""Simulação local de coleta, sem dependências ou rede."""
from pathlib import Path
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import auditoria
import inventario
import lldp_leitura


class Inventario(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dev=[dict(device_id=1,sysName='acesso.rede',ip='192.0.2.3',status=1,serial='SN1')]
        self.pts=[dict(device_id=1,port_id=9,ifName='1/1',ifAdminStatus='up',ifSpeed=1000000000)]
        self.extra=dict(ips=[dict(port_id=9,ipv4_address='192.0.2.3',ipv4_prefixlen=24)],
                        vlans=[dict(device_id=1,vlan_vlan=10,vlan_name='teste')])
        self.db={'devices':[dict(id=7,name='acesso',primary_ip4=dict(address='192.0.2.3/24'),
                                 status=dict(value='active'),serial='SN1')],
                 'interfaces':[dict(id=8,device=dict(id=7),name='1/1',enabled=True,speed=1000000,
                                    cable=None,mark_connected=False)],
                 'ip-addresses':[dict(id=3,address='192.0.2.3/24',assigned_object_type='dcim.interface',
                                      assigned_object_id=8,status=dict(value='active'))],
                 'modules':[],'vlans':[dict(id=11,vid=10,name='teste')],'cables':[]}

    def executar(self):
        return {r[1]:r[4] for r in inventario.comparar(self.dev,self.pts,self.extra,self.db,Path(self.tmp.name))}

    def test_correspondencia(self):
        res=self.executar()
        for campo in ['serial','IP consultado / primário','atribuição IP','prefixo 192.0.2.3',
                      'VID no catálogo','administrativo','velocidade em kb/s']:
            self.assertEqual(res[campo],'CONFERE')

    def test_inconsistencias(self):
        self.db['devices'][0]['serial']='SN2'
        self.db['ip-addresses'][0].update(role={'value':'anycast'},assigned_object_id=99)
        self.db['interfaces'][0]['enabled']=False
        self.db['vlans'].append(dict(id=12,vid=10,name='outro grupo'))
        res=self.executar()
        self.assertEqual(res['serial'],'DIVERGE')
        self.assertEqual(res['administrativo'],'DIVERGE')
        self.assertEqual(res['IP de gerência'],'REVISAR')
        self.assertEqual(res['atribuição IP'],'REVISAR')
        self.assertEqual(res['VID'],'AMBIGUO')

    def test_pilha(self):
        self.db['devices'][0].update(virtual_chassis={'id':50},vc_position=1)
        self.db['devices'].append(dict(id=10,name='acesso-2',virtual_chassis={'id':50},serial='SN2',vc_position=2))
        self.pts.append(dict(device_id=1,port_id=10,ifName='2/1'))
        self.extra['inventario']={'1':[dict(entPhysicalClass='chassis',entPhysicalSerialNum=n) for n in ('SN1','SN2')]}
        res=self.executar()
        self.assertEqual(res['membros inferidos pelas portas'],'CONFERE')
        self.assertEqual(res['serial na pilha'],'PRESENTE_NA_PILHA')

    def test_integracao_simulada(self):
        for recurso,registros in self.db.items():
            for registro in registros:
                for lista in (auditoria.CAMPOS,inventario.CAMPOS):
                    for c in lista.get(recurso,'id').split(','):
                        registro.setdefault(c,None)
        rotas={'devices':('devices',self.dev),'ports':('ports',self.pts),'resources/links':('links',[]),
               'resources/vlans':('vlans',self.extra['vlans']),'inventory/1/all':('inventory',[]),
               'resources/ip/addresses':('ip_addresses',self.extra['ips'])}
        def abrir(req,timeout):
            u=urlsplit(req.full_url)
            self.assertEqual(req.get_method(),'GET')
            if u.hostname=='127.0.0.1':
                self.assertIsNone(req.get_header('Authorization'))
                k,lista=rotas[u.path.split('/api/v0/')[1]]
                obj={k:lista,'status':'ok'}
            else:
                self.assertIsNone(req.get_header('X-auth-token'))
                recurso=u.path.split('/')[-2]
                self.assertEqual(u.path.split('/')[2],'ipam' if recurso in ('ip-addresses','vlans') else 'dcim')
                itens=self.db[recurso]
                obj={'results':itens,'count':len(itens),'next':None}
            return io.BytesIO(json.dumps(obj).encode())
        with patch.object(auditoria.sys.stdin,'isatty',return_value=True), \
                patch.object(auditoria,'getpass',return_value='nbt_exemplo.teste'), \
                patch.object(lldp_leitura,'getpass',return_value='teste'), \
                patch.object(auditoria,'build_opener') as nb,patch.object(lldp_leitura,'build_opener') as ln:
            nb.return_value.open.side_effect=ln.return_value.open.side_effect=abrir
            self.extra={}
            self.dev,self.pts,_=lldp_leitura.coletar(self.extra)
            self.db=auditoria.consultar('https://exemplo.test',completo=True)
            self.assertEqual(self.executar()['atribuição IP'],'CONFERE')
            self.assertEqual(nb.return_value.open.call_count,6)
            self.assertEqual(ln.return_value.open.call_count,6)

